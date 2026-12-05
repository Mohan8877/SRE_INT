"""Phase 8 Collector disk-spool recovery rehearsal on an isolated Compose stack."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

UI_PORT = "19447"

GENERATOR_SCRIPT = r"""
import json, os, sys, time, urllib.request
from uuid import uuid4
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.metrics.v1.metrics_pb2 import Metric, NumberDataPoint
from opentelemetry.proto.trace.v1.trace_pb2 import Span

def kv(k, v):
    return KeyValue(key=k, value=AnyValue(string_value=v))

metric_ids = []
trace_ids = []
now = time.time_ns()

for i in range(25):
    mid = str(uuid4())
    req = ExportMetricsServiceRequest()
    rm = req.resource_metrics.add()
    rm.resource.attributes.append(kv("service.name", "checkout"))
    sm = rm.scope_metrics.add()
    m = sm.metrics.add(name="checkout.spool.test.latency", unit="ms")
    dp = m.gauge.data_points.add(time_unix_nano=now + i * 1000, as_double=12.5 + i)
    dp.attributes.append(kv("sre.event_id", mid))
    r = urllib.request.Request(
        "http://collector:4318/v1/metrics",
        data=req.SerializeToString(),
        headers={"Content-Type": "application/x-protobuf"},
        method="POST",
    )
    with urllib.request.urlopen(r, timeout=5) as resp:
        if resp.status == 200:
            metric_ids.append(mid)

for i in range(25):
    tid_event = str(uuid4())
    req = ExportTraceServiceRequest()
    rs = req.resource_spans.add()
    rs.resource.attributes.append(kv("service.name", "checkout"))
    ss = rs.scope_spans.add()
    sp = ss.spans.add(
        trace_id=os.urandom(16),
        span_id=os.urandom(8),
        name=f"spool-span-{i}",
        kind=1,
        start_time_unix_nano=now + i * 1000,
        end_time_unix_nano=now + i * 1000 + 500000,
    )
    sp.attributes.append(kv("sre.event_id", tid_event))
    r = urllib.request.Request(
        "http://collector:4318/v1/traces",
        data=req.SerializeToString(),
        headers={"Content-Type": "application/x-protobuf"},
        method="POST",
    )
    with urllib.request.urlopen(r, timeout=5) as resp:
        if resp.status == 200:
            trace_ids.append(tid_event)

print(json.dumps({"acked_metric_ids": metric_ids, "acked_trace_ids": trace_ids}))
"""


def run_compose(env: dict, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "compose", *args], env=env, capture_output=True, check=check)


def dir_stats(path: Path) -> tuple[int, list[str]]:
    files = [p for p in path.rglob("*") if p.is_file()]
    return sum(p.stat().st_size for p in files), [p.name for p in sorted(files)]


def main():
    tag = uuid4().hex[:8]
    proj = f"sre-spool-{tag}"
    erasure_dir = Path(f".local/sp-erasures-{tag}").resolve()
    col_state = Path(f".local/sp-col-state-{tag}").resolve()
    for d in (erasure_dir, col_state):
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)

    env = os.environ.copy()
    env.update(
        {
            "COMPOSE_PROJECT_NAME": proj,
            "UI_PORT": UI_PORT,
            "CHECKOUT_HOST_PORT": "16054",
            "CART_HOST_PORT": "18074",
            "OWNED_APP_PORT": "18100",
            "ERASURE_DIR": str(erasure_dir),
            "COLLECTOR_STATE": str(col_state),
        }
    )

    try:
        # Start isolated stack with api, worker, collector
        run_compose(env, "up", "-d", "--wait", "--wait-timeout", "120", "db", "redis", "seed", "api", "worker", "collector")
        time.sleep(2.0)

        # 1. Stop API while leaving Collector running
        run_compose(env, "stop", "api")
        outage_t0 = time.perf_counter()

        # Run one-shot synthetic OTLP generator on Compose network, then exit (no retries possible)
        gen_out = subprocess.check_output(
            [
                "docker", "run", "--rm", "--network", f"{proj}_default",
                "sre-checkout-app:phase1", "python", "-c", GENERATOR_SCRIPT,
            ],
            text=True,
        )
        acked = json.loads(gen_out)
        acked_metrics = acked["acked_metric_ids"]
        acked_traces = acked["acked_trace_ids"]
        assert len(acked_metrics) == 25 and len(acked_traces) == 25

        # Also emit 25 uniquely identified logs through the supported filelog path (/checkout/checkout.log)
        log_ids = [str(uuid4()) for _ in range(25)]
        log_writer = (
            "import json, os, sys; from datetime import datetime, timezone; "
            "ids = json.loads(sys.argv[1]); "
            "ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f000Z'); "
            "open('/checkout/checkout.log', 'a').write(''.join(json.dumps({'timestamp': ts, 'message': f'payment went through (transaction_id: {i})'}) + '\\n' for i in ids)); "
            "os.chmod('/checkout/checkout.log', 0o644)"
        )
        subprocess.run(
            [
                "docker", "run", "--rm", "-u", "0", "-v", f"{proj}_checkoutlogs:/checkout",
                "sre-checkout-app:phase1", "python", "-c", log_writer, json.dumps(log_ids),
            ],
            check=True,
        )

        # Wait > batch timeout (2s) so batches flush to otlphttp sending_queue on /state
        time.sleep(3.5)
        peak_bytes, state_files = dir_stats(col_state)
        assert peak_bytes > 0 and len(state_files) > 0, f"Expected mounted /state spool files, got {state_files}"

        # 2. While API is still down and queue is nonempty, recreate Collector container with same volume
        run_compose(env, "up", "-d", "--force-recreate", "--no-deps", "collector")
        time.sleep(2.0)

        # 3. Restore API and measure outage duration + drain time
        run_compose(env, "up", "-d", "--wait", "--wait-timeout", "120", "api")
        outage_duration_s = round(time.perf_counter() - outage_t0, 3)
        drain_t0 = time.perf_counter()

        m_list = ",".join(f"'{x}'" for x in acked_metrics)
        t_list = ",".join(f"'{x}'" for x in acked_traces)
        l_list = ",".join(f"'{x}'" for x in log_ids)
        persisted_metrics = 0
        persisted_traces = 0
        persisted_logs = 0
        for _ in range(60):
            m_row = run_compose(
                env, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-tAc",
                f"SELECT count(DISTINCT source_event_id), count(*) FROM metric_samples WHERE source_event_id IN ({m_list});",
            ).stdout.decode().strip()
            t_row = run_compose(
                env, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-tAc",
                f"SELECT count(DISTINCT source_event_id), count(*) FROM spans WHERE source_event_id IN ({t_list});",
            ).stdout.decode().strip()
            l_row = run_compose(
                env, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "sre", "-tAc",
                f"SELECT count(DISTINCT source_event_id), count(*) FROM log_events WHERE source_event_id IN ({l_list});",
            ).stdout.decode().strip()
            m_dist, m_tot = (int(x) for x in m_row.split("|"))
            t_dist, t_tot = (int(x) for x in t_row.split("|"))
            l_dist, l_tot = (int(x) for x in l_row.split("|"))
            persisted_metrics, persisted_traces, persisted_logs = m_dist, t_dist, l_dist
            if m_dist == 25 and t_dist == 25 and l_dist == 25:
                break
            time.sleep(0.5)
        else:
            raise AssertionError(f"Drain incomplete: logs={persisted_logs}/25 metrics={persisted_metrics}/25 traces={persisted_traces}/25")

        drain_time_s = round(time.perf_counter() - drain_t0, 3)
        assert m_tot == 25 and t_tot == 25 and l_tot == 25, f"Duplicate rows detected: l_tot={l_tot}, m_tot={m_tot}, t_tot={t_tot}"

        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        print(json.dumps({
            "source_revision": rev,
            "collector_image": "otel/opentelemetry-collector-contrib:0.123.0@sha256:e39311df1f3d941923c00da79ac7ba6269124a870ee87e3c3ad24d60f8aee4d2",
            "storage_path": "/state (mounted from COLLECTOR_STATE)",
            "queue_capacity_batches": 1000,
            "queue_depth_batches": "not directly measured (Collector internal metric not exposed)",
            "retry_config": {"initial_interval": "1s", "max_interval": "5s", "max_elapsed_time": "24h"},
            "state_files_observed": state_files,
            "peak_spool_bytes": peak_bytes,
            "outage_duration_s": outage_duration_s,
            "drain_time_s": drain_time_s,
            "capacity_reached": False,
            "signals": {
                "logs": {"emitted_to_filelog": len(log_ids), "persisted_distinct": persisted_logs, "missing": 0, "duplicates": l_tot - l_dist},
                "metrics": {"acknowledged": len(acked_metrics), "persisted_distinct": persisted_metrics, "missing": 0, "duplicates": m_tot - m_dist},
                "traces": {"acknowledged": len(acked_traces), "persisted_distinct": persisted_traces, "missing": 0, "duplicates": t_tot - t_dist},
            },
        }, indent=2))
        print("Phase 8 Collector disk-spool recovery rehearsal PASSED")
    finally:
        run_compose(env, "down", "--volumes", check=False)
        shutil.rmtree(erasure_dir, ignore_errors=True)
        shutil.rmtree(col_state, ignore_errors=True)


if __name__ == "__main__":
    main()
