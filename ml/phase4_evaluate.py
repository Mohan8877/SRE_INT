"""Phase 4 frozen evaluation: fits on train, freezes validation threshold, scores reserved test once."""

import argparse
import json
import math
import pickle
import random
import statistics
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, mean_absolute_error, root_mean_squared_error
from sklearn.preprocessing import StandardScaler
from torch.utils.data import DataLoader, TensorDataset

SEED = 2026
WINDOW_SIZE = 5
FEATURES = ["request_count", "latency_mean_ms", "latency_p95_ms"]


class GRUForecaster(nn.Module):
    def __init__(self, n_features: int = 3, hidden: int = 32):
        super().__init__()
        self.gru = nn.GRU(n_features, hidden, batch_first=True)
        self.head = nn.Linear(hidden, n_features)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        _, h = self.gru(x)
        return self.head(h[-1])


def select_f1_threshold(scores: np.ndarray, y: np.ndarray) -> float:
    order = np.argsort(-scores)
    s_ord, y_ord = scores[order], y[order]
    positives = int(y.sum())
    best_th, best_f1, best_fp = float(s_ord[0]), -1.0, 10**9
    tp = fp = 0
    for i in range(len(s_ord)):
        if y_ord[i] == 1:
            tp += 1
        else:
            fp += 1
        if i + 1 == len(s_ord) or s_ord[i + 1] < s_ord[i]:
            fn = positives - tp
            f1 = (2 * tp) / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
            if (f1 > best_f1) or (np.isclose(f1, best_f1) and fp < best_fp):
                best_th, best_f1, best_fp = float(s_ord[i]), f1, fp
    return best_th


def summary_metrics(y: np.ndarray, score: np.ndarray, pred: np.ndarray) -> dict:
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    tn = int(((pred == 0) & (y == 0)).sum())
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    return {
        "pr_auc": round(float(average_precision_score(y, score)), 4),
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
    }


def build_windows(frame: pd.DataFrame, interval_s: int) -> pd.DataFrame:
    records = []
    for run_id, grp in frame.groupby("run_id", sort=False):
        grp = grp.sort_values("interval_idx").reset_index(drop=True)
        vals = grp[FEATURES].to_numpy(dtype=np.float32)
        for end_pos in range(WINDOW_SIZE - 1, len(grp)):
            start_pos = end_pos - WINDOW_SIZE + 1
            end_row = grp.iloc[end_pos]
            next_vals = vals[end_pos + 1] if end_pos + 1 < len(grp) else None
            records.append(
                {
                    "run_id": run_id,
                    "split": end_row["split"],
                    "condition": end_row["condition"],
                    "end_idx": int(end_row["interval_idx"]),
                    "t_s": int(end_row["interval_idx"]) * interval_s,
                    "label": int(end_row["label"]),
                    "x_seq": vals[start_pos : end_pos + 1],
                    "y_next": next_vals,
                }
            )
    return pd.DataFrame(records)


def run_diagnostics(frame: pd.DataFrame, run_meta: dict, pred_col: str) -> list[dict]:
    out = []
    for run_id, grp in frame.groupby("run_id", sort=False):
        meta = run_meta[run_id]
        cond = meta["condition"]
        first_t = int(grp["t_s"].min())
        if cond in ("normal", "high_traffic"):
            out.append(
                {
                    "run_id": run_id,
                    "condition": cond,
                    "first_eligible_s": first_t,
                    "healthy_false_alarms": int(grp[pred_col].sum()),
                    "pre_onset_alarms": "N/A",
                    "eligible_fault_intervals": 0,
                    "first_alarm_rel_onset_s": "N/A",
                    "recovery_alarms": "N/A",
                }
            )
        else:
            onset_s = int(meta["fault_start_tick"] - meta["start_tick"])
            end_s = int(meta["fault_end_tick"] - meta["start_tick"])
            pre = grp[grp["t_s"] < onset_s]
            fault = grp[(grp["t_s"] >= onset_s) & (grp["t_s"] < end_s)]
            rec = grp[grp["t_s"] >= end_s]
            hit = fault[fault[pred_col] == 1]
            rel = int(hit["t_s"].min() - onset_s) if len(hit) else None
            out.append(
                {
                    "run_id": run_id,
                    "condition": cond,
                    "first_eligible_s": first_t,
                    "healthy_false_alarms": "N/A",
                    "pre_onset_alarms": int(pre[pred_col].sum()),
                    "eligible_fault_intervals": int(len(fault)),
                    "first_alarm_rel_onset_s": rel if rel is not None else "None",
                    "recovery_alarms": int(rec[pred_col].sum()),
                }
            )
    return out


def evaluate_phase4(data_dir: Path) -> dict:
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)

    series = pd.read_csv(data_dir / "metric_series.csv")
    labels = pd.read_csv(data_dir / "run_labels.csv")
    manifest = json.loads((data_dir / "run_manifest.json").read_text())
    interval_s = int(manifest["interval_seconds"])
    run_meta = {r["run_id"]: r for r in manifest["runs"]}

    df = series.merge(labels, on=["run_id", "split", "interval_idx"], how="inner", validate="one_to_one")
    df = df[(df["interval_idx"] > 0) & (df["observed"] == 1)].copy()
    df["t_s"] = df["interval_idx"] * interval_s
    df = df.sort_values(["run_id", "interval_idx"]).reset_index(drop=True)

    win_df = build_windows(df, interval_s)
    train_healthy_rows = df[(df["split"] == "train") & (df["condition"].isin(["normal", "high_traffic"]))].copy()
    train_healthy_win = win_df[(win_df["split"] == "train") & (win_df["condition"].isin(["normal", "high_traffic"]))].copy()
    val_win = win_df[win_df["split"] == "validation"].copy()
    test_win = win_df[win_df["split"] == "test"].copy()
    test_all = df[df["split"] == "test"].copy()

    # 1. Fit & freeze Compact Isolation Forest (3d)
    scaler = StandardScaler().fit(train_healthy_rows[FEATURES].to_numpy(dtype=np.float32))
    iso = IsolationForest(n_estimators=200, contamination="auto", random_state=SEED).fit(
        scaler.transform(train_healthy_rows[FEATURES].to_numpy(dtype=np.float32))
    )
    val_last_scaled = scaler.transform(np.vstack([x[-1] for x in val_win["x_seq"]]))
    val_scores = -iso.score_samples(val_last_scaled)
    th_iso = select_f1_threshold(val_scores, val_win["label"].to_numpy())

    # 2. Fit & freeze GRU Forecaster (for latency_mean_ms) + empirical [q05, q95] intervals
    tr_fc = train_healthy_win[train_healthy_win["y_next"].notna()].copy()
    X_tr_f = np.stack([scaler.transform(x) for x in tr_fc["x_seq"]]).astype(np.float32)
    Y_tr_f = scaler.transform(np.vstack(tr_fc["y_next"].to_numpy())).astype(np.float32)
    fc = GRUForecaster()
    opt_f = torch.optim.Adam(fc.parameters(), lr=3e-3, weight_decay=1e-4)
    dl_f = DataLoader(TensorDataset(torch.from_numpy(X_tr_f), torch.from_numpy(Y_tr_f)), batch_size=16, shuffle=True)
    for _ in range(80):
        fc.train()
        for xb, yb in dl_f:
            opt_f.zero_grad()
            loss = nn.functional.mse_loss(fc(xb), yb)
            loss.backward()
            opt_f.step()
    fc.eval()
    with torch.no_grad():
        tr_pred_raw = scaler.inverse_transform(fc(torch.from_numpy(X_tr_f)).numpy())
    tr_resid = np.vstack(tr_fc["y_next"].to_numpy()) - tr_pred_raw
    q05, q95 = np.quantile(tr_resid, 0.05, axis=0), np.quantile(tr_resid, 0.95, axis=0)

    # Save frozen bundle
    torch.save(fc.state_dict(), data_dir / "gru_forecaster.pt")
    with (data_dir / "phase4_bundle.pkl").open("wb") as f:
        pickle.dump(
            {"scaler": scaler, "iso": iso, "th_iso": th_iso, "q05": q05, "q95": q95, "features": FEATURES},
            f,
        )

    # 3. Single held-out test pass — Anomaly Detection (matched W=5 windows + full-run timing from t=2s)
    test_last_scaled = scaler.transform(np.vstack([x[-1] for x in test_win["x_seq"]]))
    test_win["score_iso"] = -iso.score_samples(test_last_scaled)
    test_win["pred_iso"] = (test_win["score_iso"] >= th_iso).astype(int)
    test_matched_metrics = summary_metrics(
        test_win["label"].to_numpy(), test_win["score_iso"].to_numpy(), test_win["pred_iso"].to_numpy()
    )

    test_all["score_iso"] = -iso.score_samples(scaler.transform(test_all[FEATURES].to_numpy(dtype=np.float32)))
    test_all["pred_iso"] = (test_all["score_iso"] >= th_iso).astype(int)
    test_full_metrics = summary_metrics(
        test_all["label"].to_numpy(), test_all["score_iso"].to_numpy(), test_all["pred_iso"].to_numpy()
    )

    # 4. Single held-out test pass — Forecasting on healthy test runs
    te_fc = test_win[test_win["y_next"].notna() & test_win["condition"].isin(["normal", "high_traffic"])].copy()
    X_te_f = np.stack([scaler.transform(x) for x in te_fc["x_seq"]]).astype(np.float32)
    Y_te_raw = np.vstack(te_fc["y_next"].to_numpy())
    Y_te_persist = np.vstack([x[-1] for x in te_fc["x_seq"]])
    with torch.no_grad():
        te_pred_raw = scaler.inverse_transform(fc(torch.from_numpy(X_te_f)).numpy())

    forecast_results = []
    for idx, name, winner in [(1, "latency_mean_ms", "GRU Forecaster"), (0, "request_count", "Persistence")]:
        y_true = Y_te_raw[:, idx]
        y_pers = Y_te_persist[:, idx]
        y_gru = te_pred_raw[:, idx]
        lo, hi = y_gru + q05[idx], y_gru + q95[idx]
        cov = float(((y_true >= lo) & (y_true <= hi)).mean())
        forecast_results.append({
            "metric": name, "model": "Persistence", "selected": winner == "Persistence",
            "mae": round(float(mean_absolute_error(y_true, y_pers)), 3),
            "rmse": round(float(root_mean_squared_error(y_true, y_pers)), 3),
            "pi90_coverage": "N/A",
        })
        forecast_results.append({
            "metric": name, "model": "GRU Forecaster", "selected": winner == "GRU Forecaster",
            "mae": round(float(mean_absolute_error(y_true, y_gru)), 3),
            "rmse": round(float(root_mean_squared_error(y_true, y_gru)), 3),
            "pi90_coverage": round(cov, 4),
        })

    # 5. CPU inference latency benchmark (batch_size=1)
    sample_x = test_all[FEATURES].to_numpy(dtype=np.float32)
    iso_ms = []
    for row in sample_x:
        t0 = time.perf_counter_ns()
        _ = -iso.score_samples(scaler.transform(row.reshape(1, -1)))[0]
        iso_ms.append((time.perf_counter_ns() - t0) / 1e6)
    iso_ms.sort()

    gru_ms = []
    with torch.no_grad():
        for seq in X_te_f:
            t0 = time.perf_counter_ns()
            _ = fc(torch.from_numpy(seq).unsqueeze(0))
            gru_ms.append((time.perf_counter_ns() - t0) / 1e6)
    gru_ms.sort()

    report = {
        "frozen_threshold_exact": th_iso,
        "frozen_threshold_display": round(th_iso, 4),
        "test_matched_windows": len(test_win),
        "test_matched_metrics": test_matched_metrics,
        "test_matched_by_run": run_diagnostics(test_win, run_meta, "pred_iso"),
        "test_full_intervals": len(test_all),
        "test_full_metrics": test_full_metrics,
        "test_full_by_run": run_diagnostics(test_all, run_meta, "pred_iso"),
        "test_forecasting": forecast_results,
        "cpu_latency_ms": {
            "isolation_forest_p50": round(statistics.median(iso_ms), 4),
            "isolation_forest_p95": round(iso_ms[math.ceil(0.95 * len(iso_ms)) - 1], 4),
            "gru_forecaster_p50": round(statistics.median(gru_ms), 4),
            "gru_forecaster_p95": round(gru_ms[math.ceil(0.95 * len(gru_ms)) - 1], 4),
        },
    }
    (data_dir / "phase4_test_report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, default=Path(".local/metrics_phase4_v2"))
    args = parser.parse_args()
    print(json.dumps(evaluate_phase4(args.dir), indent=2))


if __name__ == "__main__":
    main()
