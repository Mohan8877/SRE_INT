"""Phase 7 Issue 7.1 security & privacy audit suite (runs against an isolated Compose stack with synthetic records)."""

import json
import os
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "19443")

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)


def sql(stmt: str) -> str:
    return subprocess.check_output(
        ["docker", "compose", "exec", "-T", "db", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "sre", "-Atqc", stmt],
        text=True,
    ).strip()


def main():
    tag = uuid4().hex[:8]
    marker = f"SyntheticSecret71_{tag}"

    # 1. Verify sre_reader DB privileges & RLS posture
    privs = sql(
        "SELECT column_name, privilege_type FROM information_schema.column_privileges "
        "WHERE grantee='sre_reader' AND table_name='accounts' ORDER BY column_name, privilege_type;"
    )
    assert "email|UPDATE" not in privs and "id|UPDATE" not in privs, f"Excess UPDATE privilege on accounts: {privs}"
    assert "password_hash|UPDATE" in privs, f"Missing password_hash UPDATE: {privs}"
    rls = sql("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname='sre_reader';")
    assert rls == "f|f", f"Unexpected sre_reader role flags: {rls}"
    print("PASS sre_reader narrowed to UPDATE(password_hash) on accounts; no superuser/bypassrls")

    # 2. Verify Redis reset outbox confinement when RESET_OUTBOX_ENABLED=0
    if os.getenv("RESET_OUTBOX_ENABLED", "0") == "0":
        r = client.post("/api/v1/auth/password-reset/request", json={"email": "operator-a@sre.local"})
        assert r.status_code == 200
        llen = subprocess.check_output(
            ["docker", "compose", "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "LLEN", "sre:test:reset_outbox"],
            text=True,
        ).strip()
        assert llen == "0", f"Reset outbox should be empty when disabled, got {llen}"
        print("PASS Redis reset outbox confined (LLEN=0 when RESET_OUTBOX_ENABLED=0)")
        return

    # 3. Create synthetic org & trace sensitive marker through ingestion -> feedback -> report -> download
    org_name = f"AuditOrg-{tag}"
    admin_email = f"audit-admin-{tag}@sre.local"
    pw = "AuditPass!71"
    reg = client.post("/api/v1/auth/register-org", json={"organization_name": org_name, "email": admin_email, "password": pw})
    assert reg.status_code == 201, reg.text
    reg_j = reg.json()
    h_admin = {"Authorization": "Bearer " + reg_j["access_token"]}
    org_id, proj_id = reg_j["org"], reg_j["project"]

    svc_res = client.post(f"/api/v1/projects/{proj_id}/services", headers=h_admin, json={"name": "audit-svc"})
    assert svc_res.status_code == 201, svc_res.text
    svc_id = svc_res.json()["service"]

    integ = client.post(f"/api/v1/services/{svc_id}/integrations", headers=h_admin)
    assert integ.status_code == 201, integ.text
    api_key = integ.json()["api_key"]
    env_id = integ.json()["environment"]

    # Ingest sensitive marker in log body & attributes
    log_id = str(uuid4())
    ing = client.post(
        "/api/v1/ingest/logs",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "service_name": "audit-svc",
            "items": [
                {
                    "source_event_id": log_id,
                    "event_ns": time.time_ns(),
                    "body": f"Leak check api_key={marker} and Bearer {marker}",
                    "severity": "ERROR",
                    "attributes": {"password": marker, "safe": "ok"},
                }
            ],
        },
    )
    assert ing.status_code == 200, ing.text

    # Insert synthetic incident & attach feedback containing sensitive marker
    inc_id = str(uuid4())
    now_ns = time.time_ns()
    sql(
        f"INSERT INTO incidents(id,org,project,service,environment,title,severity,status,shadow_mode,healthy_streak,first_seen_ns,last_seen_ns) "
        f"VALUES ('{inc_id}','{org_id}','{proj_id}','{svc_id}','{env_id}','Synthetic audit incident','medium','resolved',true,3,{now_ns},{now_ns});"
    )
    fb = client.post(
        f"/api/v1/incidents/{inc_id}/feedback",
        headers=h_admin,
        json={"category": "true_positive", "note": f"Operator note password={marker}"},
    )
    assert fb.status_code == 201, fb.text
    assert marker not in fb.json()["note"], f"Feedback note unredacted: {fb.json()}"

    rep = client.post(f"/api/v1/incidents/{inc_id}/reports", headers=h_admin)
    assert rep.status_code == 201, rep.text
    rep_id = rep.json()["id"]

    stored_snap = sql(f"SELECT snapshot::text FROM incident_reports WHERE id='{rep_id}';")
    assert marker not in stored_snap, "Sensitive marker leaked into stored report snapshot"
    dl = client.get(f"/api/v1/reports/{rep_id}/download", headers=h_admin)
    assert dl.status_code == 200
    assert marker not in dl.text, "Sensitive marker leaked into downloaded report"

    # Wait briefly for worker and verify log_events redacted too
    time.sleep(1.5)
    stored_log = sql(f"SELECT body FROM log_events WHERE source_event_id='{log_id}';")
    assert marker not in stored_log, f"Sensitive marker leaked into log_events: {stored_log}"
    print("PASS sensitive marker redacted across ingestion, feedback, stored snapshot, and JSON download")

    # 4. Verify non-admin cannot delete org; org_admin deletion removes synthetic org while preserving Org A/B
    sre_email = f"audit-sre-{tag}@sre.local"
    assert client.post(f"/api/v1/orgs/{org_id}/members", headers=h_admin, json={"email": sre_email, "role": "sre_engineer", "password": pw}).status_code == 201
    h_sre = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": sre_email, "password": pw}).json()["access_token"]}
    assert client.delete(f"/api/v1/orgs/{org_id}", headers=h_sre).status_code == 403

    org_a_before = int(sql("SELECT count(*) FROM organizations WHERE name='Organization A';"))
    org_b_before = int(sql("SELECT count(*) FROM organizations WHERE name='Organization B';"))
    assert org_a_before == 1 and org_b_before == 1

    del_res = client.delete(f"/api/v1/orgs/{org_id}", headers=h_admin)
    assert del_res.status_code == 200, del_res.text

    assert sql(f"SELECT count(*) FROM organizations WHERE id='{org_id}';") == "0"
    assert sql(f"SELECT count(*) FROM incident_reports WHERE org='{org_id}';") == "0"
    assert sql(f"SELECT count(*) FROM incident_feedback WHERE org='{org_id}';") == "0"
    assert sql(f"SELECT count(*) FROM log_events WHERE org='{org_id}';") == "0"
    assert sql("SELECT count(*) FROM organizations WHERE name='Organization A';") == "1"
    assert sql("SELECT count(*) FROM organizations WHERE name='Organization B';") == "1"
    print("PASS synthetic org deletion cascaded cleanly while preserving Organization A and B")

    # 5. Verify model promotion remains disabled
    models = client.get("/api/v1/models", headers={"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"email": "operator-a@sre.local", "password": cfg["A_PASSWORD"]}).json()["access_token"]}).json()["items"]
    assert len(models) > 0
    assert client.post(f"/api/v1/models/{models[0]['id']}/promote").status_code in (404, 405)
    assert all(m["latest_status"].startswith("SHADOW_") for m in models)
    print("PASS model promotion disabled (404/405) and all models remain in SHADOW_* status")
    print("Phase 7 Issue 7.1 security & privacy audit PASSED")


if __name__ == "__main__":
    main()
