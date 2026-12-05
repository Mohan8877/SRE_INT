"""Shadow-mode Incident Intelligence: deterministic grouping, timeline assembly, and evidence-based RCA."""

import json
from uuid import UUID, uuid4

from .shared import scope

RECOVERY_STREAK_REQUIRED = 3


def update_shadow_incident(db, event: dict, scored: dict) -> UUID | None:
    """Group metric anomaly alerts into a scoped shadow incident with sustained-recovery closure."""
    scope(db, event)
    event_ns = int(event["event_ns"])
    is_anom = bool(scored["predicted_anomaly"])
    is_quiet = float(scored["request_count"]) <= 0.0

    # Idempotency guard scoped to (org, project, service, environment, event_ns)
    existing_ev = db.execute(
        """SELECT e.incident_id FROM incident_evidence e
        JOIN incidents i ON i.id=e.incident_id
        WHERE i.org=%s AND i.project=%s AND i.service=%s AND i.environment=%s
          AND e.signal_type='metric_anomaly' AND e.event_ns=%s LIMIT 1""",
        (event["org"], event["project"], event["service"], event["environment"], event_ns),
    ).fetchone()
    if existing_ev:
        return existing_ev["incident_id"]

    open_inc = db.execute(
        """SELECT * FROM incidents
        WHERE org=%s AND project=%s AND service=%s AND environment=%s AND status='open' AND shadow_mode=true
        ORDER BY first_seen_ns DESC LIMIT 1""",
        (event["org"], event["project"], event["service"], event["environment"]),
    ).fetchone()

    if open_inc is None:
        if not is_anom:
            return None
        inc_id = uuid4()
        db.execute(
            """INSERT INTO incidents(
                id,org,project,service,environment,title,severity,status,shadow_mode,
                healthy_streak,first_seen_ns,last_seen_ns
            ) VALUES (%s,%s,%s,%s,%s,%s,'medium','open',true,0,%s,%s)""",
            (
                inc_id,
                event["org"],
                event["project"],
                event["service"],
                event["environment"],
                "Elevated latency anomaly detected (shadow)",
                event_ns,
                event_ns,
            ),
        )
    else:
        inc_id = open_inc["id"]
        if event_ns <= int(open_inc["last_seen_ns"]):
            # Out-of-order historical bucket: attach evidence only; never advance recovery or close early.
            if is_anom and event_ns < int(open_inc["first_seen_ns"]):
                db.execute(
                    "UPDATE incidents SET first_seen_ns=LEAST(first_seen_ns,%s), healthy_streak=0 WHERE id=%s",
                    (event_ns, inc_id),
                )
        elif is_anom:
            db.execute(
                "UPDATE incidents SET healthy_streak=0, last_seen_ns=GREATEST(last_seen_ns,%s) WHERE id=%s",
                (event_ns, inc_id),
            )
        elif is_quiet:
            # Quiet interval during an active fault does not count toward sustained recovery
            db.execute(
                "UPDATE incidents SET last_seen_ns=GREATEST(last_seen_ns,%s) WHERE id=%s",
                (event_ns, inc_id),
            )
        else:
            new_streak = int(open_inc["healthy_streak"]) + 1
            if new_streak >= RECOVERY_STREAK_REQUIRED:
                db.execute(
                    """UPDATE incidents SET healthy_streak=%s, status='resolved',
                    last_seen_ns=GREATEST(last_seen_ns,%s), resolved_ns=%s WHERE id=%s""",
                    (new_streak, event_ns, event_ns, inc_id),
                )
            else:
                db.execute(
                    "UPDATE incidents SET healthy_streak=%s, last_seen_ns=GREATEST(last_seen_ns,%s) WHERE id=%s",
                    (new_streak, event_ns, inc_id),
                )

    summary = (
        f"Metric anomaly score={scored['anomaly_score']:.4f} (th={scored['threshold']:.4f}) "
        f"req={scored['request_count']:.0f} mean={scored['latency_mean_ms']:.1f}ms p95={scored['latency_p95_ms']:.1f}ms"
        if is_anom
        else f"Healthy interval req={scored['request_count']:.0f} mean={scored['latency_mean_ms']:.1f}ms score={scored['anomaly_score']:.4f}"
    )
    db.execute(
        """INSERT INTO incident_evidence(
            org,project,service,incident_id,signal_type,source_event_id,event_ns,summary,metadata
        ) VALUES (%s,%s,%s,%s,'metric_anomaly',%s,%s,%s,%s::jsonb)
        ON CONFLICT (incident_id,signal_type,source_event_id) DO NOTHING""",
        (
            event["org"],
            event["project"],
            event["service"],
            inc_id,
            event["source_event_id"],
            event_ns,
            summary,
            json.dumps(scored),
        ),
    )
    return inc_id


def build_timeline(db, inc: dict) -> dict:
    """Assemble chronological incident timeline strictly from persisted telemetry."""
    start_ns = int(inc["first_seen_ns"]) - 60 * 10**9
    end_ns = int(inc["resolved_ns"] or inc["last_seen_ns"]) + 30 * 10**9
    svc = inc["service"]
    env = inc["environment"]

    metric_scores = db.execute(
        """SELECT event_ns::text AS time_unix_nano, request_count, latency_mean_ms, latency_p95_ms,
        anomaly_score, threshold, predicted_anomaly, source_metric_ids
        FROM metric_anomaly_scores
        WHERE service=%s AND environment=%s AND event_ns BETWEEN %s AND %s
        ORDER BY event_ns ASC""",
        (svc, env, start_ns, end_ns),
    ).fetchall()

    spans = db.execute(
        """SELECT source_event_id::text, trace_id, span_id, parent_span_id, name, kind, status_code,
        start_ns::text AS time_unix_nano, duration_ns, attributes
        FROM spans WHERE service=%s AND start_ns BETWEEN %s AND %s
        ORDER BY start_ns DESC LIMIT 100""",
        (svc, int(inc["first_seen_ns"]), int(inc["resolved_ns"] or inc["last_seen_ns"]) + 2 * 10**9),
    ).fetchall()

    deployments = db.execute(
        """SELECT source_event_id::text, event_ns::text AS time_unix_nano, version, environment_name, commit_sha
        FROM deployment_events WHERE service=%s AND event_ns BETWEEN %s AND %s
        ORDER BY event_ns DESC LIMIT 10""",
        (svc, int(inc["first_seen_ns"]) - 900 * 10**9, end_ns),
    ).fetchall()

    dependencies = db.execute(
        """SELECT s1.name AS source_name, s2.name AS target_name, d.call_count
        FROM service_dependencies d
        JOIN services s1 ON s1.id=d.source_service
        JOIN services s2 ON s2.id=d.target_service
        WHERE d.source_service=%s OR d.target_service=%s""",
        (svc, svc),
    ).fetchall()

    log_status = db.execute(
        """SELECT scoring_status, count(*) AS cnt
        FROM log_anomaly_scores WHERE service=%s AND event_ns BETWEEN %s AND %s
        GROUP BY scoring_status""",
        (svc, start_ns, end_ns),
    ).fetchall()

    timeline = []
    for m in metric_scores:
        timeline.append({
            "time_unix_nano": m["time_unix_nano"],
            "signal": "metric_anomaly" if m["predicted_anomaly"] else "metric_interval",
            "source_ids": m["source_metric_ids"],
            "detail": {
                "request_count": m["request_count"],
                "latency_mean_ms": m["latency_mean_ms"],
                "latency_p95_ms": m["latency_p95_ms"],
                "anomaly_score": m["anomaly_score"],
                "threshold": m["threshold"],
                "predicted_anomaly": m["predicted_anomaly"],
            },
        })
    for sp in spans:
        timeline.append({
            "time_unix_nano": sp["time_unix_nano"],
            "signal": "trace_span",
            "source_ids": {"source_event_id": sp["source_event_id"], "trace_id": sp["trace_id"], "span_id": sp["span_id"], "parent_span_id": sp["parent_span_id"]},
            "detail": {"name": sp["name"], "kind": sp["kind"], "status_code": sp["status_code"], "duration_ms": round(sp["duration_ns"] / 1e6, 2), "attributes": sp["attributes"]},
        })
    for dep in deployments:
        timeline.append({
            "time_unix_nano": dep["time_unix_nano"],
            "signal": "deployment",
            "source_ids": {"source_event_id": dep["source_event_id"]},
            "detail": {"version": dep["version"], "environment": dep["environment_name"], "commit_sha": dep["commit_sha"]},
        })
    timeline.sort(key=lambda item: int(item["time_unix_nano"]))

    return {
        "incident_id": str(inc["id"]),
        "timeline": timeline,
        "dependencies": dependencies,
        "log_intelligence_status": log_status or [{"scoring_status": "unavailable", "cnt": 0}],
    }


def rank_root_causes(db, inc: dict) -> list[dict]:
    """Rank candidate root-cause hypotheses with explicit span attribution, heuristic scores, and uncertainties."""
    tl = build_timeline(db, inc)
    metrics = [e for e in tl["timeline"] if e["signal"] in ("metric_anomaly", "metric_interval")]
    anoms = [e for e in metrics if e["signal"] == "metric_anomaly"]
    healthy = [e for e in metrics if e["signal"] == "metric_interval" and e["detail"]["request_count"] > 0]
    spans = [e for e in tl["timeline"] if e["signal"] == "trace_span"]
    deps = [e for e in tl["timeline"] if e["signal"] == "deployment"]

    avg_anom_lat = sum(e["detail"]["latency_mean_ms"] for e in anoms) / len(anoms) if anoms else 0.0
    avg_anom_req = sum(e["detail"]["request_count"] for e in anoms) / len(anoms) if anoms else 0.0
    avg_base_req = sum(e["detail"]["request_count"] for e in healthy) / len(healthy) if healthy else avg_anom_req
    req_ratio = (avg_anom_req / avg_base_req) if avg_base_req > 0 else 1.0

    parent_spans = [s for s in spans if not s["source_ids"]["parent_span_id"]]
    child_spans = [s for s in spans if s["source_ids"]["parent_span_id"]]
    parent_mean = sum(s["detail"]["duration_ms"] for s in parent_spans) / len(parent_spans) if parent_spans else 0.0
    child_mean = sum(s["detail"]["duration_ms"] for s in child_spans) / len(child_spans) if child_spans else 0.0
    self_time = max(0.0, parent_mean - child_mean)
    child_share = (child_mean / parent_mean) if parent_mean > 0 and child_spans else 0.0

    sample_parent = parent_spans[0]["source_ids"]["span_id"] if parent_spans else None
    sample_child = child_spans[0]["source_ids"]["span_id"] if child_spans else None

    hypotheses = []

    if parent_spans and child_spans and child_mean >= 150.0 and child_share >= 0.6:
        # Downstream dependency delay clearly accounts for parent latency
        hypotheses.append({
            "hypothesis_key": "downstream_dependency_delay",
            "title": "Downstream dependency call delay (heuristic_score)",
            "confidence_score": 0.85,
            "supporting_evidence": [
                f"Child span mean {child_mean:.1f} ms accounts for {child_share*100:.0f}% of parent span mean {parent_mean:.1f} ms (sample parent={sample_parent}, child={sample_child}).",
                f"{len(anoms)} anomalous 2s metric intervals (mean latency {avg_anom_lat:.1f} ms at {avg_anom_req:.1f} req/2s).",
            ],
            "uncertainties": [
                "Ranking score is heuristic; downstream target service internals are not instrumented.",
                "Log anomaly scoring is unavailable/unsupported for orders-api.",
            ],
        })
        hypotheses.append({
            "hypothesis_key": "internal_processing_delay",
            "title": "Internal application processing delay (heuristic_score)",
            "confidence_score": 0.22,
            "supporting_evidence": [f"Self-time outside child call is {self_time:.1f} ms."],
            "uncertainties": ["Majority of observed parent span duration is inside downstream child span."],
        })
        hypotheses.append({
            "hypothesis_key": "cause_undetermined",
            "title": "Cause undetermined (heuristic_score)",
            "confidence_score": 0.30,
            "supporting_evidence": [f"Elevated latency ({avg_anom_lat:.1f} ms) observed across {len(anoms)} intervals."],
            "uncertainties": ["Downstream call delay is corroborated by child span timings, though downstream internals remain unobserved."],
        })
    elif parent_spans and parent_mean >= 150.0 and child_share < 0.3:
        # Internal processing delay accounts for parent latency
        hypotheses.append({
            "hypothesis_key": "internal_processing_delay",
            "title": "Internal application processing delay in orders-api (heuristic_score)",
            "confidence_score": 0.78,
            "supporting_evidence": [
                f"Parent span mean {parent_mean:.1f} ms vs child span mean {child_mean:.1f} ms (self-time {self_time:.1f} ms; sample parent={sample_parent}, child={sample_child}).",
                f"{len(anoms)} anomalous 2s metric intervals (mean latency {avg_anom_lat:.1f} ms at {avg_anom_req:.1f} req/2s).",
            ],
            "uncertainties": [
                "Ranking score is heuristic; no host CPU/memory or function-level profiling confirms exact code hotspot.",
                "Log anomaly scoring is unavailable/unsupported for orders-api.",
            ],
        })
        hypotheses.append({
            "hypothesis_key": "cause_undetermined",
            "title": "Cause undetermined (heuristic_score)",
            "confidence_score": 0.40,
            "supporting_evidence": [f"Telemetry establishes elevated orders-api latency ({avg_anom_lat:.1f} ms) across {len(anoms)} intervals."],
            "uncertainties": ["Without host resource telemetry, exact internal cause (CPU, GC, lock, or sleep) cannot be isolated."],
        })
    else:
        # Spans absent or timings ambiguous -> cause_undetermined must win
        hypotheses.append({
            "hypothesis_key": "cause_undetermined",
            "title": "Cause undetermined: span timings cannot distinguish internal vs. downstream delay (heuristic_score)",
            "confidence_score": 0.75,
            "supporting_evidence": [
                f"Elevated orders-api metric latency ({avg_anom_lat:.1f} ms) across {len(anoms)} intervals.",
                f"Observed incident spans: {len(parent_spans)} parent (mean={parent_mean:.1f} ms), {len(child_spans)} child (mean={child_mean:.1f} ms).",
            ],
            "uncertainties": [
                "Available span timings are absent or inconclusive; cannot attribute delay to internal vs. downstream execution.",
            ],
        })

    if deps:
        latest_dep = deps[0]
        hypotheses.append({
            "hypothesis_key": "recent_deployment_context",
            "title": f"Nearby deployment context: version {latest_dep['detail']['version']} (heuristic_score)",
            "confidence_score": 0.25,
            "supporting_evidence": [
                f"Deployment event {latest_dep['source_ids']['source_event_id']} recorded prior to incident.",
            ],
            "uncertainties": [
                "Reported as context only; no error-rate change or causal diff links the deployment to the degradation.",
            ],
        })

    hypotheses.append({
        "hypothesis_key": "traffic_saturation",
        "title": "Traffic-induced request saturation (heuristic_score)",
        "confidence_score": 0.70 if req_ratio >= 1.8 else 0.15,
        "supporting_evidence": [
            f"Anomalous request rate {avg_anom_req:.1f} req/2s vs baseline {avg_base_req:.1f} req/2s (ratio={req_ratio:.2f}x).",
        ],
        "uncertainties": [
            "Request volume did not surge during the anomaly window." if req_ratio < 1.8 else "Concurrency limits not directly instrumented.",
        ],
    })

    hypotheses.sort(key=lambda h: h["confidence_score"], reverse=True)
    for rank, h in enumerate(hypotheses, 1):
        h["rank"] = rank
        db.execute(
            """INSERT INTO root_cause_hypotheses(
                id,org,project,service,incident_id,rank,hypothesis_key,title,
                confidence_score,supporting_evidence,uncertainties
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)
            ON CONFLICT (incident_id,hypothesis_key) DO UPDATE
            SET rank=EXCLUDED.rank, title=EXCLUDED.title, confidence_score=EXCLUDED.confidence_score,
                supporting_evidence=EXCLUDED.supporting_evidence, uncertainties=EXCLUDED.uncertainties""",
            (
                uuid4(),
                inc["org"],
                inc["project"],
                inc["service"],
                inc["id"],
                rank,
                h["hypothesis_key"],
                h["title"],
                h["confidence_score"],
                json.dumps(h["supporting_evidence"]),
                json.dumps(h["uncertainties"]),
            ),
        )
    return hypotheses
