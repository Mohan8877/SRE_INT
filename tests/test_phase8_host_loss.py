"""Phase 8 host-loss restore rehearsal: encrypted backups, independent ledger, pending crash recovery, and missing/stale ledger gate."""

from datetime import datetime, timedelta, timezone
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


def run_compose(env: dict, *args: str, check: bool = True, stdin_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", *args],
        env=env,
        input=stdin_bytes,
        capture_output=True,
        check=check,
    )


def wait_api():
    for _ in range(30):
        try:
            client.get("/api/v1/auth/me")
            return
        except httpx.ConnectError:
            time.sleep(0.5)
    raise AssertionError("API did not become ready")


def enc_file(src: Path, dst: Path, passphrase: str):
    subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(src), "-out", str(dst), "-pass", f"pass:{passphrase}"],
        check=True,
    )


def dec_file(src: Path, dst: Path, passphrase: str):
    subprocess.run(
        ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", str(src), "-out", str(dst), "-pass", f"pass:{passphrase}"],
        check=True,
    )


def main():
    tag = uuid4().hex[:8]
    backup_pass = f"BackupSecret!{tag}"
    erasure_src = Path(f".local/hl-src-erasures-{tag}").resolve()
    erasure_res = Path(f".local/hl-res-erasures-{tag}").resolve()
    erasure_src.mkdir(parents=True, exist_ok=True)
    erasure_res.mkdir(parents=True, exist_ok=True)
    os.chmod(erasure_src, 0o700)
    os.chmod(erasure_res, 0o700)
    col_a = Path(f".local/hl-col-a-{tag}").resolve()
    col_b = Path(f".local/hl-col-b-{tag}").resolve()
    col_a.mkdir(parents=True, exist_ok=True)
    col_b.mkdir(parents=True, exist_ok=True)

    proj_src = f"sre-hl-src-{tag}"
    proj_res = f"sre-hl-res-{tag}"
    env_src = compose_env(proj_src, erasure_src, col_a)
    env_res = compose_env(proj_res, erasure_res, col_b)

    dump_raw = Path(f"/tmp/hl_db_{tag}.dump")
    dump_enc = Path(f"/tmp/hl_db_{tag}.dump.enc")
    dump_dec = Path(f"/tmp/hl_db_{tag}.dec.dump")
    model_tar = Path(f"/tmp/hl_models_{tag}.tar.gz")
    model_enc = Path(f"/tmp/hl_models_{tag}.tar.gz.enc")
    model_dec = Path(f"/tmp/hl_models_{tag}.dec.tar.gz")
    model_restored = Path(f"/tmp/hl_models_restored_{tag}")
    ledger_enc = Path(f"/tmp/hl_ledger_{tag}.jsonl.enc")

    try:
        # 1. Start Source Stack & create EraseTenant, CrashTenant, KeepTenant
        run_compose(env_src, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "seed", "api", "worker")
        wait_api()

        def mk_tenant(prefix: str):
            r = client.post(
                "/api/v1/auth/register-org",
                json={"organization_name": f"{prefix}-{tag}", "email": f"{prefix.lower()}-{tag}@sre.local", "password": "StagePass!8"},
            ).json()
            h = {"Authorization": "Bearer " + r["access_token"]}
            svc = client.post(f"/api/v1/projects/{r['project']}/services", headers=h, json={"name": "orders-api"}).json()["service"]
            integ = client.post(f"/api/v1/services/{svc}/integrations", headers=h).json()
            lid = str(uuid4())
            assert client.post(
                "/api/v1/ingest/logs",
                headers={"Authorization": f"Bearer {integ['api_key']}"},
                json={"service_name": "orders-api", "items": [{"source_event_id": lid, "event_ns": time.time_ns(), "body": f"{prefix} log", "severity": "INFO"}]},
            ).status_code == 200
            return r, h, svc, integ, lid

        erase_r, h_erase, erase_svc, erase_integ, erase_lid = mk_tenant("Erase")
        crash_r, h_crash, crash_svc, crash_integ, crash_lid = mk_tenant("Crash")
        keep_r, h_keep, keep_svc, keep_integ, keep_lid = mk_tenant("Keep")

        for svc, h, lid in [(erase_svc, h_erase, erase_lid), (crash_svc, h_crash, crash_lid), (keep_svc, h_keep, keep_lid)]:
            for _ in range(30):
                if any(x["source_event_id"] == lid for x in client.get(f"/api/v1/services/{svc}/logs", headers=h).json()["items"]):
                    break
                time.sleep(0.4)
            else:
                raise AssertionError(f"Log {lid} did not persist before backup")

        # Archive incident report for EraseTenant
        inc_id = str(uuid4())
        now_ns = time.time_ns()
        run_compose(
            env_src, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c",
            f"INSERT INTO incidents(id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,first_seen_ns,last_seen_ns) "
            f"VALUES ('{inc_id}','{erase_r['org']}','{erase_r['project']}','{erase_svc}','{erase_integ['environment']}','HL incident','medium','resolved',true,3,{now_ns},{now_ns});",
        )
        erase_rep_id = client.post(f"/api/v1/incidents/{inc_id}/reports", headers=h_erase).json()["id"]

        # Take encrypted DB & model backups
        backup_time = datetime.now(timezone.utc).isoformat()
        dump_raw.write_bytes(run_compose(env_src, "exec", "-T", "db", "pg_dump", "-U", "postgres", "-Fc", "sre").stdout)
        enc_file(dump_raw, dump_enc, backup_pass)
        dump_raw.unlink()

        with tarfile.open(model_tar, "w:gz") as tf:
            tf.add(".local/metrics_phase4_v2", arcname="metrics_phase4_v2")
        enc_file(model_tar, model_enc, backup_pass)
        model_tar.unlink()

        # 2. Delete EraseTenant (completed), simulate CrashTenant pending-only deletion, queue stale delivery
        run_compose(env_src, "stop", "worker")
        stale_id = str(uuid4())
        assert client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {erase_integ['api_key']}"},
            json={"service_name": "orders-api", "items": [{"source_event_id": stale_id, "event_ns": time.time_ns(), "body": "stale payload secret=TopSecretHostLoss", "severity": "INFO"}]},
        ).status_code == 200
        stale_raw = run_compose(env_src, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "--raw", "XRANGE", "checkout:logs:v1", "-", "+").stdout.decode()
        stale_event_json = next(line for line in stale_raw.splitlines() if stale_id in line)

        assert client.delete(f"/api/v1/orgs/{erase_r['org']}", headers=h_erase).status_code == 200
        # Simulate crash after writing pending erasure record for CrashTenant
        with (erasure_src / "erasure_ledger.jsonl").open("a", encoding="utf-8") as lf:
            lf.write(json.dumps({"org_id": crash_r["org"], "requested_at": datetime.now(timezone.utc).isoformat(), "requested_by": crash_r["org"], "status": "pending"}) + "\n")

        # Encrypt/replicate ledger independently and destroy source host + original ledger mount
        ledger_recovery_point = (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat()
        enc_file(erasure_src / "erasure_ledger.jsonl", ledger_enc, backup_pass)
        run_compose(env_src, "down", "--volumes")
        shutil.rmtree(erasure_src, ignore_errors=True)

        # 3. Host-loss restore into fresh storage with external access closed
        t_restore0 = time.perf_counter()
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis")
        for role, secret in [("sre_reader", "PG_READER"), ("sre_writer", "PG_WRITER")]:
            run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c", f"CREATE ROLE {role} LOGIN PASSWORD '{cfg[secret]}';")

        dec_file(dump_enc, dump_dec, backup_pass)
        run_compose(env_res, "exec", "-T", "db", "pg_restore", "-U", "postgres", "-d", "sre", "--no-owner", stdin_bytes=dump_dec.read_bytes())
        dump_dec.unlink()
        run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XADD", "checkout:logs:v1", "*", "event", stale_event_json)

        # Negative Gate 1: Missing ledger prevents reopening (exit 2)
        miss_res = run_compose(env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker", "python", "-m", "backend.reconcile_erasures", "--backup-time", backup_time, check=False)
        assert miss_res.returncode == 2, f"Expected exit 2 for missing ledger, got {miss_res.returncode}"

        # Decrypt recovered ledger onto fresh host mount
        dec_file(ledger_enc, erasure_res / "erasure_ledger.jsonl", backup_pass)
        os.chmod(erasure_res / "erasure_ledger.jsonl", 0o600)

        # Negative Gate 2: Stale ledger checkpoint (< backup_time) prevents reopening (exit 2)
        stale_ckpt = (datetime.fromisoformat(backup_time) - timedelta(minutes=5)).isoformat()
        stale_res = run_compose(env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker", "python", "-m", "backend.reconcile_erasures", "--backup-time", backup_time, "--ledger-checkpoint", stale_ckpt, check=False)
        assert stale_res.returncode == 2, f"Expected exit 2 for stale ledger, got {stale_res.returncode}"

        # 4. Positive reconciliation with valid ledger checkpoint (>= backup_time)
        rec1 = json.loads(
            run_compose(env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker", "python", "-m", "backend.reconcile_erasures", "--backup-time", backup_time, "--ledger-checkpoint", ledger_recovery_point).stdout.decode()
        )
        assert rec1["db"][erase_r["org"]]["deleted_rows"] > 0
        assert rec1["db"][crash_r["org"]]["deleted_rows"] > 0
        assert rec1["db"][crash_r["org"]]["previously_status"] == "pending"
        assert rec1["scrubbed_stream_entries"] == 1

        quar = run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XRANGE", "checkout:quarantine", "-", "+").stdout.decode()
        assert "erased_tenant_reconciled" in quar and "TopSecretHostLoss" not in quar

        # Decrypt & verify restored model inference
        dec_file(model_enc, model_dec, backup_pass)
        model_restored.mkdir(parents=True, exist_ok=True)
        with tarfile.open(model_dec, "r:gz") as tf:
            tf.extractall(model_restored)
        model_dec.unlink()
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

        # 5. Reopen api + worker & verify isolation and survival
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "api", "worker")
        wait_api()
        total_s = round(time.perf_counter() - t_restore0, 3)

        assert client.post("/api/v1/auth/login", json={"email": f"erase-{tag}@sre.local", "password": "StagePass!8"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"email": f"crash-{tag}@sre.local", "password": "StagePass!8"}).status_code == 401
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_erase).status_code in (401, 404)

        h_keep2 = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": f"keep-{tag}@sre.local", "password": "StagePass!8"}).json()["access_token"]}
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_keep2).status_code == 404
        keep_logs = client.get(f"/api/v1/services/{keep_svc}/logs", headers=h_keep2).json()["items"]
        assert any(x["source_event_id"] == keep_lid for x in keep_logs)

        print(json.dumps({
            "backup_time": backup_time,
            "ledger_recovery_point": ledger_recovery_point,
            "missing_ledger_gate_exit": miss_res.returncode,
            "stale_ledger_gate_exit": stale_res.returncode,
            "reconcile_pass": rec1,
            "total_restore_to_reopen_s": total_s,
            "restored_model_verified": True,
        }, indent=2))
        print("Phase 8 host-loss restore rehearsal PASSED")
    finally:
        run_compose(env_src, "down", "--volumes", check=False)
        run_compose(env_res, "down", "--volumes", check=False)
        for d in (erasure_src, erasure_res, col_a, col_b, model_restored):
            shutil.rmtree(d, ignore_errors=True)
        for f in (dump_raw, dump_enc, dump_dec, model_tar, model_enc, model_dec, ledger_enc):
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
