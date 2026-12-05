"""Durable, minimal, retryable tenant erasure ledger and DB/stream reconciliation."""

import fcntl
import hashlib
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


def get_checkpoint_path(override: Path | None = None) -> Path:
    return override or Path(
        os.getenv("ERASURE_CHECKPOINT_PATH", str(get_ledger_path().parent / "erasure_checkpoint.json"))
    )


def get_reopen_gate_path(override: Path | None = None) -> Path:
    return override or Path(
        os.getenv("ERASURE_GATE_PATH", str(get_ledger_path().parent / ".reopen_gate.json"))
    )


def get_replica_dir() -> Path | None:
    raw = os.getenv("ERASURE_REPLICA_DIR", "").strip()
    return Path(raw) if raw else None


def _canonical_digest(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def write_reopen_gate(
    allowed: bool,
    reason: str = "",
    max_seq: int = 0,
    ledger_digest: str = "",
    gate_path: Path | None = None,
) -> dict:
    payload = {
        "allowed": bool(allowed),
        "reason": reason,
        "max_seq": max_seq,
        "ledger_digest": ledger_digest,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_json_atomic(get_reopen_gate_path(gate_path), payload)
    return payload


def verify_reopen_gate(gate_path: Path | None = None) -> None:
    path = get_reopen_gate_path(gate_path)
    required = os.getenv("REQUIRE_RECONCILE_GATE", "0") == "1"
    if not path.exists():
        if required:
            raise RuntimeError(f"Refusing startup: erasure reconcile gate missing at {path}")
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("allowed"):
        raise RuntimeError(f"Refusing startup: erasure reconcile gate blocked ({data.get('reason', 'unverified')})")


def record_erasure(
    org_id: str,
    requested_by: str,
    status: str = "pending",
    ledger_path: Path | None = None,
    checkpoint_path: Path | None = None,
) -> dict:
    """Append a minimal, sequenced, hash-chained, fsynced erasure record (no PII or payloads)."""
    path = get_ledger_path(ledger_path)
    ckpt_path = get_checkpoint_path(checkpoint_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    flags = os.O_RDWR | os.O_CREAT
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.lseek(fd, 0, os.SEEK_SET)
        chunks = []
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
            chunks.append(buf)
        existing_text = b"".join(chunks).decode("utf-8")
        last_seq = 0
        prev_digest = "0" * 64
        for line in existing_text.splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            last_seq = int(item["seq"])
            prev_digest = item["entry_digest"]

        now_iso = datetime.now(timezone.utc).isoformat()
        core = {
            "seq": last_seq + 1,
            "prev_digest": prev_digest,
            "org_id": str(org_id),
            "requested_at": now_iso,
            "requested_by": str(requested_by),
            "status": status,
        }
        entry = {**core, "entry_digest": _canonical_digest(core)}
        os.lseek(fd, 0, os.SEEK_END)
        os.write(fd, (json.dumps(entry) + "\n").encode("utf-8"))
        os.fsync(fd)

        prev_ckpt = {}
        if ckpt_path.exists():
            try:
                prev_ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prev_ckpt = {}
        ckpt_data = {
            "max_seq": entry["seq"],
            "ledger_digest": entry["entry_digest"],
            "last_accepted_seq": entry["seq"] if status == "pending" else prev_ckpt.get("last_accepted_seq", entry["seq"]),
            "last_accepted_at": now_iso if status == "pending" else prev_ckpt.get("last_accepted_at", now_iso),
            "updated_at": now_iso,
        }
        _write_json_atomic(ckpt_path, ckpt_data)
        replica_dir = get_replica_dir()
        if replica_dir is not None:
            replica_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(replica_dir, 0o700)
            except OSError:
                pass
            rep_ledger = replica_dir / "erasure_ledger.jsonl"
            rep_tmp = rep_ledger.with_suffix(".jsonl.tmp")
            rep_fd = os.open(rep_tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                full_ledger = (existing_text.rstrip("\n") + "\n" if existing_text.strip() else "") + json.dumps(entry) + "\n"
                os.write(rep_fd, full_ledger.encode("utf-8"))
                os.fsync(rep_fd)
            finally:
                os.close(rep_fd)
            os.replace(rep_tmp, rep_ledger)
            _write_json_atomic(replica_dir / "erasure_checkpoint.json", ckpt_data)
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return entry


def verify_ledger_chain(ledger_path: Path | None = None) -> tuple[list[dict], int, str]:
    """Verify monotonic sequence numbers and SHA-256 hash chain over the erasure ledger."""
    path = get_ledger_path(ledger_path)
    if not path.exists():
        raise RuntimeError(f"Refusing reopen: erasure ledger missing at {path}")
    entries: list[dict] = []
    expected_seq = 1
    expected_prev = "0" * 64
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        seq = item.get("seq")
        if seq != expected_seq:
            raise RuntimeError(f"Refusing reopen: erasure ledger sequence gap/mismatch (expected {expected_seq}, got {seq})")
        if item.get("prev_digest") != expected_prev:
            raise RuntimeError(f"Refusing reopen: erasure ledger prev_digest mismatch at seq {seq}")
        core = {
            "seq": item["seq"],
            "prev_digest": item["prev_digest"],
            "org_id": item["org_id"],
            "requested_at": item["requested_at"],
            "requested_by": item["requested_by"],
            "status": item["status"],
        }
        expected_digest = _canonical_digest(core)
        if item.get("entry_digest") != expected_digest:
            raise RuntimeError(f"Refusing reopen: erasure ledger entry_digest mismatch at seq {seq}")
        entries.append(item)
        expected_seq += 1
        expected_prev = expected_digest
    return entries, len(entries), expected_prev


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
