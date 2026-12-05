"""Phase 5 acceptance tests: metric scorer parity, live delay episode, quiet interval, recovery, healthy control, replay, and tenant isolation."""

import csv
import json
import os
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")
APP_BASE = "http://127.0.0.1:" + os.getenv("OWNED_APP_PORT", "18095")

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)
app_client = httpx.Client(base_url=APP_BASE, timeout=10)


def eventually(call, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = call()
        if res:
            return res
        time.sleep(0.5)
    raise AssertionError("timed out waiting for condition")


def signin(letter: str):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": f"operator-{letter.lower()}@sre.local", "password": cfg[letter + "_PASSWORD"]},
    )
    assert r.status_code == 200, r.text
    headers = {"Authorization": "Bearer " + r.json()["access_token"]}
    svcs = client.get("/api/v1/services", headers=headers).json()["items"]
    return headers, svcs[0]


def drive_orders(rps: int, seconds: int):
    end_t = time.monotonic() + seconds
    with ThreadPoolExecutor(max_workers=16) as pool:
        while time.monotonic() < end_t:
            tick = time.monotonic()
            for _ in range(rps):
                pool.submit(lambda: app_client.post("/orders", params={"item": "telescope"}))
            dt = time.monotonic() - tick
            if dt < 1.0:
                time.sleep(1.0 - dt)


def main():
    ha, sa = signin("A")
    hb, sb = signin("B")

    # 1. Verify worker metric scorer parity against saved Phase 4 reference
    ref_row = None
    with open(".local/metrics_phase4_v2/metric_series.csv") as f:
        for row in csv.DictReader(f):
            if "test_delay_fault" in row["run_id"] and row["latency_mean_ms"] and float(row["latency_mean_ms"]) > 380:
                ref_row = row
                break
    assert ref_row is not None
    ref_out = subprocess.check_output(
        [
            ".venv-ml/bin/python",
            "-c",
            "import json, pickle, numpy as np; "
            "b = pickle.load(open('.local/metrics_phase4_v2/phase4_bundle.pkl', 'rb')); "
            f"v = np.array([[{float(ref_row['request_count'])}, {float(ref_row['latency_mean_ms'])}, {float(ref_row['latency_p95_ms'])}]], dtype=np.float32); "
            "s = float(-b['iso'].score_samples(b['scaler'].transform(v))[0]); "
            "print(json.dumps({'score': s, 'pred': bool(s >= float(b['th_iso']))}))",
        ],
        text=True,
    )
    ref = json.loads(ref_out)
    ref_score, ref_pred = ref["score"], ref["pred"]

    parity_svc_name = f"orders-parity-{uuid4().hex[:6]}"
    parity_svc = client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": parity_svc_name}
    ).json()["service"]
    parity_key = client.post(f"/api/v1/services/{parity_svc}/integrations", headers=ha).json()["api_key"]
    bucket_ns = (int(time.time()) // 2) * 2 * 1_000_000_000
    m_ids = [str(uuid4()) for _ in range(3)]
    assert (
        client.post(
            "/api/v1/ingest/metrics",
            headers={"Authorization": f"Bearer {parity_key}"},
            json={
                "service_name": parity_svc_name,
                "items": [
                    {"source_event_id": m_ids[0], "event_ns": bucket_ns, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": float(ref_row["request_count"])},
                    {"source_event_id": m_ids[1], "event_ns": bucket_ns, "metric_name": "orders_latency_mean_ms", "metric_type": "gauge", "unit": "ms", "value": float(ref_row["latency_mean_ms"])},
                    {"source_event_id": m_ids[2], "event_ns": bucket_ns, "metric_name": "orders_latency_p95_ms", "metric_type": "gauge", "unit": "ms", "value": float(ref_row["latency_p95_ms"])},
                ],
            },
        ).status_code
        == 200
    )
    scored = eventually(
        lambda: client.get(f"/api/v1/intelligence/metric-anomalies?service={parity_svc}", headers=ha).json()["items"]
    )
    assert abs(scored[0]["anomaly_score"] - ref_score) < 1e-6
    assert scored[0]["predicted_anomaly"] == ref_pred
    assert scored[0]["model_version_id"] == "20000000-0000-4000-8000-000000000002"
    assert set(scored[0]["source_metric_ids"].values()) == set(m_ids)
    print(f"PASS Phase 4 metric scorer parity: ref={ref_score:.6f} worker={scored[0]['anomaly_score']:.6f} pred={ref_pred}")

    # 2. Fresh controlled orders-api delay episode + quiet interval + sustained recovery + healthy high-traffic control
    live_svc_name = "orders-api"
    svcs_a = client.get("/api/v1/services", headers=ha).json()["items"]
    existing = next((s for s in svcs_a if s["name"] == live_svc_name), None)
    live_svc = (
        existing["service"]
        if existing
        else client.post(f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": live_svc_name}).json()["service"]
    )
    live_key = client.post(f"/api/v1/services/{live_svc}/integrations", headers=ha).json()["api_key"]

    env = os.environ.copy()
    env["OWNED_APP_KEY"] = live_key
    subprocess.run(
        ["docker", "compose", "--profile", "phase2", "up", "-d", "--force-recreate", "owned-app"],
        env=env,
        check=True,
    )
    def app_healthy():
        try:
            return app_client.get("/health").status_code == 200
        except httpx.HTTPError:
            return False

    eventually(app_healthy)

    before_incidents = {i["id"] for i in client.get(f"/api/v1/incidents?service={live_svc}", headers=ha).json()["items"]}

    # Healthy high-traffic control first (10s @ 20 req/s) -> should NOT open an incident
    app_client.post("/control/delay", json={"delay_ms": 0}).raise_for_status()
    drive_orders(20, 10)
    time.sleep(3)
    after_high = client.get(f"/api/v1/incidents?service={live_svc}", headers=ha).json()["items"]
    assert {i["id"] for i in after_high} == before_incidents, "Healthy high-traffic control should not open an incident"
    print("PASS healthy high-traffic control opened 0 incidents")

    # Controlled delay episode: 12s @ 3 req/s with 420ms delay -> opens 1 incident
    app_client.post("/control/delay", json={"delay_ms": 420}).raise_for_status()
    drive_orders(3, 12)
    open_inc = eventually(
        lambda: [
            i for i in client.get(f"/api/v1/incidents?service={live_svc}&status=open", headers=ha).json()["items"]
            if i["id"] not in before_incidents
        ]
    )
    assert len(open_inc) == 1
    inc_id = open_inc[0]["id"]

    # Quiet interval during active fault (4s zero traffic) -> incident must remain OPEN
    time.sleep(4)
    inc_after_quiet = client.get(f"/api/v1/incidents/{inc_id}", headers=ha).json()
    assert inc_after_quiet["status"] == "open", f"Quiet interval closed incident prematurely: {inc_after_quiet}"
    print("PASS quiet interval kept active incident open:", inc_id)

    # Sustained recovery (10s @ 3 req/s, 0ms delay) -> >=3 healthy intervals close the incident
    app_client.post("/control/delay", json={"delay_ms": 0}).raise_for_status()
    drive_orders(3, 10)
    resolved_inc = eventually(
        lambda: (
            d if (d := client.get(f"/api/v1/incidents/{inc_id}", headers=ha).json())["status"] == "resolved" else None
        )
    )
    assert resolved_inc["resolved_ns"] is not None
    print(f"PASS sustained recovery resolved incident {inc_id} (evidence_count={resolved_inc['evidence_count']})")

    # 3. Timeline & Root-Cause Ranking
    tl = client.get(f"/api/v1/incidents/{inc_id}/timeline", headers=ha).json()
    assert len(tl["timeline"]) >= 3
    assert any(e["signal"] == "metric_anomaly" for e in tl["timeline"])
    rca = client.post(f"/api/v1/intelligence/root-cause/{inc_id}", headers=ha).json()
    assert any(h["hypothesis_key"] == "cause_undetermined" for h in rca["hypotheses"])
    assert all(h["supporting_evidence"] and h["uncertainties"] for h in rca["hypotheses"])
    print("PASS timeline & evidence-based RCA verified")

    # 4. Idempotent replay check
    ev_before = resolved_inc["evidence_count"]
    assert (
        client.post(
            "/api/v1/ingest/metrics",
            headers={"Authorization": f"Bearer {parity_key}"},
            json={
                "service_name": parity_svc_name,
                "items": [
                    {"source_event_id": m_ids[0], "event_ns": bucket_ns, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": float(ref_row["request_count"])},
                ],
            },
        ).status_code
        == 200
    )
    time.sleep(1.5)
    assert len(client.get(f"/api/v1/intelligence/metric-anomalies?service={parity_svc}", headers=ha).json()["items"]) == 1
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=ha).json()["evidence_count"] == ev_before
    print("PASS idempotent replay preserved single score & evidence count")

    # 5. Tenant isolation
    assert client.get(f"/api/v1/incidents/{inc_id}", headers=hb).status_code == 404
    assert client.get(f"/api/v1/incidents/{inc_id}/timeline", headers=hb).status_code == 404
    assert client.post(f"/api/v1/intelligence/root-cause/{inc_id}", headers=hb).status_code == 404
    assert client.get(f"/api/v1/intelligence/metric-anomalies?service={live_svc}", headers=hb).status_code == 404
    assert all(i["id"] != inc_id for i in client.get("/api/v1/incidents", headers=hb).json()["items"])
    print("PASS tenant isolation verified across incidents, timeline, RCA, and metric anomalies")
    print("Phase 5 incident intelligence acceptance tests PASSED")


if __name__ == "__main__":
    main()
