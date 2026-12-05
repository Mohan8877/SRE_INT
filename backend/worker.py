import hashlib
import json
import logging
import socket
import time

from psycopg import OperationalError
from psycopg.errors import ForeignKeyViolation
from redis.exceptions import RedisError, ResponseError
from .erasure import verify_reopen_gate
from .log_intelligence import get_detector, score_log_shadow
from .metric_intelligence import get_metric_bundle, score_metric_shadow
from .shared import (
    ALL_STREAMS,
    DEPLOYMENTS_STREAM,
    GROUP,
    METRICS_STREAM,
    STREAM,
    TRACES_STREAM,
    database,
    queue,
    scope,
)

STREAM_SPECS = {
    STREAM: {
        "table": "log_events",
        "signal": "logs",
        "columns": (
            "org",
            "project",
            "service",
            "integration",
            "source_event_id",
            "event_ns",
            "body",
            "severity",
            "trace_id",
        ),
        "compare": ("event_ns", "body", "severity", "trace_id"),
        "json_cols": (),
    },
    METRICS_STREAM: {
        "table": "metric_samples",
        "signal": "metrics",
        "columns": (
            "org",
            "project",
            "service",
            "integration",
            "source_event_id",
            "event_ns",
            "metric_name",
            "metric_type",
            "unit",
            "value_double",
            "attributes",
        ),
        "compare": ("event_ns", "metric_name", "metric_type", "unit", "value_double"),
        "json_cols": ("attributes",),
    },
    TRACES_STREAM: {
        "table": "spans",
        "signal": "traces",
        "columns": (
            "org",
            "project",
            "service",
            "integration",
            "source_event_id",
            "trace_id",
            "span_id",
            "parent_span_id",
            "name",
            "kind",
            "status_code",
            "start_ns",
            "end_ns",
            "duration_ns",
            "attributes",
        ),
        "compare": ("trace_id", "span_id", "parent_span_id", "name", "start_ns", "end_ns"),
        "json_cols": ("attributes",),
    },
    DEPLOYMENTS_STREAM: {
        "table": "deployment_events",
        "signal": "deployments",
        "columns": (
            "org",
            "project",
            "service",
            "integration",
            "source_event_id",
            "event_ns",
            "version",
            "environment_name",
            "commit_sha",
            "deployed_by",
            "metadata",
        ),
        "compare": ("event_ns", "version", "environment_name", "commit_sha", "deployed_by"),
        "json_cols": ("metadata",),
    },
}

consumer = socket.gethostname()


def update_dependencies(db, event):
    attrs = event.get("attributes") or {}
    peer = attrs.get("peer.service")
    if peer:
        target = db.execute(
            "SELECT id FROM services WHERE org=%s AND project=%s AND name=%s",
            (event["org"], event["project"], peer),
        ).fetchone()
        if target and str(target["id"]) != event["service"]:
            db.execute(
                """INSERT INTO service_dependencies(org,project,source_service,target_service,call_count,last_seen_at)
                VALUES (%s,%s,%s,%s,1,now())
                ON CONFLICT (org,project,source_service,target_service)
                DO UPDATE SET call_count=service_dependencies.call_count+1,last_seen_at=now()""",
                (event["org"], event["project"], event["service"], target["id"]),
            )
    if event.get("parent_span_id"):
        parent = db.execute(
            "SELECT service FROM spans WHERE org=%s AND project=%s AND trace_id=%s AND span_id=%s LIMIT 1",
            (event["org"], event["project"], event["trace_id"], event["parent_span_id"]),
        ).fetchone()
        if parent and str(parent["service"]) != event["service"]:
            db.execute(
                """INSERT INTO service_dependencies(org,project,source_service,target_service,call_count,last_seen_at)
                VALUES (%s,%s,%s,%s,1,now())
                ON CONFLICT (org,project,source_service,target_service)
                DO UPDATE SET call_count=service_dependencies.call_count+1,last_seen_at=now()""",
                (event["org"], event["project"], parent["service"], event["service"]),
            )


def persist(event):
    persist_signal(event, STREAM)


def persist_signal(event, stream=STREAM):
    spec = STREAM_SPECS[stream]
    cols = spec["columns"]
    json_cols = spec["json_cols"]
    values = [
        json.dumps(event.get(k, {})) if k in json_cols else event[k] for k in cols
    ]
    with database("writer") as db:
        scope(db, event)
        new = db.execute(
            f"INSERT INTO {spec['table']}("
            + ",".join(cols)
            + ") VALUES ("
            + ",".join(["%s"] * len(values))
            + ") ON CONFLICT DO NOTHING RETURNING id",
            values,
        ).fetchone()
        if new:
            if stream == TRACES_STREAM:
                update_dependencies(db, event)
            db.execute(
                """INSERT INTO integration_heartbeats(integration,org,project,service,last_seen_at,last_signal_type,events_accepted)
                VALUES (%s,%s,%s,%s,now(),%s,1)
                ON CONFLICT (integration) DO UPDATE
                SET last_seen_at=now(),last_signal_type=EXCLUDED.last_signal_type,
                    events_accepted=integration_heartbeats.events_accepted+1""",
                (
                    event["integration"],
                    event["org"],
                    event["project"],
                    event["service"],
                    spec["signal"],
                ),
            )
        else:
            cmp_cols = spec["compare"]
            old = db.execute(
                f"SELECT {','.join(cmp_cols)} FROM {spec['table']} "
                "WHERE org=%s AND project=%s AND integration=%s AND source_event_id=%s",
                [event[k] for k in ("org", "project", "integration", "source_event_id")],
            ).fetchone()
            if not old or any(event[k] != v for k, v in old.items()):
                fingerprint = hashlib.sha256(json.dumps(values).encode()).hexdigest()
                db.execute(
                    "INSERT INTO conflicts VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (
                        event["org"],
                        event["project"],
                        event["integration"],
                        event["source_event_id"],
                        fingerprint,
                    ),
                )


def consume(stream, entry, fields):
    event = json.loads(fields["event"])
    if stream == STREAM:
        persist(event)
        score_log_shadow(event)
    else:
        persist_signal(event, stream)
        if stream == METRICS_STREAM:
            score_metric_shadow(event)
    print("committed", event["source_event_id"], entry, flush=True)
    queue.xack(stream, GROUP, entry)
    if stream != STREAM:
        queue.xdel(stream, entry)
    print("acknowledged", event["source_event_id"], entry, flush=True)


def ensure_groups():
    for stream in ALL_STREAMS:
        try:
            queue.xgroup_create(stream, GROUP, "0", mkstream=True)
        except ResponseError as err:
            if "BUSYGROUP" not in str(err):
                raise


def run():
    verify_reopen_gate()
    get_detector()
    get_metric_bundle()
    while True:
        try:
            ensure_groups()
            while True:
                had_work = False
                for stream in ALL_STREAMS:
                    _, entries, *_ = queue.xautoclaim(
                        stream, GROUP, consumer, 2000, "0-0", count=20
                    )
                    if entries:
                        had_work = True
                        for entry, fields in entries:
                            handle_entry(stream, entry, fields)
                if not had_work:
                    batches = queue.xreadgroup(
                        GROUP,
                        consumer,
                        {s: ">" for s in ALL_STREAMS},
                        count=20,
                        block=1000,
                    )
                    for stream, entries in batches or []:
                        for entry, fields in entries:
                            handle_entry(stream, entry, fields)
        except (RedisError, OperationalError):
            logging.warning("Store unavailable, retrying pending work")
            time.sleep(1)


def handle_entry(stream, entry, fields):
    try:
        consume(stream, entry, fields)
    except (ValueError, KeyError, TypeError, ForeignKeyViolation) as exc:
        reason = "deleted integration or tenant" if isinstance(exc, ForeignKeyViolation) else "invalid envelope"
        with queue.pipeline() as pipe:
            pipe.xadd(
                "checkout:quarantine",
                {"stream": stream, "entry": entry, "reason": reason},
            )
            pipe.xack(stream, GROUP, entry)
            if stream != STREAM:
                pipe.xdel(stream, entry)
            pipe.execute()


if __name__ == "__main__":
    run()
