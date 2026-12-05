"""Phase 8 retention automation verification on an isolated Compose stack."""

from datetime import datetime, timedelta, timezone
import json
import os
import shutil
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
UI_PORT = "19445"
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
            "CHECKOUT_HOST_PORT": "16052",
            "CART_HOST_PORT": "18072",
            "OWNED_APP_PORT": "18098",
            "ERASURE_DIR": str(erasure_dir),
            "COLLECTOR_STATE": str(collector_dir),
        }
    )
    return env


def run_compose(env: dict, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", *args],
        env=env,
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


def redis_cli(env: dict, *args: str) -> str:
    return run_compose(
        env, "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", *args
    ).stdout.decode()


def main():
    tag = uuid4().hex[:8]
    erasure_dir = Path(f".local/ret-erasures-{tag}").resolve()
    col_dir = Path(f".local/ret-col-{tag}").resolve()
    erasure_dir.mkdir(parents=True, exist_ok=True)
    col_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(erasure_dir, 0o700)

    # Sentinel erasure ledger & checkpoint that cleanup must NEVER touch
    ledger_file = erasure_dir / "erasure_ledger.jsonl"
    ckpt_file = erasure_dir / "erasure_checkpoint.json"
    ledger_bytes = json.dumps({"seq": 1, "org_id": str(uuid4()), "status": "completed"}).encode() + b"\n"
    ckpt_bytes = json.dumps({"max_seq": 1, "ledger_digest": "abc"}).encode() + b"\n"
    ledger_file.write_bytes(ledger_bytes)
    ckpt_file.write_bytes(ckpt_bytes)

    proj = f"sre-ret-{tag}"
    env = compose_env(proj, erasure_dir, col_dir)

    try:
        run_compose(env, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "seed", "api", "worker")
        wait_api()

        # Create synthetic tenant + service + integration + initial live log
        r = client.post(
            "/api/v1/auth/register-org",
            json={"organization_name": f"RetOrg-{tag}", "email": f"ret-{tag}@sre.local", "password": "StagePass!8"},
        ).json()
        h = {"Authorization": "Bearer " + r["access_token"]}
        svc = client.post(f"/api/v1/projects/{r['project']}/services", headers=h, json={"name": "orders-api"}).json()["service"]
        integ = client.post(f"/api/v1/services/{svc}/integrations", headers=h).json()
        live_lid = str(uuid4())
        assert client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {integ['api_key']}"},
            json={"service_name": "orders-api", "items": [{"source_event_id": live_lid, "event_ns": time.time_ns(), "body": "live log", "severity": "INFO"}]},
        ).status_code == 200

        for _ in range(30):
            if any(x["source_event_id"] == live_lid for x in client.get(f"/api/v1/services/{svc}/logs", headers=h).json()["items"]):
                break
            time.sleep(0.4)
        else:
            raise AssertionError("Initial live log did not persist")

        # Stop worker so we can place deterministic boundary records without live interference
        run_compose(env, "stop", "worker")

        # Choose synthetic reference `now` 30 days in the future so explicit old Redis IDs stay well below current wall-clock IDs
        # Wait: existing live log in checkout:logs:v1 already has current wall-clock ms!
        # To test explicit IDs around `cutoff_ms` while keeping Redis IDs monotonic, set `now = wall_now + 10 days`!
        wall_now = datetime.now(timezone.utc)
        ref_now = wall_now + timedelta(days=10)
        ref_now_iso = ref_now.isoformat()

        pg_cutoff_ns = int((ref_now - timedelta(days=7)).timestamp() * 1_000_000_000)
        stream_cutoff_ms = int((ref_now - timedelta(hours=24)).timestamp() * 1000)
        quar_cutoff_ms = int((ref_now - timedelta(days=7)).timestamp() * 1000)

        # 1. Seed PostgreSQL log_events: before, at, and after 7-day cutoff
        pg_before_id = str(uuid4())
        pg_at_id = str(uuid4())
        pg_after_id = str(uuid4())
        sql_rows = [
            (pg_before_id, pg_cutoff_ns - 1_000_000_000, "pg before cutoff"),
            (pg_at_id, pg_cutoff_ns, "pg at cutoff"),
            (pg_after_id, pg_cutoff_ns + 1_000_000_000, "pg after cutoff"),
        ]
        for sid, ens, body in sql_rows:
            run_compose(
                env, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-c",
                f"INSERT INTO log_events(org,project,service,integration,source_event_id,event_ns,body,severity,trace_id) "
                f"VALUES ('{r['org']}','{r['project']}','{svc}','{integ['integration']}','{sid}',{ens},'{body}','INFO','');",
            )

        # 2. Seed Redis checkout:logs:v1 (acknowledged before/at/after 24h cutoff + expired pending entry)
        pending_lid = str(uuid4())
        ev_template = lambda lid, ens, body: json.dumps({
            "org": r["org"],
            "project": r["project"],
            "service": svc,
            "integration": integ["integration"],
            "source_event_id": lid,
            "event_ns": ens,
            "body": body,
            "severity": "INFO",
            "trace_id": "",
        })
        id_pend = f"{stream_cutoff_ms - 5000}-0"
        id_before = f"{stream_cutoff_ms - 1000}-0"
        id_at = f"{stream_cutoff_ms}-0"
        id_after = f"{stream_cutoff_ms + 1000}-0"

        redis_cli(env, "XADD", "checkout:logs:v1", id_pend, "event", ev_template(pending_lid, (stream_cutoff_ms - 5000) * 1_000_000, "expired pending unprocessed"))
        redis_cli(env, "XADD", "checkout:logs:v1", id_before, "event", ev_template(str(uuid4()), (stream_cutoff_ms - 1000) * 1_000_000, "ack before"))
        redis_cli(env, "XADD", "checkout:logs:v1", id_at, "event", ev_template(str(uuid4()), stream_cutoff_ms * 1_000_000, "ack at"))
        redis_cli(env, "XADD", "checkout:logs:v1", id_after, "event", ev_template(str(uuid4()), (stream_cutoff_ms + 1000) * 1_000_000, "ack after"))

        # Read all 4 into group `persist`, XACK only id_before, id_at, id_after (leaving id_pend pending!)
        redis_cli(env, "XREADGROUP", "GROUP", "persist", "test-consumer", "COUNT", "10", "STREAMS", "checkout:logs:v1", ">")
        redis_cli(env, "XACK", "checkout:logs:v1", "persist", id_before, id_at, id_after)

        # Also add an expired-but-unread entry on telemetry:deployments:v1 (group last-delivered-id is 0-0)
        unread_dep_id = f"{stream_cutoff_ms - 3000}-0"
        redis_cli(env, "XADD", "telemetry:deployments:v1", unread_dep_id, "event", json.dumps({"org": r["org"], "source_event_id": str(uuid4())}))

        # 3. Seed Redis checkout:quarantine: before, at, and after 7-day cutoff
        q_before = f"{quar_cutoff_ms - 1000}-0"
        q_at = f"{quar_cutoff_ms}-0"
        q_after = f"{quar_cutoff_ms + 1000}-0"
        redis_cli(env, "XADD", "checkout:quarantine", q_before, "reason", "q_before")
        redis_cli(env, "XADD", "checkout:quarantine", q_at, "reason", "q_at")
        redis_cli(env, "XADD", "checkout:quarantine", q_after, "reason", "q_after")

        # 4. Run retention cleanup PASS 1
        pass1 = json.loads(
            run_compose(
                env, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker",
                "python", "-m", "backend.retention_cleanup", "--now", ref_now_iso,
            ).stdout.decode()
        )
        # Verify pass1 counts
        # Note: live_lid was at wall_now (< pg_cutoff_ns since ref_now = wall_now + 10d -> pg_cutoff = wall_now + 3d!), so live_lid is also deleted!
        # Let's verify exact retained IDs in DB: only pg_after_id remains!
        assert pass1["postgres_logs"]["deleted"] == 3, f"Expected 3 deleted PG logs (live_lid + before + at), got {pass1['postgres_logs']}"
        assert pass1["postgres_logs"]["retained"] == 1, f"Expected 1 retained PG log (pg_after_id), got {pass1['postgres_logs']}"

        # Redis checkout:logs:v1: live_lid + id_before + id_at deleted (3); id_pend + id_after retained (2); pending=1
        logs_stream = pass1["redis_streams"]["streams"]["checkout:logs:v1"]
        assert logs_stream["deleted"] == 3, f"Expected 3 deleted ack log entries, got {logs_stream}"
        assert logs_stream["retained"] == 2, f"Expected 2 retained log entries (pending + after), got {logs_stream}"
        assert logs_stream["pending"] == 1, f"Expected 1 pending log entry, got {logs_stream}"

        # Redis telemetry:deployments:v1: unread entry preserved!
        dep_stream = pass1["redis_streams"]["streams"]["telemetry:deployments:v1"]
        assert dep_stream["deleted"] == 0 and dep_stream["retained"] == 1

        # Redis checkout:quarantine: q_before + q_at deleted (2); q_after retained (1)
        assert pass1["redis_quarantine"]["deleted"] == 2
        assert pass1["redis_quarantine"]["retained"] == 1

        # Verify erasure ledger & checkpoint untouched
        assert ledger_file.read_bytes() == ledger_bytes
        assert ckpt_file.read_bytes() == ckpt_bytes

        # 5. Run retention cleanup PASS 2 (idempotency)
        pass2 = json.loads(
            run_compose(
                env, "run", "--rm", "-e", f"PG_ADMIN={cfg['PG_ADMIN']}", "worker",
                "python", "-m", "backend.retention_cleanup", "--now", ref_now_iso,
            ).stdout.decode()
        )
        assert pass2["postgres_logs"]["deleted"] == 0 and pass2["postgres_logs"]["retained"] == 1
        assert pass2["redis_streams"]["deleted"] == 0 and pass2["redis_streams"]["pending"] == 1
        assert pass2["redis_quarantine"]["deleted"] == 0 and pass2["redis_quarantine"]["retained"] == 1

        # 6. Restart worker and prove the expired-but-unprocessed pending entry can still be processed
        # Delete the unread deployment dummy entry first so worker doesn't quarantine it
        redis_cli(env, "XDEL", "telemetry:deployments:v1", unread_dep_id)
        time.sleep(2.2)  # exceed worker xautoclaim min_idle_time (2000ms)
        run_compose(env, "up", "-d", "--wait", "--wait-timeout", "60", "worker")

        for _ in range(30):
            items = client.get(f"/api/v1/services/{svc}/logs", headers=h).json()["items"]
            if any(x["source_event_id"] == pending_lid for x in items):
                break
            time.sleep(0.4)
        else:
            raise AssertionError("Expired pending stream entry was not processed after worker restart")

        print(json.dumps({
            "ref_now": ref_now_iso,
            "pass1": pass1,
            "pass2": pass2,
            "expired_pending_processed": True,
            "erasure_ledger_untouched": True,
        }, indent=2))
        print("Phase 8 retention automation verification PASSED")
    finally:
        run_compose(env, "down", "--volumes", check=False)
        shutil.rmtree(erasure_dir, ignore_errors=True)
        shutil.rmtree(col_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
