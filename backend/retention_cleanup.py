"""Scheduled, bounded telemetry retention cleanup for PostgreSQL logs and Redis streams."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import time

import psycopg
from psycopg.rows import dict_row
from redis.exceptions import ResponseError

from .shared import ALL_STREAMS, GROUP, queue

LOG_RETENTION_DAYS = 7
STREAM_ACK_RETENTION_HOURS = 24
QUARANTINE_RETENTION_DAYS = 7


def _entry_ms(entry_id: str) -> int:
    return int(entry_id.split("-", 1)[0])


def _next_stream_id(entry_id: str) -> str:
    ms, seq = entry_id.split("-", 1)
    return f"{ms}-{int(seq) + 1}"


def cleanup_postgres_logs(
    db,
    cutoff_ns: int,
    batch_size: int = 1000,
    max_deletes: int = 10000,
) -> dict:
    """Delete stored log_events with event_ns <= cutoff_ns in bounded batches."""
    total_deleted = 0
    while total_deleted < max_deletes:
        limit = min(batch_size, max_deletes - total_deleted)
        cur = db.execute(
            """DELETE FROM log_events
            WHERE id IN (
                SELECT id FROM log_events
                WHERE event_ns <= %s
                ORDER BY id
                LIMIT %s
            )""",
            (cutoff_ns, limit),
        )
        deleted = cur.rowcount or 0
        total_deleted += deleted
        if deleted < limit:
            break
    retained = db.execute("SELECT count(*) AS cnt FROM log_events").fetchone()["cnt"]
    return {"deleted": total_deleted, "retained": retained, "cutoff_ns": cutoff_ns}


def cleanup_acknowledged_streams(
    queue_conn,
    cutoff_ms: int,
    streams: tuple[str, ...] = ALL_STREAMS,
    batch_size: int = 500,
    max_deletes: int = 10000,
) -> dict:
    """Delete acknowledged stream entries with Redis ID ms <= cutoff_ms while preserving unread & pending."""
    summary: dict[str, dict] = {}
    total_deleted = 0
    total_retained = 0
    total_pending = 0

    for stream in streams:
        try:
            groups = queue_conn.xinfo_groups(stream)
        except ResponseError:
            summary[stream] = {"deleted": 0, "retained": 0, "pending": 0}
            continue

        grp = next((g for g in groups if g.get("name") == GROUP), None)
        if grp is None:
            retained = queue_conn.xlen(stream)
            summary[stream] = {"deleted": 0, "retained": retained, "pending": 0}
            total_retained += retained
            continue

        last_delivered = grp.get("last-delivered-id", "0-0")
        pending_info = queue_conn.xpending(stream, GROUP)
        pending_count = int(pending_info["pending"])
        pending_ids: set[str] = set()
        if pending_count > 0:
            p_rows = queue_conn.xpending_range(stream, GROUP, "-", "+", max(pending_count + 100, 1000))
            pending_ids = {r["message_id"] for r in p_rows}

        deleted_stream = 0
        if last_delivered != "0-0" and total_deleted < max_deletes:
            cursor = "-"
            while total_deleted < max_deletes:
                chunk = queue_conn.xrange(stream, cursor, last_delivered, count=batch_size)
                if not chunk:
                    break
                to_del = []
                reached_newer = False
                for entry_id, _fields in chunk:
                    if _entry_ms(entry_id) > cutoff_ms:
                        reached_newer = True
                        break
                    if entry_id not in pending_ids:
                        to_del.append(entry_id)
                        if total_deleted + len(to_del) >= max_deletes:
                            break
                if to_del:
                    queue_conn.xdel(stream, *to_del)
                    deleted_stream += len(to_del)
                    total_deleted += len(to_del)
                if reached_newer or len(chunk) < batch_size:
                    break
                cursor = _next_stream_id(chunk[-1][0])

        retained = queue_conn.xlen(stream)
        summary[stream] = {"deleted": deleted_stream, "retained": retained, "pending": pending_count}
        total_retained += retained
        total_pending += pending_count

    return {
        "deleted": total_deleted,
        "retained": total_retained,
        "pending": total_pending,
        "cutoff_ms": cutoff_ms,
        "streams": summary,
    }


def cleanup_quarantine(
    queue_conn,
    cutoff_ms: int,
    stream: str = "checkout:quarantine",
    batch_size: int = 500,
    max_deletes: int = 10000,
) -> dict:
    """Delete quarantine stream entries with Redis ID ms <= cutoff_ms in bounded batches."""
    deleted = 0
    cursor = "-"
    while deleted < max_deletes:
        chunk = queue_conn.xrange(stream, cursor, "+", count=batch_size)
        if not chunk:
            break
        to_del = []
        reached_newer = False
        for entry_id, _fields in chunk:
            if _entry_ms(entry_id) > cutoff_ms:
                reached_newer = True
                break
            to_del.append(entry_id)
            if deleted + len(to_del) >= max_deletes:
                break
        if to_del:
            queue_conn.xdel(stream, *to_del)
            deleted += len(to_del)
        if reached_newer or len(chunk) < batch_size:
            break
        cursor = _next_stream_id(chunk[-1][0])

    retained = queue_conn.xlen(stream)
    return {"deleted": deleted, "retained": retained, "cutoff_ms": cutoff_ms}


def run_retention_once(
    now: datetime | None = None,
    batch_size: int = 1000,
    max_deletes: int = 10000,
) -> dict:
    """Execute one bounded retention cleanup pass across PostgreSQL logs, Redis streams, and quarantine."""
    ref = now or datetime.now(timezone.utc)
    log_cutoff_ns = int((ref - timedelta(days=LOG_RETENTION_DAYS)).timestamp() * 1_000_000_000)
    stream_cutoff_ms = int((ref - timedelta(hours=STREAM_ACK_RETENTION_HOURS)).timestamp() * 1000)
    quar_cutoff_ms = int((ref - timedelta(days=QUARANTINE_RETENTION_DAYS)).timestamp() * 1000)

    with psycopg.connect(
        host=os.getenv("PGHOST", "db"),
        dbname=os.getenv("PGDATABASE", "sre"),
        user=os.getenv("PGUSER", "postgres"),
        password=os.environ["PG_ADMIN"],
        row_factory=dict_row,
    ) as db:
        pg_summary = cleanup_postgres_logs(db, log_cutoff_ns, batch_size=batch_size, max_deletes=max_deletes)

    stream_summary = cleanup_acknowledged_streams(queue, stream_cutoff_ms, batch_size=min(batch_size, 500), max_deletes=max_deletes)
    quar_summary = cleanup_quarantine(queue, quar_cutoff_ms, batch_size=min(batch_size, 500), max_deletes=max_deletes)
    return {
        "ran_at": ref.isoformat(),
        "postgres_logs": pg_summary,
        "redis_streams": stream_summary,
        "redis_quarantine": quar_summary,
    }


def run_scheduler(interval_seconds: float = 3600.0, max_runs: int | None = 1, batch_size: int = 1000, max_deletes: int = 10000):
    count = 0
    while max_runs is None or count < max_runs:
        res = run_retention_once(batch_size=batch_size, max_deletes=max_deletes)
        print(json.dumps(res, indent=2), flush=True)
        count += 1
        if max_runs is None or count < max_runs:
            time.sleep(interval_seconds)


def main():
    parser = argparse.ArgumentParser(description="Scheduled bounded telemetry retention cleanup")
    parser.add_argument("--now", default=None, help="Override UTC reference timestamp (ISO-8601)")
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--max-deletes", type=int, default=10000)
    parser.add_argument("--interval-seconds", type=float, default=3600.0)
    parser.add_argument("--max-runs", type=int, default=1)
    args = parser.parse_args()
    if args.now:
        res = run_retention_once(
            now=datetime.fromisoformat(args.now),
            batch_size=args.batch_size,
            max_deletes=args.max_deletes,
        )
        print(json.dumps(res, indent=2))
        return
    run_scheduler(
        interval_seconds=args.interval_seconds,
        max_runs=args.max_runs if args.max_runs > 0 else None,
        batch_size=args.batch_size,
        max_deletes=args.max_deletes,
    )


if __name__ == "__main__":
    main()
