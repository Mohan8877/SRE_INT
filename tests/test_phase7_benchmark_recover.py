"""Phase 7 Issue 7.2 Benchmark & Recover suite (runs against an isolated Compose stack)."""

import json
import math
import os
import shutil
import ssl
import statistics
import subprocess
import tarfile
import time
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
UI_PORT = os.getenv("UI_PORT", "19443")
API_BASE = f"https://localhost:{UI_PORT}"

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)


def sql(stmt: str) -> str:
    return subprocess.check_output(
        ["docker", "compose", "exec", "-T", "db", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "sre", "-Atqc", stmt],
        text=True,
    ).strip()


def redis_cmd(*args: str) -> str:
    return subprocess.check_output(
        ["docker", "compose", "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", *args],
        text=True,
    ).strip()


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = max(0, min(len(s) - 1, math.ceil(p * len(s)) - 1))
    return round(s[idx], 2)


def pending_count(stream: str = "checkout:logs:v1") -> int:
    out = redis_cmd("XPENDING", stream, "persist")
    first = out.splitlines()[0].strip() if out else "0"
    return int(first) if first.isdigit() else 0


def wait_persisted(svc_id: str, headers: dict, expected_ids: set[str], timeout: float = 30.0) -> float:
    t0 = time.perf_counter()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cnt = int(
            sql(
                f"SELECT count(*) FROM log_events WHERE service='{svc_id}' AND source_event_id = ANY(ARRAY["
                + ",".join(f"'{i}'::uuid" for i in expected_ids)
                + "]);"
            )
        )
        if cnt >= len(expected_ids):
            return round(time.perf_counter() - t0, 3)
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {len(expected_ids)} events to persist")


def send_log_batch(api_key: str, svc_name: str, items: list[dict]) -> tuple[int, float]:
    t0 = time.perf_counter()
    r = client.post(
        "/api/v1/ingest/logs",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"service_name": svc_name, "items": items},
    )
    ms = (time.perf_counter() - t0) * 1000.0
    return r.status_code, ms


def main():
    tag = uuid4().hex[:8]
    results: dict = {"tag": tag}

    # Wait briefly for TLS listener readiness after compose up
    for _ in range(20):
        try:
            client.get("/api/v1/auth/me")
            break
        except httpx.ConnectError:
            time.sleep(0.5)

    # 1. Provision synthetic benchmark org, project, quota=300/min, and services
    reg = client.post(
        "/api/v1/auth/register-org",
        json={"organization_name": f"BenchOrg-{tag}", "email": f"bench-{tag}@sre.local", "password": "BenchPass!72"},
    ).json()
    ha = {"Authorization": "Bearer " + reg["access_token"]}
    org_id, proj_id = reg["org"], reg["project"]

    assert client.put(
        f"/api/v1/projects/{proj_id}/settings",
        headers=ha,
        json={"name": f"bench-proj-{tag}", "max_events_per_minute": 300, "max_queue_depth": 10000},
    ).status_code == 200

    svc_logs = client.post(f"/api/v1/projects/{proj_id}/services", headers=ha, json={"name": "bench-logs"}).json()["service"]
    key_logs = client.post(f"/api/v1/services/{svc_logs}/integrations", headers=ha).json()["api_key"]

    svc_orders = client.post(f"/api/v1/projects/{proj_id}/services", headers=ha, json={"name": "orders-api"}).json()["service"]
    integ_orders = client.post(f"/api/v1/services/{svc_orders}/integrations", headers=ha).json()
    key_orders, env_orders = integ_orders["api_key"], integ_orders["environment"]

    # 2. Cold start vs Warmed steady ingestion (below quota: 60 events in 12 batches of 5)
    cold_id = str(uuid4())
    cold_status, cold_ms = send_log_batch(
        key_logs,
        "bench-logs",
        [{"source_event_id": cold_id, "event_ns": time.time_ns(), "body": "cold start probe", "severity": "INFO"}],
    )
    assert cold_status == 200
    wait_persisted(svc_logs, ha, {cold_id})

    steady_ids: set[str] = set()
    steady_lat: list[float] = []
    steady_rejected = 0
    t_steady0 = time.perf_counter()
    for _ in range(12):
        batch = [
            {"source_event_id": str(uuid4()), "event_ns": time.time_ns(), "body": "steady bench", "severity": "INFO"}
            for _ in range(5)
        ]
        st, ms = send_log_batch(key_logs, "bench-logs", batch)
        steady_lat.append(ms)
        if st == 200:
            steady_ids.update(x["source_event_id"] for x in batch)
        else:
            steady_rejected += len(batch)
        time.sleep(0.15)
    drain_steady_s = wait_persisted(svc_logs, ha, steady_ids)
    total_steady_s = round(time.perf_counter() - t_steady0, 3)
    results["cold_start_ms"] = round(cold_ms, 2)
    results["steady"] = {
        "offered": 60,
        "accepted": len(steady_ids),
        "rejected": steady_rejected,
        "persisted": len(steady_ids),
        "persisted_eps": round(len(steady_ids) / max(0.01, total_steady_s), 2),
        "latency_ms": {"p50": pct(steady_lat, 0.50), "p95": pct(steady_lat, 0.95), "p99": pct(steady_lat, 0.99)},
        "drain_s": drain_steady_s,
        "pending_after": pending_count(),
    }

    # 3. Burst at/above configured limit (quota=300/min, 61 already used -> send 300 more in batches of 20)
    burst_accepted_ids: set[str] = set()
    burst_lat: list[float] = []
    burst_offered = 0
    burst_rejected = 0
    t_burst0 = time.perf_counter()
    for _ in range(15):
        batch = [
            {"source_event_id": str(uuid4()), "event_ns": time.time_ns(), "body": "burst bench", "severity": "INFO"}
            for _ in range(20)
        ]
        burst_offered += len(batch)
        st, ms = send_log_batch(key_logs, "bench-logs", batch)
        burst_lat.append(ms)
        if st == 200:
            burst_accepted_ids.update(x["source_event_id"] for x in batch)
        else:
            burst_rejected += len(batch)
    drain_burst_s = wait_persisted(svc_logs, ha, burst_accepted_ids) if burst_accepted_ids else 0.0
    total_burst_s = round(time.perf_counter() - t_burst0, 3)
    results["burst"] = {
        "quota_per_min": 300,
        "offered": burst_offered,
        "accepted": len(burst_accepted_ids),
        "rejected_429": burst_rejected,
        "persisted": len(burst_accepted_ids),
        "persisted_eps": round(len(burst_accepted_ids) / max(0.01, total_burst_s), 2),
        "latency_ms": {"p50": pct(burst_lat, 0.50), "p95": pct(burst_lat, 0.95), "p99": pct(burst_lat, 0.99)},
        "drain_s": drain_burst_s,
        "pending_after": pending_count(),
    }
    assert burst_rejected > 0, "Expected 429 quota rejections during burst"

    # Timed dashboard workflow in Playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"), args=["--disable-dev-shm-usage", "--renderer-process-limit=1"])
        page = b.new_page(ignore_https_errors=True)
        t_ui0 = time.perf_counter()
        page.goto(API_BASE)
        page.get_by_label("Email").fill(f"bench-{tag}@sre.local")
        page.get_by_label("Password").fill("BenchPass!72")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("table")).to_be_visible()
        page.get_by_role("tab", name="Forecasts").click()
        expect(page.get_by_role("heading", name="Live forecasts")).to_be_visible()
        results["ui_workflow_ms"] = round((time.perf_counter() - t_ui0) * 1000.0, 2)
        b.close()

    # Raise quota so outage tests aren't quota-limited
    assert client.put(
        f"/api/v1/projects/{proj_id}/settings",
        headers=ha,
        json={"name": f"bench-proj-{tag}", "max_events_per_minute": 5000, "max_queue_depth": 10000},
    ).status_code == 200

    # Seed 6 consecutive 2s metric buckets + archived report for derived-score replay & backup check
    bucket_ns = 2_000_000_000
    base_ns = ((time.time_ns() // bucket_ns) - 10) * bucket_ns
    ref_win = [(6.0, 7.2312, 37.3098), (6.0, 89.1441, 412.0282), (6.0, 54.2954, 193.0344), (6.0, 32.1405, 68.3905), (6.0, 36.7391, 91.6607), (6.0, 17.7371, 65.892)]
    for idx, (req, mean_ms, p95_ms) in enumerate(ref_win):
        ns = base_ns + idx * bucket_ns
        r = client.post(
            "/api/v1/ingest/metrics",
            headers={"Authorization": f"Bearer {key_orders}"},
            json={
                "service_name": "orders-api",
                "items": [
                    {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": req},
                    {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_latency_mean_ms", "metric_type": "gauge", "unit": "ms", "value": mean_ms},
                    {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_latency_p95_ms", "metric_type": "gauge", "unit": "ms", "value": p95_ms},
                ],
            },
        )
        assert r.status_code == 200
    time.sleep(2.5)
    fc_rows = client.get(f"/api/v1/services/{svc_orders}/forecasts", headers=ha, params={"environment": env_orders}).json()["items"]
    assert len(fc_rows) >= 1
    inc_id = str(uuid4())
    sql(
        f"INSERT INTO incidents(id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,first_seen_ns,last_seen_ns) "
        f"VALUES ('{inc_id}','{org_id}','{proj_id}','{svc_orders}','{env_orders}','Bench incident','medium','resolved',true,3,{base_ns},{base_ns + 5*bucket_ns});"
    )
    rep_id = client.post(f"/api/v1/incidents/{inc_id}/reports", headers=ha).json()["id"]

    # 4. Outage & Recovery Scenarios
    def run_outage(name: str, stop_cmd: list[str], start_cmd: list[str], expect_503: bool):
        subprocess.run(stop_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        outage_batch = [
            {"source_event_id": str(uuid4()), "event_ns": time.time_ns(), "body": f"outage-{name}", "severity": "INFO"}
            for _ in range(10)
        ]
        acked_ids: set[str] = set()
        rejected = 0
        st, _ = send_log_batch(key_logs, "bench-logs", outage_batch)
        if st == 200:
            acked_ids.update(x["source_event_id"] for x in outage_batch)
        else:
            rejected += len(outage_batch)
        if expect_503:
            assert st == 503, f"Expected 503 during {name} outage, got {st}"

        t_rec0 = time.perf_counter()
        subprocess.run(start_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        retried = 0
        if rejected:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                st2, _ = send_log_batch(key_logs, "bench-logs", outage_batch)
                retried += 1
                if st2 == 200:
                    acked_ids.update(x["source_event_id"] for x in outage_batch)
                    break
                time.sleep(0.5)
        drain_s = wait_persisted(svc_logs, ha, acked_ids, timeout=45.0)
        rec_s = round(time.perf_counter() - t_rec0, 3)
        total_rows = int(sql(f"SELECT count(*) FROM log_events WHERE service='{svc_logs}' AND source_event_id = ANY(ARRAY[" + ",".join(f"'{i}'::uuid" for i in acked_ids) + "]);"))
        return {
            "acked": len(acked_ids),
            "rejected_during_outage": rejected,
            "retry_attempts": retried,
            "recovery_s": rec_s,
            "drain_s": drain_s,
            "missing": len(acked_ids) - total_rows,
            "duplicated": total_rows - len(acked_ids),
        }

    results["outage_worker"] = run_outage("worker", ["docker", "compose", "kill", "-s", "KILL", "worker"], ["docker", "compose", "start", "worker"], False)
    # Replay 5th metric bucket after worker recovery and verify 0 duplicate forecasts
    ns5 = base_ns + 4 * bucket_ns
    client.post(
        "/api/v1/ingest/metrics",
        headers={"Authorization": f"Bearer {key_orders}"},
        json={"service_name": "orders-api", "items": [
            {"source_event_id": str(uuid4()), "event_ns": ns5, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": ref_win[4][0]},
            {"source_event_id": str(uuid4()), "event_ns": ns5, "metric_name": "orders_latency_mean_ms", "metric_type": "gauge", "unit": "ms", "value": ref_win[4][1]},
            {"source_event_id": str(uuid4()), "event_ns": ns5, "metric_name": "orders_latency_p95_ms", "metric_type": "gauge", "unit": "ms", "value": ref_win[4][2]},
        ]},
    )
    time.sleep(1.5)
    fc_cnt = int(sql(f"SELECT count(*) FROM metric_forecasts WHERE service='{svc_orders}' AND environment='{env_orders}' AND target_bucket_ns={base_ns + 5*bucket_ns};"))
    assert fc_cnt == 1, f"Expected 1 forecast row after replay, got {fc_cnt}"
    results["outage_worker"]["duplicate_forecasts_after_replay"] = fc_cnt - 1

    results["outage_db"] = run_outage("db", ["docker", "compose", "stop", "db"], ["docker", "compose", "start", "db"], False)
    results["outage_redis"] = run_outage("redis", ["docker", "compose", "stop", "redis"], ["docker", "compose", "start", "redis"], True)

    # 5. PostgreSQL Backup & Restore to fresh volume + Model Artifact Restore
    dump_path = Path(f"/tmp/bench72_{tag}.dump")
    with dump_path.open("wb") as f:
        subprocess.run(["docker", "compose", "exec", "-T", "db", "pg_dump", "-U", "postgres", "-Fc", "sre"], check=True, stdout=f)
    latest_event_id = sql(f"SELECT source_event_id FROM log_events WHERE service='{svc_logs}' ORDER BY event_ns DESC, id DESC LIMIT 1;")
    expected_log_cnt = int(sql(f"SELECT count(*) FROM log_events WHERE service='{svc_logs}';"))

    # Model backup & restore
    model_tar = Path(f"/tmp/bench72_models_{tag}.tar.gz")
    model_restored = Path(f"/tmp/bench72_models_restored_{tag}")
    with tarfile.open(model_tar, "w:gz") as tf:
        tf.add(".local/metrics_phase4_v2", arcname="metrics_phase4_v2")
    model_restored.mkdir(parents=True, exist_ok=True)
    with tarfile.open(model_tar, "r:gz") as tf:
        tf.extractall(model_restored)
    # Verify restored model reproduces exact reference prediction inside worker
    py_check = (
        "import pickle, torch, numpy as np; from backend.metric_intelligence import GRUForecaster, forecast_from_window; "
        "b=pickle.load(open('/restored/metrics_phase4_v2/phase4_bundle.pkl','rb')); "
        "fc=GRUForecaster(); fc.load_state_dict(torch.load('/restored/metrics_phase4_v2/gru_forecaster.pt', map_location='cpu', weights_only=True)); fc.eval(); "
        "x=np.array([[6.0,7.2312,37.3098],[6.0,89.1441,412.0282],[6.0,54.2954,193.0344],[6.0,32.1405,68.3905],[6.0,36.7391,91.6607]], dtype=np.float32); "
        "r=forecast_from_window(x,b,fc); assert abs(r['forecast_latency_mean_ms']-38.93029022216797)<1e-5; print('RESTORED_MODEL_OK')"
    )
    out_m = subprocess.check_output(
        ["docker", "run", "--rm", "-e", f"REDIS_PASS={cfg['REDIS_PASS']}", "-v", f"{model_restored}:/restored:ro", "sre-checkout-app:phase1", "python", "-c", py_check],
        text=True,
    )
    assert "RESTORED_MODEL_OK" in out_m

    # Restore DB into fresh isolated Postgres container + volume
    restore_vol = f"sre-restore-vol-{tag}"
    restore_ctr = f"sre-restore-db-{tag}"
    t_res0 = time.perf_counter()
    try:
        subprocess.run(["docker", "volume", "create", restore_vol], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(
            ["docker", "run", "-d", "--name", restore_ctr, "-e", f"POSTGRES_PASSWORD={cfg['PG_ADMIN']}", "-e", "POSTGRES_DB=sre", "-v", f"{restore_vol}:/var/lib/postgresql/data",
             "postgres:16.8-alpine@sha256:3b057e1c2c6dfee60a30950096f3fab33be141dbb0fdd7af3d477083de94166c"],
            check=True, stdout=subprocess.DEVNULL,
        )
        for _ in range(30):
            if subprocess.run(["docker", "exec", restore_ctr, "psql", "-h", "127.0.0.1", "-U", "postgres", "-d", "sre", "-c", "SELECT 1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(0.5)
        for role, secret in [("sre_reader", "PG_READER"), ("sre_writer", "PG_WRITER")]:
            subprocess.run(["docker", "exec", "-i", restore_ctr, "psql", "-U", "postgres", "-d", "sre", "-c", f"CREATE ROLE {role} LOGIN PASSWORD '{cfg[secret]}';"], check=True, stdout=subprocess.DEVNULL)
        with dump_path.open("rb") as f:
            subprocess.run(["docker", "exec", "-i", restore_ctr, "pg_restore", "-U", "postgres", "-d", "sre", "--no-owner"], stdin=f, check=True)
        restore_s = round(time.perf_counter() - t_res0, 3)

        restored_cnt = int(subprocess.check_output(["docker", "exec", restore_ctr, "psql", "-U", "postgres", "-d", "sre", "-Atqc", f"SELECT count(*) FROM log_events WHERE service='{svc_logs}';"], text=True).strip())
        restored_rep = subprocess.check_output(["docker", "exec", restore_ctr, "psql", "-U", "postgres", "-d", "sre", "-Atqc", f"SELECT id FROM incident_reports WHERE id='{rep_id}';"], text=True).strip()
        restored_hash = subprocess.check_output(["docker", "exec", restore_ctr, "psql", "-U", "postgres", "-d", "sre", "-Atqc", "SELECT artifact_sha256 FROM model_versions WHERE model_name='orders-api-metric-gru-forecaster';"], text=True).strip()
        assert restored_cnt == expected_log_cnt and restored_rep == rep_id
        assert restored_hash == "ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad"
        results["backup_restore"] = {
            "restore_elapsed_s": restore_s,
            "restored_log_count": restored_cnt,
            "latest_recoverable_event_id": latest_event_id,
            "archived_report_id": restored_rep,
            "model_registry_hash_verified": True,
            "model_files_restored_verified": True,
        }
    finally:
        subprocess.run(["docker", "rm", "-f", restore_ctr], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "volume", "rm", restore_vol], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dump_path.unlink(missing_ok=True)
        model_tar.unlink(missing_ok=True)
        shutil.rmtree(model_restored, ignore_errors=True)

    # 6. Synthetic Deletion vs Pending Work (stop worker -> ingest -> delete org -> start worker)
    del_reg = client.post(
        "/api/v1/auth/register-org",
        json={"organization_name": f"DelOrg-{tag}", "email": f"del-{tag}@sre.local", "password": "DelPass!72"},
    ).json()
    h_del = {"Authorization": "Bearer " + del_reg["access_token"]}
    del_org, del_proj = del_reg["org"], del_reg["project"]
    del_svc = client.post(f"/api/v1/projects/{del_proj}/services", headers=h_del, json={"name": "del-svc"}).json()["service"]
    del_key = client.post(f"/api/v1/services/{del_svc}/integrations", headers=h_del).json()["api_key"]

    subprocess.run(["docker", "compose", "stop", "worker"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pend_id = str(uuid4())
    assert send_log_batch(del_key, "del-svc", [{"source_event_id": pend_id, "event_ns": time.time_ns(), "body": "pending before delete", "severity": "INFO"}])[0] == 200
    assert client.delete(f"/api/v1/orgs/{del_org}", headers=h_del).status_code == 200
    subprocess.run(["docker", "compose", "start", "worker"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    quar_len = 0
    for _ in range(30):
        quar_len = int(redis_cmd("XLEN", "checkout:quarantine"))
        if quar_len >= 1:
            break
        time.sleep(0.5)
    recreated = int(sql(f"SELECT count(*) FROM log_events WHERE source_event_id='{pend_id}';"))
    assert recreated == 0 and quar_len >= 1, f"recreated={recreated}, quar_len={quar_len}"
    results["deletion_vs_pending"] = {"recreated_rows": recreated, "quarantined_entries": quar_len, "worker_alive": True}

    print(json.dumps(results, indent=2))
    print("Phase 7 Issue 7.2 Benchmark & Recover PASSED")


if __name__ == "__main__":
    main()
