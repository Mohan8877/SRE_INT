"""Phase 2 acceptance tests: multi-signal OTLP & JSON ingestion, trace linking, dependencies, registration, quotas, and tenant isolation."""

import os
import secrets
import ssl
import time
from pathlib import Path
from uuid import uuid4

import httpx
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.proto.common.v1.common_pb2 import AnyValue, KeyValue
from opentelemetry.proto.metrics.v1.metrics_pb2 import Gauge, Metric, NumberDataPoint, ScopeMetrics, ResourceMetrics
from opentelemetry.proto.resource.v1.resource_pb2 import Resource
from opentelemetry.proto.trace.v1.trace_pb2 import ResourceSpans, ScopeSpans, Span, Status

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
base = "https://localhost:" + os.getenv("UI_PORT", "18443")
client = httpx.Client(
    base_url=base,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)


def kv(key: str, value: str) -> KeyValue:
    return KeyValue(key=key, value=AnyValue(string_value=value))


def eventually(call, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = call()
        if res:
            return res
        time.sleep(0.4)
    raise AssertionError("timed out waiting for condition")


def signin(letter: str):
    r = client.post(
        "/api/v1/auth/login",
        json={"email": f"operator-{letter.lower()}@sre.local", "password": cfg[letter + "_PASSWORD"]},
    )
    assert r.status_code == 200, r.text
    headers = {"Authorization": "Bearer " + r.json()["access_token"]}
    svcs = client.get("/api/v1/services", headers=headers).json()["items"]
    return headers, svcs[0]


def main():
    ha, sa = signin("A")
    hb, sb = signin("B")

    # 1. Service & integration registration + tenant isolation
    svc_name = f"orders-api-{uuid4().hex[:8]}"
    r = client.post(f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": svc_name})
    assert r.status_code == 201, r.text
    orders_svc = r.json()["service"]

    # Duplicate service name -> 409
    r_dup = client.post(f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": svc_name})
    assert r_dup.status_code == 409

    # Cross-tenant registration -> 404
    r_cross = client.post(f"/api/v1/projects/{sa['project']}/services", headers=hb, json={"name": "evil-svc"})
    assert r_cross.status_code == 404

    # Register integration & API key
    r_int = client.post(f"/api/v1/services/{orders_svc}/integrations", headers=ha)
    assert r_int.status_code == 201, r_int.text
    api_key = r_int.json()["api_key"]
    assert client.post(f"/api/v1/services/{orders_svc}/integrations", headers=hb).status_code == 404

    # 2. OTLP metrics & traces ingestion
    now_ns = time.time_ns()
    metric_id = str(uuid4())
    m_req = ExportMetricsServiceRequest(
        resource_metrics=[
            ResourceMetrics(
                resource=Resource(attributes=[kv("service.name", svc_name)]),
                scope_metrics=[
                    ScopeMetrics(
                        metrics=[
                            Metric(
                                name="cpu_utilization",
                                unit="percent",
                                gauge=Gauge(
                                    data_points=[
                                        NumberDataPoint(
                                            time_unix_nano=now_ns,
                                            as_double=42.5,
                                            attributes=[kv("sre.event_id", metric_id)],
                                        )
                                    ]
                                ),
                            )
                        ]
                    )
                ],
            )
        ]
    )
    otlp_headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/x-protobuf"}
    assert client.post("/v1/metrics", content=m_req.SerializeToString(), headers=otlp_headers).status_code == 200
    # Wrong service.name -> 403
    m_bad = ExportMetricsServiceRequest(
        resource_metrics=[ResourceMetrics(resource=Resource(attributes=[kv("service.name", "checkout")]))]
    )
    assert client.post("/v1/metrics", content=m_bad.SerializeToString(), headers=otlp_headers).status_code == 403

    trace_id_bytes = secrets.token_bytes(16)
    span_id_bytes = secrets.token_bytes(8)
    trace_hex = trace_id_bytes.hex()
    span_uid = str(uuid4())
    t_req = ExportTraceServiceRequest(
        resource_spans=[
            ResourceSpans(
                resource=Resource(attributes=[kv("service.name", svc_name)]),
                scope_spans=[
                    ScopeSpans(
                        spans=[
                            Span(
                                trace_id=trace_id_bytes,
                                span_id=span_id_bytes,
                                name="POST /orders",
                                kind=Span.SPAN_KIND_SERVER,
                                start_time_unix_nano=now_ns,
                                end_time_unix_nano=now_ns + 15_000_000,
                                status=Status(code=Status.STATUS_CODE_OK),
                                attributes=[kv("sre.event_id", span_uid), kv("peer.service", "checkout")],
                            )
                        ]
                    )
                ],
            )
        ]
    )
    assert client.post("/v1/traces", content=t_req.SerializeToString(), headers=otlp_headers).status_code == 200
    # Replay exact same trace -> idempotent
    assert client.post("/v1/traces", content=t_req.SerializeToString(), headers=otlp_headers).status_code == 200

    # 3. JSON ingestion (logs with trace_id + secret redaction, deployments)
    json_headers = {"Authorization": f"Bearer {api_key}"}
    log_uid = str(uuid4())
    r_log = client.post(
        "/api/v1/ingest/logs",
        headers=json_headers,
        json={
            "service_name": svc_name,
            "items": [
                {
                    "source_event_id": log_uid,
                    "event_ns": now_ns + 5_000_000,
                    "body": "order accepted with Bearer topsecret123",
                    "severity": "INFO",
                    "trace_id": trace_hex,
                }
            ],
        },
    )
    assert r_log.status_code == 200, r_log.text

    dep_uid = str(uuid4())
    r_dep = client.post(
        "/api/v1/ingest/deployments",
        headers=json_headers,
        json={
            "service_name": svc_name,
            "items": [
                {
                    "source_event_id": dep_uid,
                    "event_ns": now_ns,
                    "version": "1.2.0",
                    "environment_name": "production",
                    "commit_sha": "abc1234",
                    "deployed_by": "ci-bot",
                }
            ],
        },
    )
    assert r_dep.status_code == 200, r_dep.text

    # 4. Verify persistence, trace linking, redaction, and dependencies
    metrics = eventually(
        lambda: client.get(f"/api/v1/services/{orders_svc}/metrics", headers=ha).json()["items"]
    )
    assert len(metrics) == 1 and metrics[0]["metric_name"] == "cpu_utilization" and metrics[0]["value"] == 42.5

    def fetch_trace_detail():
        d = client.get(f"/api/v1/services/{orders_svc}/traces/{trace_hex}", headers=ha).json()
        return d if (d["spans"] and d["logs"]) else None

    detail = eventually(fetch_trace_detail)
    assert len(detail["spans"]) == 1
    assert detail["spans"][0]["name"] == "POST /orders"
    assert len(detail["logs"]) == 1
    assert "topsecret123" not in detail["logs"][0]["body"]
    assert "[redacted]" in detail["logs"][0]["body"]

    deps = eventually(
        lambda: client.get(f"/api/v1/services/{orders_svc}/dependencies", headers=ha).json()["items"]
    )
    assert any(d["source_name"] == svc_name and d["target_name"] == "checkout" for d in deps)

    deps_list = eventually(
        lambda: client.get(f"/api/v1/services/{orders_svc}/deployments", headers=ha).json()["items"]
    )
    assert len(deps_list) == 1 and deps_list[0]["version"] == "1.2.0"

    # 5. Cross-tenant isolation on all new endpoints
    for path in ("metrics", "traces", f"traces/{trace_hex}", "deployments", "dependencies", "health"):
        assert client.get(f"/api/v1/services/{orders_svc}/{path}", headers=hb).status_code == 404

    # 6. Quota enforcement & health monitoring
    r_q = client.put(
        f"/api/v1/projects/{sa['project']}/quota",
        headers=ha,
        json={"max_events_per_minute": 100, "max_queue_depth": 10000},
    )
    assert r_q.status_code == 200
    # Lower quota to 1 and send 2 metrics -> 429
    assert (
        client.put(
            f"/api/v1/projects/{sa['project']}/quota",
            headers=ha,
            json={"max_events_per_minute": 1, "max_queue_depth": 10000},
        ).status_code
        == 200
    )
    r_over = client.post(
        "/api/v1/ingest/metrics",
        headers=json_headers,
        json={
            "service_name": svc_name,
            "items": [
                {"metric_name": "m1", "value": 1.0},
                {"metric_name": "m2", "value": 2.0},
            ],
        },
    )
    assert r_over.status_code == 429
    # Restore quota
    assert (
        client.put(
            f"/api/v1/projects/{sa['project']}/quota",
            headers=ha,
            json={"max_events_per_minute": 6000, "max_queue_depth": 10000},
        ).status_code
        == 200
    )

    health = client.get(f"/api/v1/services/{orders_svc}/health", headers=ha).json()
    assert health["status"] == "healthy"
    assert health["counts"]["metrics"] >= 1
    assert health["counts"]["spans"] >= 1
    assert health["counts"]["logs"] >= 1
    assert health["counts"]["deployments"] >= 1
    assert health["integrations"][0]["connected"] is True

    print("Phase 2 acceptance tests PASSED")


if __name__ == "__main__":
    main()
