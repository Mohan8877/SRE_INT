"""Shadow-mode Log Intelligence scorer using the frozen HDFS_v1 Causal Transformer."""

import json
import logging
import re
from pathlib import Path
from uuid import UUID

from .shared import database, scope

HDFS_MODEL_VERSION_ID = UUID("20000000-0000-4000-8000-000000000001")
BUNDLE_PATH = Path("/app/.local/hdfs/frozen_bundle.json")
CHECKPOINT_PATH = Path("/app/.local/hdfs/transformer_val.pt")
PARAM_RE = re.compile(r"blk_-?\d+|(?:\d+\.){3}\d+(?::\d+)?|/[\w./:-]+|-?\d+")

_detector = None
_load_attempted = False


def get_detector():
    global _detector, _load_attempted
    if _load_attempted:
        return _detector
    _load_attempted = True
    try:
        if not BUNDLE_PATH.exists() or not CHECKPOINT_PATH.exists():
            logging.info("HDFS frozen bundle not mounted; shadow scoring will record unscored_no_model")
            return None
        from ml.transformer import FrozenHDFSDetector

        _detector = FrozenHDFSDetector(BUNDLE_PATH, CHECKPOINT_PATH)
        logging.info("Loaded FrozenHDFSDetector (threshold=%s)", _detector.threshold)
    except Exception as exc:
        logging.warning("Failed to load FrozenHDFSDetector: %s", exc)
        _detector = None
    return _detector


def mask_message(text: str) -> str:
    return PARAM_RE.sub("<v>", text)


def score_log_shadow(event: dict) -> None:
    detector = get_detector()
    trace_id = (event.get("trace_id") or "").strip()
    sequence_key = trace_id if trace_id else event["source_event_id"]

    with database("writer") as db:
        scope(db, event)
        ver = db.execute(
            "SELECT id, threshold FROM model_versions WHERE id=%s",
            (HDFS_MODEL_VERSION_ID,),
        ).fetchone()
        if not ver:
            return

        if trace_id:
            rows = db.execute(
                """SELECT body FROM log_events
                WHERE service=%s AND trace_id=%s
                ORDER BY event_ns ASC, id ASC LIMIT 64""",
                (event["service"], trace_id),
            ).fetchall()
            raw_msgs = [r["body"] for r in rows] or [event["body"]]
        else:
            raw_msgs = [event["body"]]

        masked = [mask_message(m) for m in raw_msgs]
        event_count = len(masked)

        raw_body = str(event.get("body") or "")
        is_external = raw_body.startswith('{"source":"github_status')

        if is_external:
            status = "unscored_unsupported"
            unknown_count = event_count
            coverage = 0.0
            score = None
            pred = False
            reason = "unsupported_external_telemetry"
        elif detector is None:
            status = "unscored_no_model"
            unknown_count = event_count
            coverage = 0.0
            score = None
            pred = False
            reason = "frozen_bundle_not_mounted"
        else:
            unknown_count = 0
            for m in masked:
                c = detector.parser.match(m, full_search_strategy="fallback")
                if c is None:
                    unknown_count += 1
            coverage = (event_count - unknown_count) / event_count if event_count else 0.0

            if event_count < 2 or coverage < 0.5:
                status = "unscored_unsupported"
                score = None
                pred = False
                reason = (
                    "single_event_no_sequence"
                    if event_count < 2
                    else "low_hdfs_template_coverage"
                )
            else:
                res = detector.score_masked_messages(masked)
                status = "scored"
                score = float(res["score"])
                pred = bool(res["prediction"])
                reason = "hdfs_len_norm_shadow"

        evidence = {
            "reason": reason,
            "has_trace_id": bool(trace_id),
            "sample_masked": masked[:5],
        }
        db.execute(
            """INSERT INTO log_anomaly_scores(
                org,project,service,integration,model_version_id,
                sequence_key,source_event_id,event_ns,
                event_count,unknown_count,template_coverage,
                anomaly_score,threshold,predicted_anomaly,
                scoring_status,shadow_mode,evidence
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s::jsonb)
            ON CONFLICT (org,project,service,model_version_id,sequence_key,source_event_id)
            DO NOTHING""",
            (
                event["org"],
                event["project"],
                event["service"],
                event["integration"],
                ver["id"],
                sequence_key,
                event["source_event_id"],
                event["event_ns"],
                event_count,
                unknown_count,
                coverage,
                score,
                float(ver["threshold"]),
                pred,
                status,
                json.dumps(evidence),
            ),
        )
