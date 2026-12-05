"""Durable, minimal, retryable tenant erasure ledger and DB/stream reconciliation."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

ERASURE_TABLES = (
    "incident_reports",
    "incident_feedback",
    "root_cause_hypotheses",
    "incident_evidence",
    "incidents",
    "metric_forecasts",
    "metric_anomaly_scores",
    "log_anomaly_scores",
    "log_events",
    "metric_samples",
    "spans",
    "deployment_events",
)


def get_ledger_path(override: Path | None = None) -> Path:
    return override or Path(os.getenv("ERASURE_LEDGER_PATH", "/app/.local/erasures/erasure_ledger.jsonl"))


def record_erasure(
    org_id: str,
    requested_by: str,
    status: str = "pending",
    ledger_path: Path | None = None,
) -> dict:
    """Append a minimal, fsynced erasure record (no PII or payloads)."""
    path = get_ledger_path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    entry = {
        "org_id": str(org_id),
        "requested_at": datetime.now(timezone.utc).isoformat(),
        "requested_by": str(requested_by),
        "status": status,
    }
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, (json.dumps(entry) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    return entry


def load_erasure_states(ledger_path: Path | None = None) -> dict[str, dict]:
    """Return latest state per org_id from the append-only erasure ledger."""
    path = get_ledger_path(ledger_path)
    if not path.exists():
        return {}
    states: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        states[item["org_id"]] = item
    return states


def purge_org_db(db, org_id: UUID) -> dict[str, int]:
    """Idempotently delete all database records belonging to org_id."""
    counts: dict[str, int] = {}
    svcs = db.execute("SELECT id, project FROM services WHERE org=%s", (org_id,)).fetchall()
    for svc in svcs:
        db.execute("SELECT set_config('sre.org',%s,true)", (str(org_id),))
        db.execute("SELECT set_config('sre.project',%s,true)", (str(svc["project"]),))
        db.execute("SELECT set_config('sre.service',%s,true)", (str(svc["id"]),))
        for tbl in ERASURE_TABLES:
            cur = db.execute(f"DELETE FROM {tbl} WHERE org=%s AND service=%s", (org_id, svc["id"]))
            counts[tbl] = counts.get(tbl, 0) + (cur.rowcount or 0)
    cur_k = db.execute("DELETE FROM keys WHERE integration IN (SELECT id FROM integrations WHERE org=%s)", (org_id,))
    counts["keys"] = cur_k.rowcount or 0
    actors = [
        r["actor"]
        for r in db.execute("SELECT actor FROM memberships WHERE org=%s", (org_id,)).fetchall()
    ]
    for tbl, col in (
        ("service_dependencies", "org"),
        ("integration_heartbeats", "org"),
        ("integrations", "org"),
        ("grants", "org"),
        ("services", "org"),
        ("telemetry_quotas", "org"),
        ("projects", "org"),
        ("memberships", "org"),
    ):
        cur = db.execute(f"DELETE FROM {tbl} WHERE {col}=%s", (org_id,))
        counts[tbl] = cur.rowcount or 0
    for act in actors:
        still_member = db.execute("SELECT 1 FROM memberships WHERE actor=%s LIMIT 1", (act,)).fetchone()
        if not still_member:
            db.execute("DELETE FROM sessions WHERE actor=%s", (act,))
            db.execute("DELETE FROM password_reset_tokens WHERE actor=%s", (act,))
            cur_a = db.execute("DELETE FROM accounts WHERE id=%s", (act,))
            counts["accounts"] = counts.get("accounts", 0) + (cur_a.rowcount or 0)
    cur_o = db.execute("DELETE FROM organizations WHERE id=%s", (org_id,))
    counts["organizations"] = cur_o.rowcount or 0
    return counts


def scrub_erased_streams(queue_conn, erased_orgs: set[str], streams: tuple[str, ...]) -> dict:
    """Remove any stale queued deliveries belonging to erased organizations without retaining payloads."""
    removed = 0
    for stream in streams:
        entries = queue_conn.xrange(stream, "-", "+")
        for entry_id, fields in entries:
            raw = fields.get("event")
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if str(ev.get("org")) in erased_orgs:
                with queue_conn.pipeline() as pipe:
                    pipe.xadd(
                        "checkout:quarantine",
                        {"stream": stream, "entry": entry_id, "reason": "erased_tenant_reconciled", "org_id": str(ev.get("org"))},
                    )
                    pipe.xack(stream, "persist", entry_id)
                    pipe.xdel(stream, entry_id)
                    pipe.execute()
                removed += 1
    return {"scrubbed_stream_entries": removed}
