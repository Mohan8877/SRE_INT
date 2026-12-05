"""Reconcile durable erasure records against a restored database and Redis streams."""

import argparse
from datetime import datetime
import json
import os
import sys
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .erasure import get_ledger_path, load_erasure_states, purge_org_db, record_erasure, scrub_erased_streams
from .shared import ALL_STREAMS, queue


def verify_ledger_freshness(
    ledger_path: Path | None,
    backup_time: str | None,
    ledger_checkpoint: str | None,
) -> None:
    path = get_ledger_path(ledger_path)
    if not path.exists():
        raise RuntimeError(f"Refusing reopen: erasure ledger missing at {path}")
    if backup_time is not None:
        if not ledger_checkpoint:
            raise RuntimeError("Refusing reopen: missing --ledger-checkpoint for backup-time verification")
        b_dt = datetime.fromisoformat(backup_time)
        l_dt = datetime.fromisoformat(ledger_checkpoint)
        if l_dt < b_dt:
            raise RuntimeError(
                f"Refusing reopen: erasure ledger checkpoint ({ledger_checkpoint}) predates database backup ({backup_time})"
            )


def reconcile(
    ledger_path: Path | None = None,
    backup_time: str | None = None,
    ledger_checkpoint: str | None = None,
) -> dict:
    verify_ledger_freshness(ledger_path, backup_time, ledger_checkpoint)
    states = load_erasure_states(ledger_path)
    erased_orgs = set(states.keys())
    db_summary = {}
    if erased_orgs:
        with psycopg.connect(
            host=os.getenv("PGHOST", "db"),
            dbname=os.getenv("PGDATABASE", "sre"),
            user=os.getenv("PGUSER", "postgres"),
            password=os.environ["PG_ADMIN"],
            row_factory=dict_row,
        ) as db:
            for org_id, meta in states.items():
                counts = purge_org_db(db, UUID(org_id))
                total_deleted = sum(counts.values())
                db_summary[org_id] = {"deleted_rows": total_deleted, "previously_status": meta["status"]}
                if meta["status"] != "completed":
                    record_erasure(org_id, meta["requested_by"], status="completed", ledger_path=ledger_path)
    stream_summary = scrub_erased_streams(queue, erased_orgs, ALL_STREAMS)
    return {"erased_orgs": sorted(erased_orgs), "db": db_summary, **stream_summary}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=None)
    parser.add_argument("--backup-time", default=None)
    parser.add_argument("--ledger-checkpoint", default=None)
    args = parser.parse_args()
    try:
        print(json.dumps(reconcile(args.ledger, args.backup_time, args.ledger_checkpoint), indent=2))
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
