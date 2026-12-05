"""Run against the dedicated local Compose stack. Exercises outages of its stores."""

import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import time
from uuid import UUID, uuid4

import httpx
from playwright.sync_api import sync_playwright, expect
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import (
    ExportLogsServiceRequest,
)

sys.path.insert(0, str(Path("scripts").resolve()))
from order import place_order

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
base = "https://localhost:" + os.getenv("UI_PORT", "18443")
client = httpx.Client(
    base_url=base,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)
evidence = {}


def compose(*args, check=True):
    r = subprocess.run(["docker", "compose", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"Compose {args[0]} failed: " + r.stderr[-500:])
    return r.stdout.strip()


def sql(statement):
    return compose(
        "exec",
        "-T",
        "db",
        "psql",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        "sre",
        "-Atqc",
        statement,
    )


def redis(*args):
    return compose(
        "exec",
        "-T",
        "redis",
        "sh",
        "-c",
        'REDISCLI_AUTH="$REDIS_PASS" redis-cli --raw "$@"',
        "redis-cli",
        *args,
    )


def eventually(call, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = call()
        if result:
            return result
        time.sleep(0.5)
    raise AssertionError("timed out waiting for " + repr(call))


def mark(name, detail=True):
    evidence[name] = detail
    print("PASS", name, flush=True)


def account(letter):
    r = client.post(
        "/api/v1/auth/login",
        json={
            "email": f"operator-{letter.lower()}@sre.local",
            "password": cfg[letter + "_PASSWORD"],
        },
    )
    r.raise_for_status()
    headers = {"Authorization": "Bearer " + r.json()["access_token"]}
    services = client.get("/api/v1/services", headers=headers).json()["items"]
    assert (
        len(services) == 1 and services[0]["organization"] == "Organization " + letter
    )
    return headers, services[0]


def payload(event, body=None):
    req = ExportLogsServiceRequest()
    resource = req.resource_logs.add()
    resource.resource.attributes.add(key="service.name").value.string_value = "checkout"
    record = resource.scope_logs.add().log_records.add(
        time_unix_nano=int(event["time_unix_nano"]), severity_text=event["severity"]
    )
    record.body.string_value = body or event["body"]
    record.attributes.add(key="sre.event_id").value.string_value = event[
        "source_event_id"
    ]
    return req


def export(req, key=None, **headers):
    return client.post(
        "/v1/logs",
        content=req.SerializeToString(),
        headers={
            "Content-Type": "application/x-protobuf",
            "Authorization": "Bearer " + (key or cfg["A_KEY"]),
            **headers,
        },
    )


def source():
    line = compose(
        "exec",
        "-T",
        "checkout",
        "sh",
        "-c",
        'grep "payment went through (transaction_id:" /checkout/checkout.log | tail -1',
    )
    record = json.loads(line)
    uid = str(
        UUID(
            re.fullmatch(
                r"payment went through \(transaction_id: ([a-f0-9-]+)\)",
                record["message"],
            )[1]
        )
    )
    return uid, record["timestamp"]


def row_count(uid):
    return int(
        sql(f"SELECT count(*) FROM log_events WHERE source_event_id='{UUID(uid)}'")
    )


def main():
    if not os.getenv("COMPOSE_PROJECT_NAME", "").startswith("sre-verify-"):
        raise SystemExit(
            "Run scripts/verify.sh to use an isolated verification project."
        )
    assert sql("SELECT count(*) FROM log_events") == "0"
    mark("clean start with empty log table")
    a, sa = account("A")
    b, sb = account("B")
    route = "/api/v1/services/" + sa["service"] + "/logs"
    other = "/api/v1/services/" + sb["service"] + "/logs"

    def find(uid, headers=a, path=route):
        res = client.get(path, headers=headers, params={"event_id": uid})
        res.raise_for_status()
        return res.json()["items"]

    mark(
        "seeded identities", {"organizations": [sa["organization"], sb["organization"]]}
    )
    order = place_order()
    uid, stamp = source()
    event = eventually(lambda: find(uid))[0]
    assert (
        event["body"] == "payment went through"
        and event["severity"] == "INFO"
        and row_count(uid) == 1
    )
    from datetime import datetime

    second, fraction = stamp.removesuffix("Z").split(".")
    expected = int(datetime.fromisoformat(second + "+00:00").timestamp()) * 10**9 + int(
        fraction.ljust(9, "0")
    )
    assert int(event["time_unix_nano"]) == expected

    def stream_entry():
        entries = redis("XRANGE", "checkout:logs:v1", "-", "+").splitlines()
        for idx in range(0, len(entries), 3):
            data = json.loads(entries[idx + 2])
            if data["source_event_id"] == uid:
                assert (
                    data["org"] == str(sa["org"]) and data["service"] == sa["service"]
                )
                return entries[idx]

    entry = eventually(stream_entry)
    logs = compose("logs", "worker")
    assert logs.index("committed " + uid + " " + entry) < logs.index(
        "acknowledged " + uid + " " + entry
    )
    assert 'POST /v1/logs HTTP/1.1" 200' in compose("logs", "api")
    mark(
        "real checkout through Collector, stream, commit and API",
        {
            "order": order,
            "occurrence": uid,
            "source_time": stamp,
            "stream_entry": entry,
        },
    )

    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256

    rotated = uuid4().hex
    hashed = sha256(rotated.encode()).hexdigest()
    sql(
        f"INSERT INTO keys(digest,integration) SELECT '{hashed}',integration FROM keys WHERE digest='{sha256(cfg['A_KEY'].encode()).hexdigest()}'"
    )
    req = payload(event)
    with ThreadPoolExecutor(2) as pool:
        assert all(
            r.status_code == 200
            for r in pool.map(lambda k: export(req, k), [cfg["A_KEY"], rotated])
        )
    assert export(payload(event, "changed")).status_code == 200
    eventually(
        lambda: (
            sql(f"SELECT count(*) FROM conflicts WHERE source_event_id='{uid}'") == "1"
        )
    )
    assert find(uid) == [event] and row_count(uid) == 1
    sql(f"UPDATE keys SET revoked=true WHERE digest='{hashed}'")

    def test_event():
        return {
            **event,
            "source_event_id": str(uuid4()),
            "time_unix_nano": str(time.time_ns()),
        }

    second = test_event()
    assert export(payload(second)).status_code == 200
    eventually(lambda: find(second["source_event_id"]))
    mark("concurrent replay, rotation, conflict, and distinct identical message")

    control = test_event()
    assert export(payload(control), cfg["B_KEY"]).status_code == 200
    eventually(lambda: find(control["source_event_id"], b, other))
    assert find(uid, b, other) == []
    denied = client.get(route, headers=b, params={"event_id": uid})
    unknown = client.get(f"/api/v1/services/{uuid4()}/logs", headers=b)
    assert (
        denied.status_code == unknown.status_code == 404
        and denied.content == unknown.content
    )
    cursor = client.get(route, headers=a, params={"limit": 1}).json()["next_cursor"]
    assert (
        cursor
        and client.get(other, headers=b, params={"cursor": cursor}).status_code == 400
    )
    mark("foreign service, event search and cursor isolation")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(base)

        def signin(letter):
            page.get_by_label("Email").fill(f"operator-{letter.lower()}@sre.local")
            page.get_by_label("Password").fill(cfg[letter + "_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()

        signin("A")
        expect(page.get_by_text(uid, exact=True)).to_be_visible()
        page.reload()
        line = page.get_by_role("row").filter(has_text=uid)
        expect(line).to_contain_text("payment went through")
        expect(line).to_contain_text(stamp[:23] + "Z")
        page.get_by_role("button", name="Sign out").click()
        signin("B")
        expect(page.get_by_text(control["source_event_id"], exact=True)).to_be_visible()
        expect(page.get_by_text(uid, exact=True)).to_have_count(0)
        browser.close()
    mark("React reload and same-browser organization switch")

    def scoped_query(s):
        return f"BEGIN; SELECT set_config('sre.org','{s['org']}',true),set_config('sre.project','{s['project']}',true),set_config('sre.service','{s['service']}',true); SELECT count(*) FROM log_events WHERE source_event_id='{uid}'; COMMIT;"

    checks = sql(
        "SET ROLE sre_reader; "
        + scoped_query(sa)
        + scoped_query(sb)
        + f"SELECT count(*) FROM log_events WHERE source_event_id='{uid}'"
    ).splitlines()
    assert [x for x in checks if x in ("0", "1")] == ["1", "0", "0"]
    # A scoped mapping cannot point at another organization's service.
    sql(f"""DO $$ BEGIN BEGIN INSERT INTO integrations SELECT gen_random_uuid(),org,project,'{sb["service"]}',environment
        FROM integrations WHERE service='{sa["service"]}'; RAISE EXCEPTION 'foreign key accepted';
        EXCEPTION WHEN foreign_key_violation THEN NULL; END; END $$""")
    mark("database row policies, transaction scope reset and composite foreign keys")
    length = redis("XLEN", "checkout:logs:v1")
    assert (
        client.post("/v1/logs").status_code == 401
        and export(req, rotated).status_code == 401
    )
    assert export(req, a["Authorization"][7:]).status_code == 401
    assert (
        client.get(
            route, headers={"Authorization": "Bearer " + cfg["A_KEY"]}
        ).status_code
        == 401
    )
    assert export(req, **{"X-Organization-Id": sa["org"]}).status_code == 400
    foreign = payload(event)
    foreign.resource_logs[0].resource.attributes[0].value.string_value = "foreign"
    assert export(foreign).status_code == 403
    malformed = payload(event)
    malformed.resource_logs[0].scope_logs[0].log_records.add()
    assert (
        export(malformed).status_code == 400
        and redis("XLEN", "checkout:logs:v1") == length
    )
    secret = "REDACTION-CANARY-" + uuid4().hex
    redact = test_event()
    assert export(payload(redact, secret)).status_code == 200
    assert (
        eventually(lambda: find(redact["source_event_id"]))[0]["body"] == "[redacted]"
    )
    assert secret not in redis("XRANGE", "checkout:logs:v1", "-", "+") + redis(
        "XRANGE", "checkout:quarantine", "-", "+"
    ) + compose("logs", "worker", "api", "collector")
    mark("rejected credentials, forged claims, malformed batch and pre-storage masking")

    # Terminate a one-shot instance at each side of the real worker commit.
    for boundary in ["before", "after"]:
        compose("stop", "worker")
        probe = test_event()
        try:
            assert export(payload(probe)).status_code == 200
            code = (
                "import os; from backend import worker as w; "
                + (
                    "w.persist=lambda event: os._exit(42); "
                    if boundary == "before"
                    else "w.queue.xack=lambda *args: os._exit(42); "
                )
                + "w.run()"
            )
            run = subprocess.run(
                [
                    "docker",
                    "compose",
                    "run",
                    "--rm",
                    "--no-deps",
                    "worker",
                    "python",
                    "-c",
                    code,
                ],
                capture_output=True,
                timeout=40,
            )
            assert run.returncode == 42
            assert row_count(probe["source_event_id"]) == (
                0 if boundary == "before" else 1
            )
            assert (
                int(redis("XPENDING", "checkout:logs:v1", "persist").splitlines()[0])
                >= 1
            )
        finally:
            compose("start", "worker")
        eventually(lambda: find(probe["source_event_id"]))
        eventually(
            lambda: (
                redis("XPENDING", "checkout:logs:v1", "persist").splitlines()[0] == "0"
            )
        )
        assert row_count(probe["source_event_id"]) == 1
        mark("worker crash " + boundary + " commit")

    compose("stop", "redis")
    try:
        order2 = place_order()
        uid2, _ = source()
        assert export(req).status_code == 503
        eventually(
            lambda: "Exporting failed" in compose("logs", "--tail", "40", "collector")
        )
    finally:
        compose("start", "redis")
    eventually(lambda: find(uid2))
    assert row_count(uid2) == 1
    mark("Redis outage and Collector retry", {"order": order2, "occurrence": uid2})
    compose("stop", "worker")
    probe = test_event()
    try:
        assert export(payload(probe)).status_code == 200
        compose("stop", "db")
        subprocess.run(
            ["docker", "start", compose("ps", "-a", "-q", "worker")],
            check=True,
            capture_output=True,
        )
        eventually(
            lambda: (
                int(redis("XPENDING", "checkout:logs:v1", "persist").splitlines()[0])
                >= 1
            )
        )
    finally:
        compose("start", "db")
        compose("start", "worker")
    eventually(
        lambda: compose(
            "exec", "-T", "db", "pg_isready", "-U", "postgres", check=False
        ).endswith("accepting connections")
    )
    eventually(lambda: row_count(probe["source_event_id"]) == 1)
    eventually(
        lambda: redis("XPENDING", "checkout:logs:v1", "persist").splitlines()[0] == "0"
    )
    mark("PostgreSQL outage and pending delivery recovery")
    Path(".local/verification.json").write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    main()
