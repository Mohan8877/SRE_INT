"""Phase 5 controlled comparison: multi-env independence, out-of-order replay, and internal vs downstream vs undetermined RCA."""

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


def send_bucket(api_key: str, svc_name: str, ns: int, req: float, mean_ms: float, p95_ms: float):
    ids = [str(uuid4()) for _ in range(3)]
    r = client.post(
        "/api/v1/ingest/metrics",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "service_name": svc_name,
            "items": [
                {"source_event_id": ids[0], "event_ns": ns, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": req},
                {"source_event_id": ids[1], "event_ns": ns, "metric_name": "orders_latency_mean_ms", "metric_type": "gauge", "unit": "ms", "value": mean_ms},
                {"source_event_id": ids[2], "event_ns": ns, "metric_name": "orders_latency_p95_ms", "metric_type": "gauge", "unit": "ms", "value": p95_ms},
            ],
        },
    )
    assert r.status_code == 200, r.text
    return ids


def summarize_incident(ha: dict, inc_id: str, label: str) -> dict:
    inc = client.get(f"/api/v1/incidents/{inc_id}", headers=ha).json()
    tl = client.get(f"/api/v1/incidents/{inc_id}/timeline", headers=ha).json()
    spans = [e for e in tl["timeline"] if e["signal"] == "trace_span"]
    parents = [s for s in spans if not s["source_ids"]["parent_span_id"]]
    children = [s for s in spans if s["source_ids"]["parent_span_id"]]
    p_mean = round(sum(s["detail"]["duration_ms"] for s in parents) / len(parents), 1) if parents else None
    c_mean = round(sum(s["detail"]["duration_ms"] for s in children) / len(children), 1) if children else None
    top = inc["hypotheses"][0]
    ev_ids = [
        e["source_ids"]
        for e in tl["timeline"]
        if e["signal"] in ("metric_anomaly", "trace_span", "deployment")
    ][:3]
    return {
        "condition": label,
        "incident_id": inc_id,
        "status": inc["status"],
        "parent_mean_ms": p_mean,
        "child_mean_ms": c_mean,
        "top_hypothesis": top["hypothesis_key"],
        "heuristic_score": top["confidence_score"],
        "sample_evidence_ids": ev_ids,
    }


def main():
    ha, sa = signin("A")
    client.put(
        f"/api/v1/projects/{sa['project']}/quota",
        headers=ha,
        json={"max_events_per_minute": 6000, "max_queue_depth": 10000},
    ).raise_for_status()

    # 1. Multi-environment independence on the same service & timestamp
    env_svc_name = f"orders-multienv-{uuid4().hex[:6]}"
    env_svc = client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": env_svc_name}
    ).json()["service"]
    k1 = client.post(f"/api/v1/services/{env_svc}/integrations", headers=ha).json()["api_key"]
    k2 = client.post(f"/api/v1/services/{env_svc}/integrations", headers=ha).json()["api_key"]
    t0 = (int(time.time()) // 2 - 20) * 2 * 1_000_000_000
    send_bucket(k1, env_svc_name, t0, 6.0, 420.0, 480.0)
    send_bucket(k2, env_svc_name, t0, 6.0, 420.0, 480.0)
    scores = eventually(
        lambda: rows if len(rows := client.get(f"/api/v1/intelligence/metric-anomalies?service={env_svc}", headers=ha).json()["items"]) == 2 else None
    )
    assert len(scores) == 2
    print("PASS two environments recorded independent scores for same service & timestamp")

    # 2. Out-of-order older healthy bucket & duplicate replay (cannot resolve early)
    ooo_svc_name = f"orders-ooo-{uuid4().hex[:6]}"
    ooo_svc = client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": ooo_svc_name}
    ).json()["service"]
    ko = client.post(f"/api/v1/services/{ooo_svc}/integrations", headers=ha).json()["api_key"]
    base_ns = (int(time.time()) // 2 - 30) * 2 * 1_000_000_000
    send_bucket(ko, ooo_svc_name, base_ns, 6.0, 420.0, 480.0)
    eventually(lambda: client.get(f"/api/v1/incidents?service={ooo_svc}&status=open", headers=ha).json()["items"])
    send_bucket(ko, ooo_svc_name, base_ns + 4_000_000_000, 6.0, 425.0, 490.0)
    time.sleep(1.5)
    # Send older healthy buckets (<= last_seen_ns)
    send_bucket(ko, ooo_svc_name, base_ns + 2_000_000_000, 6.0, 25.0, 40.0)
    send_bucket(ko, ooo_svc_name, base_ns - 2_000_000_000, 6.0, 25.0, 40.0)
    time.sleep(1.5)
    ooo_inc = client.get(f"/api/v1/incidents?service={ooo_svc}", headers=ha).json()["items"][0]
    assert ooo_inc["status"] == "open" and ooo_inc["healthy_streak"] == 0, ooo_inc
    # Now send 3 newer healthy buckets -> resolves
    for off in (6, 8, 10):
        send_bucket(ko, ooo_svc_name, base_ns + off * 1_000_000_000, 6.0, 25.0, 40.0)
    resolved_ooo = eventually(
        lambda: r if (r := client.get(f"/api/v1/incidents/{ooo_inc['id']}", headers=ha).json())["status"] == "resolved" else None
    )
    # Check undetermined cause when no spans exist
    assert resolved_ooo["hypotheses"][0]["hypothesis_key"] == "cause_undetermined"
    print("PASS out-of-order healthy buckets did not resolve early; no-span incident ranked cause_undetermined")

    # 3. Live 3-case comparison on orders-api
    svcs_a = client.get("/api/v1/services", headers=ha).json()["items"]
    existing = next((s for s in svcs_a if s["name"] == "orders-api"), None)
    live_svc = existing["service"] if existing else client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": "orders-api"}
    ).json()["service"]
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

    results = []
    # Case A: Healthy normal traffic after deployment
    before_ids = {i["id"] for i in client.get(f"/api/v1/incidents?service={live_svc}", headers=ha).json()["items"]}
    app_client.post("/control/delay", json={"delay_ms": 0, "mode": "internal"}).raise_for_status()
    drive_orders(3, 8)
    time.sleep(3)
    after_ids = {i["id"] for i in client.get(f"/api/v1/incidents?service={live_svc}", headers=ha).json()["items"]}
    assert after_ids == before_ids
    results.append({"condition": "healthy_after_deployment", "incident_id": None, "status": "no_incident", "top_hypothesis": "N/A"})

    # Case B: Internal delay inside orders-api
    app_client.post("/control/delay", json={"delay_ms": 420, "mode": "internal"}).raise_for_status()
    drive_orders(3, 10)
    inc_int = eventually(
        lambda: [i for i in client.get(f"/api/v1/incidents?service={live_svc}&status=open", headers=ha).json()["items"] if i["id"] not in before_ids]
    )[0]["id"]
    app_client.post("/control/delay", json={"delay_ms": 0, "mode": "internal"}).raise_for_status()
    drive_orders(3, 10)
    eventually(lambda: d if (d := client.get(f"/api/v1/incidents/{inc_int}", headers=ha).json())["status"] == "resolved" else None)
    results.append(summarize_incident(ha, inc_int, "internal_delay"))
    assert results[-1]["top_hypothesis"] == "internal_processing_delay", results[-1]

    # Case C: Downstream call delay
    before_ids.add(inc_int)
    app_client.post("/control/delay", json={"delay_ms": 420, "mode": "downstream"}).raise_for_status()
    drive_orders(3, 10)
    inc_down = eventually(
        lambda: [i for i in client.get(f"/api/v1/incidents?service={live_svc}&status=open", headers=ha).json()["items"] if i["id"] not in before_ids]
    )[0]["id"]
    app_client.post("/control/delay", json={"delay_ms": 0, "mode": "internal"}).raise_for_status()
    drive_orders(3, 10)
    eventually(lambda: d if (d := client.get(f"/api/v1/incidents/{inc_down}", headers=ha).json())["status"] == "resolved" else None)
    results.append(summarize_incident(ha, inc_down, "downstream_delay"))
    assert results[-1]["top_hypothesis"] == "downstream_dependency_delay", results[-1]

    # Add Case D (no-span undetermined) to comparison output
    results.append(summarize_incident(ha, resolved_ooo["id"], "no_span_metric_delay (undetermined)"))

    print("=== COMPARISON RESULTS ===")
    print(json.dumps(results, indent=2))
    print("Phase 5 comparison tests PASSED")


if __name__ == "__main__":
    main()
