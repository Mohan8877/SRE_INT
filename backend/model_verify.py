"""Frozen ML artifact hash verification and CPU inference parity check."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import pickle
import sys

import numpy as np
import torch

EXPECTED_HASHES = {
    "hdfs_ckpt": ("transformer_val.pt", "481034aca47e81b3c73bdfb40e1e411f63d880c99df92274debbff1d310f2c74"),
    "hdfs_bundle": ("frozen_bundle.json", "7f4fbca50fa0d0fae5f2d9d440d50224678e3f7463a476a1faab31cb62786e6e"),
    "gru_ckpt": ("gru_forecaster.pt", "ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad"),
    "phase4_bundle": ("phase4_bundle.pkl", "b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733"),
}

HDFS_REF_LINES = [
    "INFO dfs.DataNode$DataXceiver: Receiving block blk_-3102267849859399193 src: /10.251.43.11:50010 dest: /10.251.43.11:50010",
    "INFO dfs.DataNode$DataXceiver: Receiving block blk_-3102267849859399193 src: /10.251.43.11:50010 dest: /10.251.43.11:50010",
    "INFO dfs.FSNamesystem: BLOCK* NameSystem.allocateBlock: /user/root/rand/_temporary/_task_200811092030_0001_m_000000_0/part-00000 blk_-3102267849859399193",
    "INFO dfs.DataNode$DataXceiver: writeBlock blk_-3102267849859399193 received exception java.net.SocketTimeoutException",
    "INFO dfs.DataNode$PacketResponder: PacketResponder blk_-3102267849859399193 2 Exception java.io.EOFException",
    "INFO dfs.DataNode$PacketResponder: PacketResponder blk_-3102267849859399193 for block blk_-3102267849859399193 terminating",
    "INFO dfs.DataNode$BlockReceiver: Exception in receiveBlock for block blk_-3102267849859399193 java.io.IOException: Connection reset by peer",
    "INFO dfs.DataNode$DataXceiver: writeBlock blk_-3102267849859399193 received exception java.io.IOException: Connection reset by peer",
]

METRICS_REF_WINDOW = np.array(
    [
        [6.0, 7.2312, 37.3098],
        [6.0, 89.1441, 412.0282],
        [6.0, 54.2954, 193.0344],
        [6.0, 32.1405, 68.3905],
        [6.0, 36.7391, 91.6607],
    ],
    dtype=np.float32,
)

EXPECTED_HDFS_SCORE = 10.960874
EXPECTED_GRU_LATENCY = 38.93029022216797
EXPECTED_PI90_LOWER = 9.840621948242188
EXPECTED_PI90_UPPER = 96.68388366699219
EXPECTED_REQ_FORECAST = 6.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_artifact(path: Path, expected_sha: str, label: str) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Missing required artifact ({label}): {path}")
    actual = sha256_file(path)
    if actual != expected_sha:
        raise ValueError(
            f"SHA-256 mismatch for {label} ({path}): expected {expected_sha}, got {actual}"
        )
    return actual


def verify_models(base_dir: Path, mode: str) -> dict:
    if mode not in ("all", "metrics"):
        raise ValueError(f"Unsupported MODEL_MODE={mode!r}; expected 'all' or 'metrics'.")
    # Allow standalone offline verification without a live Redis password in env
    os.environ.setdefault("REDIS_PASS", "verify-only")

    metrics_dir = base_dir / "metrics_phase4_v2"
    gru_path = metrics_dir / EXPECTED_HASHES["gru_ckpt"][0]
    pkl_path = metrics_dir / EXPECTED_HASHES["phase4_bundle"][0]

    report: dict = {"mode": mode, "artifacts": {}, "parity": {}}

    # 1. Verify hashes before deserializing anything
    report["artifacts"]["gru_forecaster.pt"] = verify_artifact(
        gru_path, EXPECTED_HASHES["gru_ckpt"][1], "gru_forecaster.pt"
    )
    report["artifacts"]["phase4_bundle.pkl"] = verify_artifact(
        pkl_path, EXPECTED_HASHES["phase4_bundle"][1], "phase4_bundle.pkl"
    )

    if mode == "all":
        hdfs_dir = base_dir / "hdfs"
        hdfs_ckpt = hdfs_dir / EXPECTED_HASHES["hdfs_ckpt"][0]
        hdfs_bundle = hdfs_dir / EXPECTED_HASHES["hdfs_bundle"][0]
        report["artifacts"]["transformer_val.pt"] = verify_artifact(
            hdfs_ckpt, EXPECTED_HASHES["hdfs_ckpt"][1], "transformer_val.pt"
        )
        report["artifacts"]["frozen_bundle.json"] = verify_artifact(
            hdfs_bundle, EXPECTED_HASHES["hdfs_bundle"][1], "frozen_bundle.json"
        )

        from backend.log_intelligence import PARAM_RE
        from ml.transformer import FrozenHDFSDetector, verify_parity

        verify_parity(hdfs_bundle, hdfs_ckpt)
        detector = FrozenHDFSDetector(hdfs_bundle, hdfs_ckpt)
        masked = [PARAM_RE.sub("<*>", line) for line in HDFS_REF_LINES]
        hdfs_res = detector.score_masked_messages(masked)
        score = float(hdfs_res["score"])
        if not hdfs_res["prediction"] or score < float(detector.threshold):
            raise AssertionError(
                f"HDFS inference mismatch: got score={score} pred={hdfs_res['prediction']}, threshold={detector.threshold}"
            )
        report["parity"]["hdfs_causal_transformer"] = {
            "score": score,
            "threshold": float(detector.threshold),
            "predicted_anomaly": bool(hdfs_res["prediction"]),
            "sample_parity_blocks": len(detector.bundle.get("sample_parity", [])),
        }

    # 2. Load Phase 4 bundle + GRU forecaster and verify CPU inference
    from backend.metric_intelligence import GRUForecaster, forecast_from_window

    with pkl_path.open("rb") as f:
        bundle = pickle.load(f)

    forecaster = GRUForecaster()
    forecaster.load_state_dict(torch.load(gru_path, map_location="cpu", weights_only=True))
    forecaster.eval()

    # Verify Isolation Forest CPU inference on latest bucket
    scaled_latest = bundle["scaler"].transform(METRICS_REF_WINDOW[-1:].astype(np.float32))
    iso_score = float(-bundle["iso"].score_samples(scaled_latest)[0])
    if not np.isfinite(iso_score):
        raise AssertionError(f"Isolation Forest returned non-finite score: {iso_score}")
    report["parity"]["compact_isolation_forest"] = {
        "score": iso_score,
        "threshold": float(bundle["th_iso"]),
        "predicted_anomaly": bool(iso_score >= float(bundle["th_iso"])),
    }

    # Verify GRU + Persistence parity
    fc = forecast_from_window(METRICS_REF_WINDOW, bundle, forecaster)
    if (
        abs(fc["forecast_latency_mean_ms"] - EXPECTED_GRU_LATENCY) >= 1e-5
        or abs(fc["pi90_lower_ms"] - EXPECTED_PI90_LOWER) >= 1e-5
        or abs(fc["pi90_upper_ms"] - EXPECTED_PI90_UPPER) >= 1e-5
        or fc["forecast_request_count"] != EXPECTED_REQ_FORECAST
    ):
        raise AssertionError(f"GRU/Persistence parity mismatch: {fc}")

    report["parity"]["gru_forecaster"] = {
        "horizon_seconds": 2,
        **fc,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify frozen SRE Intelligence ML artifacts and CPU parity")
    parser.add_argument("--base-dir", default=os.getenv("MODEL_BASE_DIR", "/app/.local"))
    parser.add_argument("--mode", default=os.getenv("MODEL_MODE", "all"), choices=["all", "metrics"])
    args = parser.parse_args()

    try:
        res = verify_models(Path(args.base_dir), args.mode)
    except Exception as exc:
        print(f"MODEL_VERIFY_FAILED: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
