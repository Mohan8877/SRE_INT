"""Shadow-mode Metric Intelligence scorer using the frozen Phase 4 Compact Isolation Forest."""

from datetime import datetime, timezone
import json
import logging
import pickle
from pathlib import Path
from uuid import UUID

import numpy as np
import torch
import torch.nn as nn

from .incident_intelligence import rank_root_causes, update_shadow_incident
from .shared import database, scope

METRIC_MODEL_VERSION_ID = UUID("20000000-0000-4000-8000-000000000002")
FORECAST_MODEL_VERSION_ID = UUID("20000000-0000-4000-8000-000000000003")
BUNDLE_PATH = Path("/app/.local/metrics_phase4_v2/phase4_bundle.pkl")
CKPT_PATH = Path("/app/.local/metrics_phase4_v2/gru_forecaster.pt")
WINDOW_SIZE = 5
BUCKET_NS = 2_000_000_000
REQUIRED_METRICS = (
    "orders_requests_per_interval",
    "orders_latency_mean_ms",
    "orders_latency_p95_ms",
)

_bundle = None
_forecaster = None
_load_attempted = False


class GRUForecaster(nn.Module):
    def __init__(self, n_features: int = 3, hidden: int = 32):
        super().__init__()
        self.gru = nn.GRU(n_features, hidden, batch_first=True)
        self.head = nn.Linear(hidden, n_features)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        _, h = self.gru(x)
        return self.head(h[-1])


def get_metric_bundle():
    global _bundle, _forecaster, _load_attempted
    if _load_attempted:
        return _bundle
    _load_attempted = True
    try:
        if not BUNDLE_PATH.exists():
            logging.info("Phase 4 metric bundle not mounted; metric shadow scoring disabled")
            return None
        with BUNDLE_PATH.open("rb") as f:
            _bundle = pickle.load(f)
        if CKPT_PATH.exists():
            fc = GRUForecaster()
            fc.load_state_dict(torch.load(CKPT_PATH, map_location="cpu", weights_only=True))
            fc.eval()
            _forecaster = fc
        logging.info("Loaded Phase 4 metric Isolation Forest (threshold=%s)", _bundle["th_iso"])
    except Exception as exc:
        logging.warning("Failed to load Phase 4 metric bundle: %s", exc)
        _bundle = None
        _forecaster = None
    return _bundle


def forecast_from_window(x_seq: np.ndarray, bundle: dict, forecaster: nn.Module) -> dict:
    """Run frozen GRU + empirical 90% PI for latency_mean_ms and persistence for request_count."""
    scaled = bundle["scaler"].transform(x_seq.astype(np.float32)).astype(np.float32)
    with torch.no_grad():
        pred_raw = bundle["scaler"].inverse_transform(
            forecaster(torch.from_numpy(scaled).unsqueeze(0)).numpy()
        )[0]
    fc_lat = float(pred_raw[1])
    return {
        "forecast_latency_mean_ms": fc_lat,
        "pi90_lower_ms": float(fc_lat + bundle["q05"][1]),
        "pi90_upper_ms": float(fc_lat + bundle["q95"][1]),
        "forecast_request_count": float(x_seq[-1][0]),
    }


def _update_live_forecast(db, event: dict, event_ns: int, req_val: float, mean_val: float, src_ids: dict, bundle: dict) -> None:
    """Align pending forecast with newly observed target bucket and emit next-bucket forecast if 5 consecutive 2s buckets exist."""
    db.execute(
        """UPDATE metric_forecasts
        SET status='observed',
            actual_latency_mean_ms=%s,
            actual_request_count=%s,
            observed_at=now()
        WHERE org=%s AND project=%s AND service=%s AND environment=%s
          AND target_bucket_ns=%s AND status='pending'""",
        (
            mean_val,
            req_val,
            event["org"],
            event["project"],
            event["service"],
            event["environment"],
            event_ns,
        ),
    )

    if _forecaster is None:
        return
    f_ver = db.execute(
        "SELECT id, version FROM model_versions WHERE id=%s",
        (FORECAST_MODEL_VERSION_ID,),
    ).fetchone()
    if not f_ver:
        return

    recent = db.execute(
        """SELECT event_ns, request_count, latency_mean_ms, latency_p95_ms
        FROM metric_anomaly_scores
        WHERE org=%s AND project=%s AND service=%s AND environment=%s
          AND model_version_id=%s AND event_ns <= %s
        ORDER BY event_ns DESC LIMIT %s""",
        (
            event["org"],
            event["project"],
            event["service"],
            event["environment"],
            METRIC_MODEL_VERSION_ID,
            event_ns,
            WINDOW_SIZE,
        ),
    ).fetchall()
    if len(recent) < WINDOW_SIZE:
        return

    buckets = list(reversed(recent))
    if any(buckets[i + 1]["event_ns"] - buckets[i]["event_ns"] != BUCKET_NS for i in range(WINDOW_SIZE - 1)):
        return

    x_seq = np.array(
        [[b["request_count"], b["latency_mean_ms"], b["latency_p95_ms"]] for b in buckets],
        dtype=np.float32,
    )
    fc = forecast_from_window(x_seq, bundle, _forecaster)
    target_ns = event_ns + BUCKET_NS

    existing_target = db.execute(
        """SELECT request_count, latency_mean_ms
        FROM metric_anomaly_scores
        WHERE org=%s AND project=%s AND service=%s AND environment=%s
          AND model_version_id=%s AND event_ns=%s""",
        (
            event["org"],
            event["project"],
            event["service"],
            event["environment"],
            METRIC_MODEL_VERSION_ID,
            target_ns,
        ),
    ).fetchone()

    status = "observed" if existing_target else "pending"
    actual_lat = float(existing_target["latency_mean_ms"]) if existing_target else None
    actual_req = float(existing_target["request_count"]) if existing_target else None
    obs_at = datetime.now(timezone.utc) if existing_target else None

    db.execute(
        """INSERT INTO metric_forecasts(
            org,project,service,integration,environment,model_version_id,artifact_version,
            last_input_bucket_ns,target_bucket_ns,status,
            forecast_latency_mean_ms,pi90_lower_ms,pi90_upper_ms,forecast_request_count,
            actual_latency_mean_ms,actual_request_count,observed_at,source_bucket_ns,source_metric_ids
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
        ON CONFLICT (org,project,service,environment,model_version_id,target_bucket_ns) DO NOTHING""",
        (
            event["org"],
            event["project"],
            event["service"],
            event["integration"],
            event["environment"],
            f_ver["id"],
            f_ver["version"],
            event_ns,
            target_ns,
            status,
            fc["forecast_latency_mean_ms"],
            fc["pi90_lower_ms"],
            fc["pi90_upper_ms"],
            fc["forecast_request_count"],
            actual_lat,
            actual_req,
            obs_at,
            json.dumps([int(b["event_ns"]) for b in buckets]),
            json.dumps(src_ids),
        ),
    )


def score_metric_shadow(event: dict) -> None:
    if event.get("metric_name") not in REQUIRED_METRICS:
        return
    bundle = get_metric_bundle()
    if bundle is None:
        return

    event_ns = int(event["event_ns"])
    with database("writer") as db:
        scope(db, event)
        ver = db.execute(
            "SELECT id, threshold FROM model_versions WHERE id=%s",
            (METRIC_MODEL_VERSION_ID,),
        ).fetchone()
        if not ver:
            return

        rows = db.execute(
            """SELECT metric_name, value_double, source_event_id::text AS source_event_id
            FROM metric_samples
            WHERE service=%s AND integration=%s AND event_ns=%s AND metric_name = ANY(%s)""",
            (event["service"], event["integration"], event_ns, list(REQUIRED_METRICS)),
        ).fetchall()
        by_name = {r["metric_name"]: r for r in rows}

        # Handle quiet interval (request_count == 0 with no latency samples)
        if "orders_requests_per_interval" in by_name and float(by_name["orders_requests_per_interval"]["value_double"]) == 0.0:
            req_val = 0.0
            mean_val = 0.0
            p95_val = 0.0
            score = 0.0
            pred = False
            src_ids = {"orders_requests_per_interval": by_name["orders_requests_per_interval"]["source_event_id"]}
        elif all(k in by_name for k in REQUIRED_METRICS):
            req_val = float(by_name["orders_requests_per_interval"]["value_double"])
            mean_val = float(by_name["orders_latency_mean_ms"]["value_double"])
            p95_val = float(by_name["orders_latency_p95_ms"]["value_double"])
            vec = np.array([[req_val, mean_val, p95_val]], dtype=np.float32)
            scaled = bundle["scaler"].transform(vec)
            score = float(-bundle["iso"].score_samples(scaled)[0])
            pred = bool(score >= float(bundle["th_iso"]))
            src_ids = {k: by_name[k]["source_event_id"] for k in REQUIRED_METRICS}
        else:
            # Wait until all 3 metrics for this 2s bucket arrive
            return

        inserted = db.execute(
            """INSERT INTO metric_anomaly_scores(
                org,project,service,integration,environment,model_version_id,event_ns,
                request_count,latency_mean_ms,latency_p95_ms,
                anomaly_score,threshold,predicted_anomaly,shadow_mode,source_metric_ids
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s::jsonb)
            ON CONFLICT (org,project,service,environment,model_version_id,event_ns) DO NOTHING
            RETURNING id""",
            (
                event["org"],
                event["project"],
                event["service"],
                event["integration"],
                event["environment"],
                ver["id"],
                event_ns,
                req_val,
                mean_val,
                p95_val,
                score,
                float(bundle["th_iso"]),
                pred,
                json.dumps(src_ids),
            ),
        ).fetchone()

        if inserted:
            inc_id = update_shadow_incident(
                db,
                event,
                {
                    "request_count": req_val,
                    "latency_mean_ms": mean_val,
                    "latency_p95_ms": p95_val,
                    "anomaly_score": score,
                    "threshold": float(bundle["th_iso"]),
                    "predicted_anomaly": pred,
                    "source_metric_ids": src_ids,
                },
            )
            if inc_id is not None:
                inc = db.execute("SELECT * FROM incidents WHERE id=%s", (inc_id,)).fetchone()
                if inc:
                    rank_root_causes(db, inc)
        _update_live_forecast(db, event, event_ns, req_val, mean_val, src_ids, bundle)
