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

from .erasure import (
    get_ledger_path,
    load_erasure_states,
    purge_org_db,
    record_erasure,
    scrub_erased_streams,
    verify_ledger_chain,
    write_reopen_gate,
)
from .shared import ALL_STREAMS, queue


def verify_ledger_recovery(
    ledger_path: Path | None,
    backup_time: str | None,
    ledger_checkpoint: str | None,
    expected_seq: int | None = None,
    expected_digest: str | None = None,
    checkpoint_file: Path | None = None,
) -> tuple[int, str]:
    entries, max_seq, ledger_digest = verify_ledger_chain(ledger_path)

    if checkpoint_file is not None:
        if not checkpoint_file.exists():
            raise RuntimeError(f"Refusing reopen: erasure checkpoint evidence missing at {checkpoint_file}")
        ckpt = json.loads(checkpoint_file.read_text(encoding="utf-8"))
        if expected_seq is None:
            expected_seq = int(ckpt["max_seq"])
        if expected_digest is None:
            expected_digest = ckpt["ledger_digest"]
        if not ledger_checkpoint:
            ledger_checkpoint = ckpt.get("updated_at")

    if backup_time is not None:
        if not ledger_checkpoint:
            raise RuntimeError("Refusing reopen: missing --ledger-checkpoint for backup-time verification")
        b_dt = datetime.fromisoformat(backup_time)
        l_dt = datetime.fromisoformat(ledger_checkpoint)
        if l_dt < b_dt:
            raise RuntimeError(
                f"Refusing reopen: erasure ledger checkpoint ({ledger_checkpoint}) predates database backup ({backup_time})"
            )

    if expected_seq is not None:
        if max_seq < expected_seq:
            raise RuntimeError(
                f"Refusing reopen: recovered ledger max_seq ({max_seq}) is behind accepted deletion cutoff ({expected_seq})"
            )
        if expected_digest is not None:
            entry_at_cutoff = next((e for e in entries if e["seq"] == expected_seq), None)
            if not entry_at_cutoff or entry_at_cutoff["entry_digest"] != expected_digest:
                raise RuntimeError(
                    f"Refusing reopen: recovered ledger digest at seq {expected_seq} does not match accepted deletion evidence"
                )

    return max_seq, ledger_digest


def reconcile(
    ledger_path: Path | None = None,
    backup_time: str | None = None,
    ledger_checkpoint: str | None = None,
    expected_seq: int | None = None,
    expected_digest: str | None = None,
    checkpoint_file: Path | None = None,
) -> dict:
    try:
        max_seq, ledger_digest = verify_ledger_recovery(
            ledger_path,
            backup_time,
            ledger_checkpoint,
            expected_seq=expected_seq,
            expected_digest=expected_digest,
            checkpoint_file=checkpoint_file,
        )
    except RuntimeError as exc:
        write_reopen_gate(allowed=False, reason=str(exc))
        raise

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
                    done = record_erasure(org_id, meta["requested_by"], status="completed", ledger_path=ledger_path)
                    max_seq = done["seq"]
                    ledger_digest = done["entry_digest"]
    stream_summary = scrub_erased_streams(queue, erased_orgs, ALL_STREAMS)
    write_reopen_gate(allowed=True, max_seq=max_seq, ledger_digest=ledger_digest)
    return {
        "erased_orgs": sorted(erased_orgs),
        "max_seq": max_seq,
        "ledger_digest": ledger_digest,
        "db": db_summary,
        **stream_summary,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, default=None)
    parser.add_argument("--backup-time", default=None)
    parser.add_argument("--ledger-checkpoint", default=None)
    parser.add_argument("--expected-seq", type=int, default=None)
    parser.add_argument("--expected-digest", default=None)
    parser.add_argument("--checkpoint-file", type=Path, default=None)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                reconcile(
                    args.ledger,
                    args.backup_time,
                    args.ledger_checkpoint,
                    expected_seq=args.expected_seq,
                    expected_digest=args.expected_digest,
                    checkpoint_file=args.checkpoint_file,
                ),
                indent=2,
            )
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
