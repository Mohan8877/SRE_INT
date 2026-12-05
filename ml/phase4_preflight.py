"""Phase 4 metric dataset preflight report and plots."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

DEFAULT_DIR = Path(".local/metrics_phase4")
WINDOW_SIZE = 10


def load_data(data_dir: Path):
    manifest = json.loads((data_dir / "run_manifest.json").read_text())
    series_by_run = defaultdict(list)
    with (data_dir / "metric_series.csv").open() as f:
        for row in csv.DictReader(f):
            series_by_run[row["run_id"]].append(row)
    labels_by_run = defaultdict(list)
    with (data_dir / "run_labels.csv").open() as f:
        for row in csv.DictReader(f):
            labels_by_run[row["run_id"]].append(row)
    return manifest, series_by_run, labels_by_run


def usable_windows(observed_flags: list[int], window_size: int = WINDOW_SIZE) -> int:
    if len(observed_flags) < window_size:
        return 0
    return sum(
        1
        for i in range(len(observed_flags) - window_size + 1)
        if all(observed_flags[i : i + window_size])
    )


def build_preflight(data_dir: Path) -> dict:
    manifest, series_by_run, labels_by_run = load_data(data_dir)
    by_split_cond = defaultdict(lambda: {"runs": 0, "duration_s": 0, "intervals": 0, "missing": 0, "zero_traffic": 0, "usable_windows": 0})

    total_errors = 0
    total_requests = 0
    total_intervals = 0
    total_missing = 0

    for run in manifest["runs"]:
        rid = run["run_id"]
        rows = series_by_run[rid]
        obs = [int(r["observed"]) for r in rows]
        missing = sum(1 for o in obs if o == 0)
        zero_traffic = sum(1 for r in rows if int(r["observed"]) == 1 and int(r["request_count"] or 0) == 0)
        reqs = sum(int(r["request_count"]) for r in rows if r["request_count"] != "")
        errs = sum(int(r["error_count"]) for r in rows if r["error_count"] != "")

        total_requests += reqs
        total_errors += errs
        total_intervals += len(rows)
        total_missing += missing

        key = f"{run['split']}:{run['condition']}"
        entry = by_split_cond[key]
        entry["runs"] += 1
        entry["duration_s"] += run["duration_s"]
        entry["intervals"] += len(rows)
        entry["missing"] += missing
        entry["zero_traffic"] += zero_traffic
        entry["usable_windows"] += usable_windows(obs, WINDOW_SIZE)

    summary = {}
    for key, v in sorted(by_split_cond.items()):
        summary[key] = {
            **v,
            "missing_rate_pct": round(100.0 * v["missing"] / v["intervals"], 2) if v["intervals"] else 0.0,
        }

    sparse_flags = []
    if total_errors == 0:
        sparse_flags.append({
            "metric": "error_count",
            "reason": "Zero non-zero observations across all runs (constant 0); exclude or treat as constant in unsupervised scaling.",
        })

    report = {
        "service": manifest["service"],
        "interval_seconds": manifest["interval_seconds"],
        "window_size": WINDOW_SIZE,
        "total_runs": len(manifest["runs"]),
        "total_intervals": total_intervals,
        "total_missing_intervals": total_missing,
        "overall_missing_rate_pct": round(100.0 * total_missing / total_intervals, 2) if total_intervals else 0.0,
        "total_requests": total_requests,
        "total_errors": total_errors,
        "by_split_and_condition": summary,
        "sparse_metrics_flagged": sparse_flags,
    }
    (data_dir / "preflight_report.json").write_text(json.dumps(report, indent=2) + "\n")

    # Plot one healthy high_traffic run and one delay_fault run (validation split preferred)
    hi_run = next(r for r in manifest["runs"] if r["split"] == "validation" and r["condition"] == "high_traffic")
    dl_run = next(r for r in manifest["runs"] if r["split"] == "validation" and r["condition"] == "delay_fault")

    fig, axes = plt.subplots(2, 2, figsize=(12, 7), sharex="col")
    for col_idx, (title, run) in enumerate([("Healthy High Traffic (validation)", hi_run), ("Controlled Delay Fault (validation)", dl_run)]):
        rows = series_by_run[run["run_id"]]
        xs = [int(r["interval_idx"]) * manifest["interval_seconds"] for r in rows]
        reqs = [int(r["request_count"]) if r["request_count"] != "" else float("nan") for r in rows]
        p95s = [float(r["latency_p95_ms"]) if r["latency_p95_ms"] != "" else float("nan") for r in rows]
        mean_s = [float(r["latency_mean_ms"]) if r["latency_mean_ms"] != "" else float("nan") for r in rows]

        ax_lat = axes[0, col_idx]
        ax_req = axes[1, col_idx]
        ax_lat.plot(xs, p95s, marker="o", markersize=3, label="p95 latency (ms)")
        ax_lat.plot(xs, mean_s, marker=".", markersize=3, label="mean latency (ms)")
        ax_req.plot(xs, reqs, color="tab:green", marker="o", markersize=3, label="requests / 2s")

        if run["fault_start_tick"] is not None:
            f0 = run["fault_start_tick"] - run["start_tick"]
            f1 = run["fault_end_tick"] - run["start_tick"]
            ax_lat.axvspan(f0, f1, color="red", alpha=0.18, label="fault window")
            ax_req.axvspan(f0, f1, color="red", alpha=0.18, label="fault window")

        ax_lat.set_title(title)
        ax_lat.set_ylabel("Latency (ms)")
        ax_lat.legend(loc="upper right", fontsize=8)
        ax_lat.grid(alpha=0.3)

        ax_req.set_xlabel("Elapsed time (s)")
        ax_req.set_ylabel("Requests / 2s")
        ax_req.legend(loc="upper right", fontsize=8)
        ax_req.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(data_dir / "preflight_plots.png", dpi=150)
    plt.close(fig)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    report = build_preflight(args.dir)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
