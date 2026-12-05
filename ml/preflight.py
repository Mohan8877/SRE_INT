"""Data-preparation preflight report for LogHub HDFS_v1. Inspects prepared blocks without training."""

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
from pathlib import Path

from ml.prepare import ROOT

EXCLUDED_KEYS = (
    "no_block",
    "multiple_blocks",
    "invalid_header",
    "invalid_time",
    "unlabeled_lines",
)


def _length_stats(lengths: list[int]) -> dict:
    if not lengths:
        return {"min": 0, "median": 0, "p95": 0, "max": 0}
    ordered = sorted(lengths)
    p95_idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "min": ordered[0],
        "median": statistics.median(ordered),
        "p95": ordered[p95_idx],
        "max": ordered[-1],
    }


def preflight_report(db: sqlite3.Connection, manifest: dict) -> dict:
    counts = manifest.get("counts", {})
    raw_lines = int(counts.get("raw_lines", 0))
    accepted_lines = int(counts.get("accepted_lines", 0))
    excluded_breakdown = {k: int(counts.get(k, 0)) for k in EXCLUDED_KEYS}
    excluded_total = sum(excluded_breakdown.values())

    splits = {}
    total_blocks = 0
    for part in ("train", "validation", "test", "purged"):
        rows = db.execute(
            "SELECT id, label, start, end, symbols FROM block WHERE part=? ORDER BY id",
            (part,),
        ).fetchall()
        count = len(rows)
        total_blocks += count
        anomalies = sum(int(r[1]) for r in rows)
        normal = count - anomalies
        first = min((r[2] for r in rows), default=None)
        last = max((r[3] for r in rows), default=None)
        elapsed_hours = (last - first) / 3600.0 if (first is not None and last is not None) else 0.0
        lengths = [len(r[4].split(",")) if r[4] else 0 for r in rows]

        digest = hashlib.sha256()
        for r in rows:
            digest.update(f"{r[0]}\n".encode())

        splits[part] = {
            "blocks": count,
            "normal": normal,
            "anomalies": anomalies,
            "prevalence_pct": round(100.0 * anomalies / count, 4) if count else 0.0,
            "first": first,
            "last": last,
            "elapsed_hours": round(elapsed_hours, 4),
            "block_ids_sha256": digest.hexdigest(),
            "length_stats": _length_stats(lengths),
        }

    purged_blocks = splits["purged"]["blocks"]
    purged_pct = round(100.0 * purged_blocks / total_blocks, 4) if total_blocks else 0.0
    feasible = all(
        splits[p]["normal"] > 0 and splits[p]["anomalies"] > 0
        for p in ("validation", "test")
    )

    return {
        "dataset": manifest.get("dataset", ""),
        "archive_sha256": manifest.get("archive_sha256", ""),
        "label_sha256": manifest.get("label_sha256", ""),
        "preparation_sha256": manifest.get("preparation_sha256", ""),
        "validation_start": manifest.get("validation_start"),
        "test_start": manifest.get("test_start"),
        "lines": {
            "raw_lines": raw_lines,
            "accepted_lines": accepted_lines,
            "excluded_total": excluded_total,
            "excluded_pct": round(100.0 * excluded_total / raw_lines, 4) if raw_lines else 0.0,
            "excluded_breakdown": excluded_breakdown,
            "labels_without_events": int(counts.get("labels_without_events", 0)),
        },
        "total_blocks": total_blocks,
        "purged_blocks": purged_blocks,
        "purged_pct": purged_pct,
        "feasible": feasible,
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description="Run HDFS_v1 data-preparation preflight.")
    parser.add_argument("--db", type=Path, default=ROOT / "blocks.sqlite")
    parser.add_argument("--out", type=Path, default=ROOT / "preflight.json")
    args = parser.parse_args()

    with sqlite3.connect(args.db.as_uri() + "?mode=ro", uri=True) as db:
        manifest = json.loads(db.execute("SELECT json FROM manifest").fetchone()[0])
    # Re-open cleanly for preflight_report
    with sqlite3.connect(args.db.as_uri() + "?mode=ro", uri=True) as db:
        report = preflight_report(db, manifest)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
