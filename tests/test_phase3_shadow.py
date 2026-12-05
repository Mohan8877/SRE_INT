"""Phase 3 Issue 3.3 acceptance tests: model registry, HDFS shadow replay, unsupported app coverage, idempotency, and tenant isolation."""

import os
import secrets
import ssl
import time
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
base = "https://localhost:" + os.getenv("UI_PORT", "18443")
client = httpx.Client(
    base_url=base,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)

HDFS_ANOMALY_MSGS = [
    "INFO dfs.DataNode$DataXceiver: Receiving block blk_-3102267849859399193 src: /10.251.43.11:50010 dest: /10.251.43.11:50010",
    "INFO dfs.DataNode$DataXceiver: Receiving block blk_-3102267849859399193 src: /10.251.43.11:50010 dest: /10.251.43.11:50010",
    "INFO dfs.FSNamesystem: BLOCK* NameSystem.allocateBlock: /user/root/rand/_temporary/_task_200811092030_0001_m_000000_0/part-00000 blk_-3102267849859399193",
    "INFO dfs.DataNode$DataXceiver: writeBlock blk_-3102267849859399193 received exception java.net.SocketTimeoutException",
    "INFO dfs.DataNode$PacketResponder: PacketResponder blk_-3102267849859399193 2 Exception java.io.EOFException",
    "INFO dfs.DataNode$PacketResponder: PacketResponder blk_-3102267849859399193 for block blk_-3102267849859399193 terminating",
    "INFO dfs.DataNode$BlockReceiver: Exception in receiveBlock for block blk_-3102267849859399193 java.io.IOException: Connection reset by peer",
    "INFO dfs.DataNode$DataXceiver: writeBlock blk_-3102267849859399193 received exception java.io.IOException: Connection reset by peer",
]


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

    # 1. Model registry endpoints + unauthenticated check
    assert client.get("/api/v1/models").status_code == 401
    models = client.get("/api/v1/models", headers=ha).json()["items"]
    hdfs_model = next(m for m in models if m["name"] == "hdfs-log-sequence-transformer")
    assert hdfs_model["latest_version"] == "1.0.0"
    assert hdfs_model["latest_status"] == "SHADOW_UNVERIFIED_RUN_ID"
    assert hdfs_model["scoring_method"] == "len_norm"
    assert abs(hdfs_model["threshold"] - 6.787371943987393) < 1e-12
    assert hdfs_model["comparison"] == ">="
    assert hdfs_model["provenance"]["status"] == "unverified_run_id"
    versions = client.get(f"/api/v1/models/{hdfs_model['id']}/versions", headers=ha).json()["items"]
    assert len(versions) == 1 and versions[0]["artifact_sha256"].startswith("481034ac")

    # 2. Private HDFS anomaly sequence replay in shadow mode
    hdfs_svc_name = f"hdfs-replay-{uuid4().hex[:8]}"
    hdfs_svc = client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": hdfs_svc_name}
    ).json()["service"]
    hdfs_key = client.post(f"/api/v1/services/{hdfs_svc}/integrations", headers=ha).json()["api_key"]

    trace_id = secrets.token_hex(16)
    base_ns = time.time_ns()
    event_ids = [str(uuid4()) for _ in HDFS_ANOMALY_MSGS]
    r_ing = client.post(
        "/api/v1/ingest/logs",
        headers={"Authorization": f"Bearer {hdfs_key}"},
        json={
            "service_name": hdfs_svc_name,
            "items": [
                {
                    "source_event_id": eid,
                    "event_ns": base_ns + idx * 1_000_000,
                    "body": body,
                    "severity": "INFO",
                    "trace_id": trace_id,
                }
                for idx, (eid, body) in enumerate(zip(event_ids, HDFS_ANOMALY_MSGS))
            ],
        },
    )
    assert r_ing.status_code == 200, r_ing.text

    scored_rows = eventually(
        lambda: [
            item
            for item in client.get(
                f"/api/v1/intelligence/anomalies?service={hdfs_svc}&scoring_status=scored",
                headers=ha,
            ).json()["items"]
            if item["event_count"] == 8
        ]
    )
    last_scored = scored_rows[0]
    assert last_scored["sequence_key"] == trace_id
    assert last_scored["template_coverage"] == 0.5
    assert abs(last_scored["anomaly_score"] - 10.960874) < 1e-4
    assert last_scored["predicted_anomaly"] is True
    assert last_scored["shadow_mode"] is True

    # Replay exact same event_id -> idempotent (still 1 row for that source_event_id)
    r_rep = client.post(
        "/api/v1/ingest/logs",
        headers={"Authorization": f"Bearer {hdfs_key}"},
        json={
            "service_name": hdfs_svc_name,
            "items": [
                {
                    "source_event_id": event_ids[-1],
                    "event_ns": base_ns + 7 * 1_000_000,
                    "body": HDFS_ANOMALY_MSGS[-1],
                    "severity": "INFO",
                    "trace_id": trace_id,
                }
            ],
        },
    )
    assert r_rep.status_code == 200
    time.sleep(1.5)
    after_replay = client.get(
        f"/api/v1/intelligence/anomalies?service={hdfs_svc}&scoring_status=scored", headers=ha
    ).json()["items"]
    assert sum(1 for item in after_replay if item["source_event_id"] == event_ids[-1]) == 1

    # 3. Unsupported application logs (orders-api) -> unscored_unsupported with template_coverage == 0.0
    app_svc_name = f"orders-api-{uuid4().hex[:8]}"
    app_svc = client.post(
        f"/api/v1/projects/{sa['project']}/services", headers=ha, json={"name": app_svc_name}
    ).json()["service"]
    app_key = client.post(f"/api/v1/services/{app_svc}/integrations", headers=ha).json()["api_key"]
    app_trace = secrets.token_hex(16)
    assert (
        client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {app_key}"},
            json={
                "service_name": app_svc_name,
                "items": [
                    {"source_event_id": str(uuid4()), "event_ns": base_ns, "body": "POST /orders completed with 200", "severity": "INFO", "trace_id": app_trace},
                    {"source_event_id": str(uuid4()), "event_ns": base_ns + 1_000_000, "body": "GET /health completed with 200", "severity": "INFO", "trace_id": app_trace},
                ],
            },
        ).status_code
        == 200
    )
    unscored = eventually(
        lambda: client.get(
            f"/api/v1/intelligence/anomalies?service={app_svc}&scoring_status=unscored_unsupported",
            headers=ha,
        ).json()["items"]
    )
    assert unscored[0]["template_coverage"] == 0.0
    assert unscored[0]["anomaly_score"] is None
    assert unscored[0]["predicted_anomaly"] is False

    # 4. Tenant isolation: B gets 404 on A's services and 0 A rows in unfiltered list
    assert client.get(f"/api/v1/intelligence/anomalies?service={hdfs_svc}", headers=hb).status_code == 404
    assert client.get(f"/api/v1/intelligence/anomalies?service={app_svc}", headers=hb).status_code == 404
    b_rows = client.get("/api/v1/intelligence/anomalies", headers=hb).json()["items"]
    assert all(r["service"] not in (hdfs_svc, app_svc) for r in b_rows)

    print("Phase 3 shadow-mode acceptance tests PASSED")


if __name__ == "__main__":
    main()
