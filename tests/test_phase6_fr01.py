"""Phase 6 FR-01 Playwright & API acceptance test: self-serve org creation, password reset, key/session revocation, and explicit member-list RBAC."""

import json
import os
import shutil
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)


def api_login(email: str, password: str):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return r


def pop_reset_entry(email: str) -> dict:
    out = subprocess.check_output(
        ["docker", "compose", "exec", "-T", "redis", "redis-cli", "-a", cfg["REDIS_PASS"], "--no-auth-warning", "LRANGE", "sre:test:reset_outbox", "0", "-1"],
        text=True,
    )
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            item = json.loads(line)
            if item.get("email") == email:
                return item
    raise AssertionError(f"No reset outbox entry found for {email}")


def main():
    tag = uuid4().hex[:8]
    org_name = f"SelfServe Org {tag}"
    admin_email = f"founder-{tag}@sre.local"
    old_pw = "FounderPass!1"
    new_pw = "FounderPass!2"
    proj_name = f"onboarded-{tag}"

    # Capture Org A service ID for cross-org isolation check
    ha_a = {"Authorization": "Bearer " + api_login("operator-a@sre.local", cfg["A_PASSWORD"]).json()["access_token"]}
    org_a_svc = client.get("/api/v1/services", headers=ha_a).json()["items"][0]["service"]

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(API_BASE)

        # 1. Self-serve organization creation via landing -> /signup
        page.get_by_role("button", name="Create workspace").first.click()
        page.get_by_label("Organization name").fill(org_name)
        page.get_by_label("Admin email").fill(admin_email)
        page.get_by_label("Password").fill(old_pw)
        page.locator("form button").click()

        expect(page.get_by_test_id("active-role")).to_have_text("org_admin")
        expect(page.get_by_test_id("active-scope")).to_contain_text(org_name)

        # Onboard a new project, register service, and issue integration key
        page.get_by_role("tab", name="Onboarding & Settings").click()
        panel = page.get_by_label("Onboarding and settings")
        panel.get_by_label("New project name").fill(proj_name)
        panel.get_by_role("button", name="Create project").click()
        expect(page.get_by_test_id("active-scope")).to_contain_text(proj_name)

        panel.get_by_label("Register service").fill("app-svc")
        panel.get_by_role("button", name="Add service").click()
        expect(panel).to_contain_text("app-svc")

        panel.get_by_role("row").filter(has_text="app-svc").get_by_role("button", name="Issue integration key").click()
        key_box = panel.get_by_test_id("issued-key")
        expect(key_box).to_be_visible()
        raw_key = key_box.locator("code").last.inner_text()

        # Verify new admin can access ONLY their own organization
        h_admin = {"Authorization": "Bearer " + api_login(admin_email, old_pw).json()["access_token"]}
        assert client.get(f"/api/v1/services/{org_a_svc}/logs", headers=h_admin).status_code == 404
        me_admin = client.get("/api/v1/auth/me", headers=h_admin).json()
        assert len(me_admin["memberships"]) == 1 and me_admin["memberships"][0]["organization"] == org_name
        new_org_id = me_admin["memberships"][0]["org"]
        new_svc_id = client.get("/api/v1/services", headers=h_admin).json()["items"][0]["service"]

        # Ingest a log event with the new key, wait for persistence, then revoke the key
        log_id = str(uuid4())
        r_ing = client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {raw_key}"},
            json={"service_name": "app-svc", "items": [{"source_event_id": log_id, "event_ns": time.time_ns(), "body": "hello self-serve", "severity": "INFO"}]},
        )
        assert r_ing.status_code == 200, r_ing.text
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            logs = client.get(f"/api/v1/services/{new_svc_id}/logs", headers=h_admin).json()["items"]
            if any(x["source_event_id"] == log_id for x in logs):
                break
            time.sleep(0.4)
        else:
            raise AssertionError("Ingested log did not persist before revocation")

        # 2. Revoke integration key in UI -> ingestion stops, stored data preserved
        panel.get_by_role("button", name="Revoke keys").click()
        expect(panel.get_by_role("status")).to_contain_text("Revoked keys for integration")
        expect(panel.get_by_role("cell", name="0", exact=True)).to_be_visible()
        r_revoked = client.post(
            "/api/v1/ingest/logs",
            headers={"Authorization": f"Bearer {raw_key}"},
            json={"service_name": "app-svc", "items": [{"source_event_id": str(uuid4()), "event_ns": time.time_ns(), "body": "after revoke", "severity": "INFO"}]},
        )
        assert r_revoked.status_code in (401, 403), r_revoked.text
        logs_after = client.get(f"/api/v1/services/{new_svc_id}/logs", headers=h_admin).json()["items"]
        assert any(x["source_event_id"] == log_id for x in logs_after)
        print("PASS self-serve org creation + key revocation (ingestion stopped, prior data preserved)")

        # 3. Session revocation in UI -> immediate 401 on next authenticated request
        assert client.get("/api/v1/auth/me", headers=h_admin).status_code == 200
        panel.get_by_role("button", name="Revoke all sessions").click()
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        assert client.get("/api/v1/auth/me", headers=h_admin).status_code == 401
        print("PASS session revocation invalidated access token on next authenticated request (401)")

        # 4. Password-reset flow: request -> local outbox -> confirm -> old pw fails, reuse fails
        page.get_by_role("button", name="Forgot password").click()
        page.get_by_label("Account email").fill(admin_email)
        page.get_by_role("button", name="Send reset link").click()
        expect(page.get_by_role("status")).to_contain_text("If an account exists")

        outbox_entry = pop_reset_entry(admin_email)
        page.goto(f"{API_BASE}/?reset_token={outbox_entry['token']}")
        expect(page.get_by_role("heading", name="Reset password")).to_be_visible()
        page.get_by_label("New password").fill(new_pw)
        page.get_by_role("button", name="Update password").click()
        expect(page.get_by_role("status")).to_contain_text("Password updated")

        assert api_login(admin_email, old_pw).status_code == 401
        r_new = api_login(admin_email, new_pw)
        assert r_new.status_code == 200
        # Reusing reset token fails
        r_reuse = client.post("/api/v1/auth/password-reset/confirm", json={"token": outbox_entry["token"], "new_password": "AnotherPassword!9"})
        assert r_reuse.status_code == 400
        print("PASS password reset flow verified (old password 401, new password 200, reuse 400)")

        # 5. Explicit member-list permission (GET vs POST for org_admin, sre_engineer, viewer)
        h_admin2 = {"Authorization": "Bearer " + r_new.json()["access_token"]}
        sre_email = f"sre-{tag}@sre.local"
        viewer_email = f"viewer-{tag}@sre.local"
        assert client.get(f"/api/v1/orgs/{new_org_id}/members", headers=h_admin2).status_code == 200
        assert client.post(f"/api/v1/orgs/{new_org_id}/members", headers=h_admin2, json={"email": sre_email, "role": "sre_engineer", "password": old_pw}).status_code == 201
        assert client.post(f"/api/v1/orgs/{new_org_id}/members", headers=h_admin2, json={"email": viewer_email, "role": "viewer", "password": old_pw}).status_code == 201

        h_sre = {"Authorization": "Bearer " + api_login(sre_email, old_pw).json()["access_token"]}
        assert client.get(f"/api/v1/orgs/{new_org_id}/members", headers=h_sre).status_code == 200
        assert client.post(f"/api/v1/orgs/{new_org_id}/members", headers=h_sre, json={"email": viewer_email, "role": "org_admin"}).status_code == 403

        h_view = {"Authorization": "Bearer " + api_login(viewer_email, old_pw).json()["access_token"]}
        assert client.get(f"/api/v1/orgs/{new_org_id}/members", headers=h_view).status_code == 403
        assert client.post(f"/api/v1/orgs/{new_org_id}/members", headers=h_view, json={"email": viewer_email, "role": "org_admin"}).status_code == 403
        print("PASS explicit member-list permissions verified (admin GET=200/POST=201, sre GET=200/POST=403, viewer GET=403/POST=403)")

        browser.close()
    print("Phase 6 FR-01 identity Playwright & API tests PASSED")


if __name__ == "__main__":
    main()
