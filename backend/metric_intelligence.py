"""Shadow-mode Metric Intelligence scorer using the frozen Phase 4 Compact Isolation Forest."""

import json
import logging
import pickle
from pathlib import Path
from uuid import UUID

import numpy as np

from .incident_intelligence import rank_root_causes, update_shadow_incident
from .shared import database, scope

METRIC_MODEL_VERSION_ID = UUID("20000000-0000-4000-8000-000000000002")
BUNDLE_PATH = Path("/app/.local/metrics_phase4_v2/phase4_bundle.pkl")
REQUIRED_METRICS = (
    "orders_requests_per_interval",
    "orders_latency_mean_ms",
    "orders_latency_p95_ms",
)

_bundle = None
_load_attempted = False


def get_metric_bundle():
    global _bundle, _load_attempted
    if _load_attempted:
        return _bundle
    _load_attempted = True
    try:
        if not BUNDLE_PATH.exists():
            logging.info("Phase 4 metric bundle not mounted; metric shadow scoring disabled")
            return None
        with BUNDLE_PATH.open("rb") as f:
            _bundle = pickle.load(f)
        logging.info("Loaded Phase 4 metric Isolation Forest (threshold=%s)", _bundle["th_iso"])
    except Exception as exc:
        logging.warning("Failed to load Phase 4 metric bundle: %s", exc)
        _bundle = None
    return _bundle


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
