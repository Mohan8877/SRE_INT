"""Phase 8 scheduled encrypted backup & host-loss restore rehearsal."""

from datetime import datetime, timezone
import hashlib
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
UI_PORT = "19444"
API_BASE = f"https://localhost:{UI_PORT}"

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)


def compose_env(
    project_name: str,
    erasure_dir: Path,
    replica_dir: Path,
    collector_dir: Path,
    require_gate: bool = False,
) -> dict:
    env = os.environ.copy()
    env.update(
        {
            "COMPOSE_PROJECT_NAME": project_name,
            "UI_PORT": UI_PORT,
            "CHECKOUT_HOST_PORT": "16051",
            "CART_HOST_PORT": "18071",
            "OWNED_APP_PORT": "18097",
            "ERASURE_DIR": str(erasure_dir),
            "ERASURE_REPLICA_HOST_DIR": str(replica_dir),
            "ERASURE_REPLICA_DIR": "/app/.local/erasure-replica",
            "REQUIRE_RECONCILE_GATE": "1" if require_gate else "0",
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


def dec_file(src: Path, dst: Path, key_env_val: str):
    env = os.environ.copy()
    env["BACKUP_KEY"] = key_env_val
    subprocess.run(
        ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", str(src), "-out", str(dst), "-pass", "env:BACKUP_KEY"],
        check=True,
        env=env,
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    tag = uuid4().hex[:8]
    backup_key = f"SchedKey!{tag}"
    signing_key = f"ManifestTrust!{tag}"
    os.environ["BACKUP_SIGNING_KEY"] = signing_key
    erasure_src = Path(f".local/sb-src-erasures-{tag}").resolve()
    erasure_res = Path(f".local/sb-res-erasures-{tag}").resolve()
    replica_dir = Path(f".local/sb-offhost-replica-{tag}").resolve()
    backup_dest = Path(f".local/sb-staging-backups-{tag}").resolve()
    col_a = Path(f".local/sb-col-a-{tag}").resolve()
    col_b = Path(f".local/sb-col-b-{tag}").resolve()
    for d in (erasure_src, erasure_res, replica_dir, backup_dest, col_a, col_b):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)

    proj_src = f"sre-sb-src-{tag}"
    proj_res = f"sre-sb-res-{tag}"
    env_src = compose_env(proj_src, erasure_src, replica_dir, col_a, require_gate=False)
    env_res = compose_env(proj_res, erasure_res, replica_dir, col_b, require_gate=True)

    dump_dec = Path(f"/tmp/sb_db_{tag}.dec.dump")
    model_dec = Path(f"/tmp/sb_models_{tag}.dec.tar.gz")
    model_restored = Path(f"/tmp/sb_models_restored_{tag}")

    try:
        # 1. Start Source Stack & create Erase1, Erase2, KeepTenant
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

        erase1_r, h_erase1, erase1_svc, erase1_integ, erase1_lid = mk_tenant("Erase1")
        erase2_r, h_erase2, erase2_svc, erase2_integ, erase2_lid = mk_tenant("Erase2")
        keep_r, h_keep, keep_svc, keep_integ, keep_lid = mk_tenant("Keep")

        for svc, h, lid in [(erase1_svc, h_erase1, erase1_lid), (erase2_svc, h_erase2, erase2_lid), (keep_svc, h_keep, keep_lid)]:
            for _ in range(30):
                if any(x["source_event_id"] == lid for x in client.get(f"/api/v1/services/{svc}/logs", headers=h).json()["items"]):
                    break
                time.sleep(0.4)
            else:
                raise AssertionError(f"Log {lid} did not persist before backup")

        # Archive incident report for Erase1
        inc_id = str(uuid4())
        now_ns = time.time_ns()
        run_compose(
            env_src, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c",
            f"INSERT INTO incidents(id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,first_seen_ns,last_seen_ns) "
            f"VALUES ('{inc_id}','{erase1_r['org']}','{erase1_r['project']}','{erase1_svc}','{erase1_integ['environment']}','SB incident','medium','resolved',true,3,{now_ns},{now_ns});",
        )
        erase_rep_id = client.post(f"/api/v1/incidents/{inc_id}/reports", headers=h_erase1).json()["id"]
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_keep).status_code == 404

        # 2. Run scheduled encrypted backup into isolated staging destination
        sched_env = os.environ.copy()
        sched_env["BACKUP_KEY"] = backup_key
        sched_env["BACKUP_SIGNING_KEY"] = signing_key
        subprocess.run(
            [
                ".venv/bin/python", "-m", "backend.backup_scheduler",
                "--dest", str(backup_dest),
                "--compose-project", proj_src,
                "--interval-seconds", "1",
                "--max-runs", "1",
                "--key-id", f"staging-key-{tag}",
            ],
            check=True,
            env=sched_env,
        )
        latest_ptr = json.loads((backup_dest / "latest.json").read_text(encoding="utf-8"))
        manifest_path = backup_dest / latest_ptr["manifest"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        backup_run_dir = manifest_path.parent
        assert backup_key not in manifest_path.read_text(encoding="utf-8")
        assert signing_key not in manifest_path.read_text(encoding="utf-8")
        assert (backup_run_dir / "backup_manifest.sig").exists()

        # 3. Queue stale delivery, execute two accepted deletions, verify off-host checkpoint durability
        run_compose(env_src, "stop", "worker")
        stale_id = str(uuid4())
        assert client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {erase1_integ['api_key']}"},
            json={"service_name": "orders-api", "items": [{"source_event_id": stale_id, "event_ns": time.time_ns(), "body": "stale secret=TopSecretScheduled", "severity": "INFO"}]},
        ).status_code == 200
        stale_raw = run_compose(env_src, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "--raw", "XRANGE", "checkout:logs:v1", "-", "+").stdout.decode()
        stale_event_json = next(line for line in stale_raw.splitlines() if stale_id in line)

        del1 = client.delete(f"/api/v1/orgs/{erase1_r['org']}", headers=h_erase1)
        assert del1.status_code == 200
        older_ledger_bytes = (erasure_src / "erasure_ledger.jsonl").read_bytes()
        older_ckpt_bytes = (erasure_src / "erasure_checkpoint.json").read_bytes()

        del2 = client.delete(f"/api/v1/orgs/{erase2_r['org']}", headers=h_erase2)
        assert del2.status_code == 200
        del2_json = del2.json()

        # Verify BOTH off-host replica ledger AND checkpoint are ALREADY durable when API returns 200
        offhost_ckpt_path = replica_dir / "erasure_checkpoint.json"
        offhost_ledger_path = replica_dir / "erasure_ledger.jsonl"
        assert offhost_ckpt_path.exists() and offhost_ledger_path.exists(), "Off-host replica missing after DELETE 200"
        offhost_ckpt = json.loads(offhost_ckpt_path.read_text(encoding="utf-8"))
        assert offhost_ckpt["max_seq"] == del2_json["erasure_seq"]
        assert offhost_ckpt["ledger_digest"] == del2_json["ledger_digest"]
        offhost_entries = [json.loads(line) for line in offhost_ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(offhost_entries) == del2_json["erasure_seq"]
        assert offhost_entries[-1]["entry_digest"] == del2_json["ledger_digest"]

        # Destroy source host & original erasure mount (ONLY off-host replica_dir & backup_dest survive)
        run_compose(env_src, "down", "--volumes")
        shutil.rmtree(erasure_src, ignore_errors=True)

        # 3b. Negative authenticity checks BEFORE pg_restore, archive extraction, or model deserialization
        tamper_dir = Path(f"/tmp/sb_tamper_{tag}")
        shutil.copytree(backup_run_dir, tamper_dir)
        # Tamper db.dump.enc
        db_bytes = bytearray((tamper_dir / manifest["files"]["db"]).read_bytes())
        db_bytes[0] ^= 0xFF
        (tamper_dir / manifest["files"]["db"]).write_bytes(bytes(db_bytes))
        mod_db_res = subprocess.run(
            [".venv/bin/python", "-m", "backend.backup_scheduler", "--verify", str(tamper_dir)],
            env=sched_env, capture_output=True, text=True, check=False,
        )
        assert mod_db_res.returncode != 0, "Modified db.dump.enc was not rejected"

        # Substitute manifest (forged manifest with matching hash of tampered db, but invalid HMAC)
        forged_manifest = json.loads((tamper_dir / "backup_manifest.json").read_text(encoding="utf-8"))
        forged_manifest["artifact_hashes"]["db_dump_enc_sha256"] = sha256_file(tamper_dir / manifest["files"]["db"])
        (tamper_dir / "backup_manifest.json").write_text(json.dumps(forged_manifest, indent=2) + "\n", encoding="utf-8")
        sub_manifest_res = subprocess.run(
            [".venv/bin/python", "-m", "backend.backup_scheduler", "--verify", str(tamper_dir)],
            env=sched_env, capture_output=True, text=True, check=False,
        )
        assert sub_manifest_res.returncode != 0, "Substituted manifest was not rejected"
        shutil.rmtree(tamper_dir, ignore_errors=True)

        # Verify legitimate backup manifest HMAC + ciphertext hashes BEFORE decryption
        verify_ok = subprocess.run(
            [".venv/bin/python", "-m", "backend.backup_scheduler", "--verify", str(backup_run_dir)],
            env=sched_env, capture_output=True, text=True, check=True,
        )
        assert json.loads(verify_ok.stdout)["verified"] is True

        # 4. Restore scheduler-produced backup into fresh storage
        t_restore0 = time.perf_counter()
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis")
        for role, secret in [("sre_reader", "PG_READER"), ("sre_writer", "PG_WRITER")]:
            run_compose(env_res, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c", f"CREATE ROLE {role} LOGIN PASSWORD '{cfg[secret]}';")

        dec_file(backup_run_dir / manifest["files"]["db"], dump_dec, backup_key)
        run_compose(env_res, "exec", "-T", "db", "pg_restore", "-U", "postgres", "-d", "sre", "--no-owner", stdin_bytes=dump_dec.read_bytes())
        dump_dec.unlink()
        run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XADD", "checkout:logs:v1", "*", "event", stale_event_json)

        # Fresh-volume check (no .reopen_gate.json yet): api & worker must refuse to start
        fresh_no_gate_worker = run_compose(env_res, "run", "--rm", "--no-deps", "worker", "python", "-m", "backend.worker", check=False)
        fresh_no_gate_api = run_compose(
            env_res, "run", "--rm", "--no-deps", "api",
            "uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8443", "--ssl-certfile", "/cert.pem", "--ssl-keyfile", "/key.pem",
            check=False,
        )
        assert fresh_no_gate_worker.returncode != 0 and fresh_no_gate_api.returncode != 0

        # Case 1: Older ledger paired with its matching older checkpoint against current off-host checkpoint
        (erasure_res / "erasure_ledger.jsonl").write_bytes(older_ledger_bytes)
        (erasure_res / "erasure_checkpoint.json").write_bytes(older_ckpt_bytes)
        os.chmod(erasure_res / "erasure_ledger.jsonl", 0o600)
        os.chmod(erasure_res / "erasure_checkpoint.json", 0o600)

        older_res = run_compose(
            env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker",
            "python", "-m", "backend.reconcile_erasures",
            "--backup-time", manifest["backup_time"],
            "--checkpoint-file", "/app/.local/erasure-replica/erasure_checkpoint.json",
            check=False,
        )
        assert older_res.returncode == 2, f"Expected exit 2 for older ledger+checkpoint, got {older_res.returncode}"
        blocked_worker = run_compose(env_res, "run", "--rm", "--no-deps", "worker", "python", "-m", "backend.worker", check=False)
        blocked_api = run_compose(
            env_res, "run", "--rm", "--no-deps", "api",
            "uvicorn", "backend.api:app", "--host", "0.0.0.0", "--port", "8443", "--ssl-certfile", "/cert.pem", "--ssl-keyfile", "/key.pem",
            check=False,
        )
        assert blocked_worker.returncode != 0 and blocked_api.returncode != 0

        # Case 2: Complete ledger + current independent checkpoint recovered from off-host replica_dir alone
        shutil.copy2(offhost_ledger_path, erasure_res / "erasure_ledger.jsonl")
        os.chmod(erasure_res / "erasure_ledger.jsonl", 0o600)
        rec_ok = json.loads(
            run_compose(
                env_res, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker",
                "python", "-m", "backend.reconcile_erasures",
                "--backup-time", manifest["backup_time"],
                "--checkpoint-file", "/app/.local/erasure-replica/erasure_checkpoint.json",
            ).stdout.decode()
        )
        assert rec_ok["db"][erase1_r["org"]]["deleted_rows"] > 0
        assert rec_ok["db"][erase2_r["org"]]["deleted_rows"] > 0
        assert rec_ok["scrubbed_stream_entries"] == 1

        quar = run_compose(env_res, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "XRANGE", "checkout:quarantine", "-", "+").stdout.decode()
        assert "erased_tenant_reconciled" in quar and "TopSecretScheduled" not in quar

        # Decrypt & verify restored model artifacts against manifest hashes + forecast parity
        dec_file(backup_run_dir / manifest["files"]["models"], model_dec, backup_key)
        model_restored.mkdir(parents=True, exist_ok=True)
        with tarfile.open(model_dec, "r:gz") as tf:
            tf.extractall(model_restored)
        model_dec.unlink()
        for rel, expected_hash in manifest["artifact_hashes"]["model_files"].items():
            assert sha256_file(model_restored / rel) == expected_hash, f"Hash mismatch for {rel}"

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

        # 5. Reopen api + worker & verify erasures, report controls, and survival
        run_compose(env_res, "up", "-d", "--wait", "--wait-timeout", "120", "api", "worker")
        wait_api()
        reopen_s = round(time.perf_counter() - t_restore0, 3)
        backup_age_s = round((datetime.now(timezone.utc) - datetime.fromisoformat(manifest["backup_time"])).total_seconds(), 3)

        assert client.post("/api/v1/auth/login", json={"email": f"erase1-{tag}@sre.local", "password": "StagePass!8"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"email": f"erase2-{tag}@sre.local", "password": "StagePass!8"}).status_code == 401
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_erase1).status_code in (401, 404)

        h_keep2 = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": f"keep-{tag}@sre.local", "password": "StagePass!8"}).json()["access_token"]}
        assert client.get(f"/api/v1/reports/{erase_rep_id}", headers=h_keep2).status_code == 404
        keep_logs = client.get(f"/api/v1/services/{keep_svc}/logs", headers=h_keep2).json()["items"]
        assert any(x["source_event_id"] == keep_lid for x in keep_logs)

        print(json.dumps({
            "source_revision": manifest["source_revision"],
            "backup_id": manifest["backup_id"],
            "latest_recoverable_data_point": manifest["backup_time"],
            "backup_age_s": backup_age_s,
            "latest_recoverable_erasure_point": offhost_ckpt,
            "fresh_no_gate_worker_exit": fresh_no_gate_worker.returncode,
            "fresh_no_gate_api_exit": fresh_no_gate_api.returncode,
            "modified_archive_verify_exit": mod_db_res.returncode,
            "substituted_manifest_verify_exit": sub_manifest_res.returncode,
            "older_ledger_pair_gate_exit": older_res.returncode,
            "blocked_worker_exit": blocked_worker.returncode,
            "blocked_api_exit": blocked_api.returncode,
            "reconcile_pass": rec_ok,
            "end_to_end_reopen_s": reopen_s,
            "restored_model_verified": True,
        }, indent=2))
        print("Phase 8 scheduled encrypted backup & restore rehearsal PASSED")
    finally:
        run_compose(env_src, "down", "--volumes", check=False)
        run_compose(env_res, "down", "--volumes", check=False)
        for d in (erasure_src, erasure_res, replica_dir, backup_dest, col_a, col_b, model_restored):
            shutil.rmtree(d, ignore_errors=True)
        for f in (dump_dec, model_dec):
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
