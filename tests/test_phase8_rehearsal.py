"""Phase 8 isolated staging restore rehearsal with durable erasure reconciliation."""

import json
import os
import shutil
import ssl
import subprocess
import tarfile
import time
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
UI_PORT = "19443"
API_BASE = f"https://localhost:{UI_PORT}"

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)


def compose_env(project_name: str, erasure_dir: Path, collector_dir: Path) -> dict:
    env = os.environ.copy()
    env.update(
        {
            "COMPOSE_PROJECT_NAME": project_name,
            "UI_PORT": UI_PORT,
            "CHECKOUT_HOST_PORT": "16050",
            "CART_HOST_PORT": "18070",
            "OWNED_APP_PORT": "18096",
            "ERASURE_DIR": str(erasure_dir),
            "COLLECTOR_STATE": str(collector_dir),
        }
    )
    return env


def run_compose(env: dict, *args: str, check: bool = True, stdin_file: Path | None = None) -> str:
    if stdin_file is not None:
        with stdin_file.open("rb") as f:
            r = subprocess.run(["docker", "compose", *args], env=env, stdin=f, capture_output=True, check=check)
            return r.stdout.decode("utf-8", errors="replace").strip()
    r = subprocess.run(["docker", "compose", *args], env=env, capture_output=True, text=True, check=check)
    return r.stdout.strip()


def wait_api():
    for _ in range(30):
        try:
            client.get("/api/v1/auth/me")
            return
        except httpx.ConnectError:
            time.sleep(0.5)
    raise AssertionError("API did not become ready")


def main():
    tag = uuid4().hex[:8]
    erasure_dir = Path(f".local/stage-erasures-{tag}").resolve()
    erasure_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(erasure_dir, 0o700)
    col_a = Path(f".local/stage-col-a-{tag}").resolve()
    col_b = Path(f".local/stage-col-b-{tag}").resolve()
    col_a.mkdir(parents=True, exist_ok=True)
    col_b.mkdir(parents=True, exist_ok=True)

    proj_src = f"sre-stage-src-{tag}"
    proj_res = f"sre-stage-res-{tag}"
    env_src = compose_env(proj_src, erasure_dir, col_a)
    env_res = compose_env(proj_res, erasure_dir, col_b)

    dump_path = Path(f"/tmp/stage8_{tag}.dump")
    model_tar = Path(f"/tmp/stage8_models_{tag}.tar.gz")
    model_restored = Path(f"/tmp/stage8_models_restored_{tag}")

    try:
        # 1. Start Source Staging Stack & create two synthetic tenants
        run_compose(env_src, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "seed", "api", "worker")
        wait_api()

        erase_reg = client.post(
            "/api/v1/auth/register-org",
            json={"organization_name": f"EraseTenant-{tag}", "email": f"erase-{tag}@sre.local", "password": "StagePass!8"},
        ).json()
        keep_reg = client.post(
            "/api/v1/auth/register-org",
            json={"organization_name": f"KeepTenant-{tag}", "email": f"keep-{tag}@sre.local", "password": "StagePass!8"},
        ).json()

        h_erase = {"Authorization": "Bearer " + erase_reg["access_token"]}
        h_keep = {"Authorization": "Bearer " + keep_reg["access_token"]}
        erase_org, erase_proj = erase_reg["org"], erase_reg["project"]
        keep_org, keep_proj = keep_reg["org"], keep_reg["project"]

        erase_svc = client.post(f"/api/v1/projects/{erase_proj}/services", headers=h_erase, json={"name": "orders-api"}).json()["service"]
        erase_integ = client.post(f"/api/v1/services/{erase_svc}/integrations", headers=h_erase).json()
        erase_key, erase_env = erase_integ["api_key"], erase_integ["environment"]

        keep_svc = client.post(f"/api/v1/projects/{keep_proj}/services", headers=h_keep, json={"name": "keep-svc"}).json()["service"]
        keep_key = client.post(f"/api/v1/services/{keep_svc}/integrations", headers=h_keep).json()["api_key"]

        erase_log_id = str(uuid4())
        keep_log_id = str(uuid4())
        assert client.post("/api/v1/ingest/logs", headers={"Authorization": f"Bearer {erase_key}"}, json={"service_name": "orders-api", "items": [{"source_event_id": erase_log_id, "event_ns": time.time_ns(), "body": "erase tenant log", "severity": "INFO"}]}).status_code == 200
        assert client.post("/api/v1/ingest/logs", headers={"Authorization": f"Bearer {keep_key}"}, json={"service_name": "keep-svc", "items": [{"source_event_id": keep_log_id, "event_ns": time.time_ns(), "body": "keep tenant log", "severity": "INFO"}]}).status_code == 200
        for _ in range(30):
            e_logs = client.get(f"/api/v1/services/{erase_svc}/logs", headers=h_erase).json()["items"]
            k_logs = client.get(f"/api/v1/services/{keep_svc}/logs", headers=h_keep).json()["items"]
            if any(x["source_event_id"] == erase_log_id for x in e_logs) and any(x["source_event_id"] == keep_log_id for x in k_logs):
                break
            time.sleep(0.5)
        else:
            raise AssertionError("Logs did not persist before backup")

        # Create an incident & archive a report for EraseTenant before backup
        inc_id = str(uuid4())
        now_ns = time.time_ns()
        run_compose(
            env_src,
            "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c",
            f"INSERT INTO incidents(id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,first_seen_ns,last_seen_ns) "
            f"VALUES ('{inc_id}','{erase_org}','{erase_proj}','{erase_svc}','{erase_env}','Erase incident','medium','resolved',true,3,{now_ns},{now_ns});",
        )
        erase_rep_id = client.post(f"/api/v1/incidents/{inc_id}/reports", headers=h_erase).json()["id"]

        # Take DB backup + model tarball
        with dump_path.open("wb") as f:
            subprocess.run(["docker", "compose", "exec", "-T", "db", "pg_dump", "-U", "postgres", "-Fc", "sre"], env=env_src, check=True, stdout=f)
        with tarfile.open(model_tar, "w:gz") as tf:
            tf.add(".local/metrics_phase4_v2", arcname="metrics_phase4_v2")

        # 2. Delete EraseTenant after backup and capture a stale queued delivery
        run_compose(env_src, "stop", "worker")
        stale_id = str(uuid4())
        assert client.post("/api/v1/ingest/logs", headers={"Authorization": f"Bearer {erase_key}"}, json={"service_name": "orders-api", "items": [{"source_event_id": stale_id, "event_ns": time.time_ns(), "body": "stale payload secret=TopSecret8", "severity": "INFO"}]}).status_code == 200
        stale_raw = run_compose(env_src, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "--raw", "XRANGE", "checkout:logs:v1", "-", "+")
        stale_event_json = next(line for line in stale_raw.splitlines() if stale_id in line)

        del_res = client.delete(f"/api/v1/orgs/{erase_org}", headers=h_erase)
        assert del_res.status_code == 200, del_res.text
        run_compose(env_src, "down", "--volumes")

        # 3. Restore older backup into fresh volumes with external access closed (only db + redis up)
        t_restore0 = time.perf_counter()
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis")
        for role, secret in [("sre_reader", "PG_READER"), ("sre_writer", "PG_WRITER")]:
            run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c", f"CREATE ROLE {role} LOGIN PASSWORD '{cfg[secret]}';")
        run_compose(env_res, "exec", "-T", "db", "pg_restore", "-U", "postgres", "-d", "sre", "--no-owner", stdin_file=dump_path)
        # Seed stale delivery into restored Redis before reconciliation
        run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XADD", "checkout:logs:v1", "*", "event", stale_event_json)

        # 4. Reconcile erasures & stale deliveries BEFORE reopening external access
        rec1 = json.loads(run_compose(env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker", "python", "-m", "backend.reconcile_erasures"))
        assert rec1["db"][erase_org]["deleted_rows"] > 0
        assert rec1["scrubbed_stream_entries"] == 1

        # Repeat reconciliation to verify idempotency
        rec2 = json.loads(run_compose(env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker", "python", "-m", "backend.reconcile_erasures"))
        assert rec2["db"][erase_org]["deleted_rows"] == 0
        assert rec2["scrubbed_stream_entries"] == 0

        # Examine quarantine & DB rows for retained tenant payloads
        quar = run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XRANGE", "checkout:quarantine", "-", "+")
        assert "erased_tenant_reconciled" in quar and "TopSecret8" not in quar
        assert run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-Atqc", f"SELECT count(*) FROM organizations WHERE id='{erase_org}';") == "0"
        assert run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-Atqc", f"SELECT count(*) FROM log_events WHERE org='{erase_org}';") == "0"
        assert run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-Atqc", f"SELECT count(*) FROM incident_reports WHERE org='{erase_org}';") == "0"

        # 5. Reopen api + worker & verify isolation, survival, and restored model inference
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "api", "worker")
        wait_api()

        assert client.post("/api/v1/auth/login", json={"email": f"erase-{tag}@sre.local", "password": "StagePass!8"}).status_code == 401
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_erase).status_code in (401, 404)

        h_keep2 = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": f"keep-{tag}@sre.local", "password": "StagePass!8"}).json()["access_token"]}
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_keep2).status_code == 404
        keep_logs = client.get(f"/api/v1/services/{keep_svc}/logs", headers=h_keep2).json()["items"]
        assert any(x["source_event_id"] == keep_log_id for x in keep_logs)

        model_restored.mkdir(parents=True, exist_ok=True)
        with tarfile.open(model_tar, "r:gz") as tf:
            tf.extractall(model_restored)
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
        total_s = round(time.perf_counter() - t_restore0, 3)

        report = {
            "erase_org": erase_org,
            "keep_org": keep_org,
            "reconcile_pass_1": rec1,
            "reconcile_pass_2_idempotent": rec2,
            "total_restore_to_reopen_s": total_s,
            "restored_model_verified": True,
        }
        print(json.dumps(report, indent=2))
        print("Phase 8 staging restore rehearsal PASSED")
    finally:
        run_compose(env_src, "down", "--volumes", check=False)
        run_compose(env_res, "down", "--volumes", check=False)
        shutil.rmtree(erasure_dir, ignore_errors=True)
        shutil.rmtree(col_a, ignore_errors=True)
        shutil.rmtree(col_b, ignore_errors=True)
        dump_path.unlink(missing_ok=True)
        model_tar.unlink(missing_ok=True)
        shutil.rmtree(model_restored, ignore_errors=True)


if __name__ == "__main__":
    main()
