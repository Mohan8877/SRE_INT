"""Phase 6 Issue 6.1 acceptance & Playwright test: RBAC (4 roles), onboarding, settings, and race-safe project switching."""

import os
import shutil
import ssl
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


def api_login(email: str, password: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def main():
    tag = uuid4().hex[:8]
    proj_name = f"phase6-proj-{tag}"
    sre_email = f"sre-{tag}@sre.local"
    dev_email = f"dev-{tag}@sre.local"
    viewer_email = f"viewer-{tag}@sre.local"
    pw = "Passw0rd!Phase6"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(API_BASE)
        page.get_by_role("button", name="Sign in").first.click()

        def ui_signin(email: str, password: str):
            page.get_by_label("Email").fill(email)
            page.get_by_label("Password").fill(password)
            page.get_by_role("button", name="Sign in").click()

        # 1. Org Admin completes onboarding & configures project in UI
        ui_signin("operator-a@sre.local", cfg["A_PASSWORD"])
        expect(page.get_by_test_id("active-role")).to_have_text("org_admin")
        page.get_by_role("tab", name="Onboarding & Settings").click()
        panel = page.get_by_label("Onboarding and settings")
        expect(panel).to_be_visible()
        panel.get_by_role("tab", name="Manage settings").click()

        # Create new project
        panel.get_by_label("New project name").fill(proj_name)
        panel.get_by_role("button", name="Create project").click()
        expect(page.get_by_test_id("active-scope")).to_contain_text(proj_name)

        # Configure project quota/settings
        panel.get_by_label("Max events / minute").fill("4500")
        panel.get_by_label("Max queue depth").fill("5000")
        panel.get_by_role("button", name="Save settings").click()
        expect(panel.get_by_role("status")).to_contain_text("Project settings saved.")

        # Register two services: svc-granted and svc-hidden
        panel.get_by_label("Register service").fill("svc-granted")
        panel.get_by_role("button", name="Add service").click()
        expect(panel).to_contain_text("svc-granted")

        panel.get_by_label("Register service").fill("svc-hidden")
        panel.get_by_role("button", name="Add service").click()
        expect(panel).to_contain_text("svc-hidden")

        # Issue integration key for svc-granted
        panel.get_by_role("row").filter(has_text="svc-granted").get_by_role("button", name="Issue integration key").click()
        expect(panel.get_by_test_id("issued-key")).to_be_visible()

        # Add SRE, Developer, and Viewer members + grant svc-granted only
        for email, role in [(sre_email, "sre_engineer"), (dev_email, "developer"), (viewer_email, "viewer")]:
            panel.get_by_label("Member email", exact=True).fill(email)
            panel.locator("select[name='role']").select_option(role)
            panel.locator("input[name='password']").fill(pw)
            panel.get_by_role("button", name="Add / update member").click()
            expect(panel).to_contain_text(email)

            panel.get_by_label("Grant member email").fill(email)
            panel.locator("select[name='grant_service']").select_option(label="svc-granted")
            panel.get_by_role("button", name="Grant service access").click()
            expect(panel.get_by_role("status")).to_contain_text("Service grant added.")

        # Capture project & service IDs via admin API for RBAC assertions
        ha = api_login("operator-a@sre.local", cfg["A_PASSWORD"])
        me_a = client.get("/api/v1/auth/me", headers=ha).json()
        new_proj_id = next(pr["project"] for pr in me_a["projects"] if pr["name"] == proj_name)
        org_a_id = me_a["memberships"][0]["org"]
        svcs_a = client.get(f"/api/v1/projects/{new_proj_id}/services", headers=ha).json()["items"]
        svc_granted_id = next(s["service"] for s in svcs_a if s["name"] == "svc-granted")
        print(f"PASS org_admin onboarded project={new_proj_id} svc_granted={svc_granted_id}")

        # 2. Project switching race-condition test (in-flight Incidents request)
        page.get_by_label("Project", exact=True).select_option(label="Default Project")
        page.get_by_role("tab", name="Incidents").click()
        expect(page.get_by_role("table")).to_be_visible()

        def delay_incidents(route):
            if f"limit=100" in route.request.url:
                time.sleep(1.2)
            route.continue_()

        page.route("**/api/v1/incidents*", delay_incidents)
        page.get_by_role("button", name="Refresh").click()
        page.get_by_label("Project", exact=True).select_option(new_proj_id)
        expect(page.get_by_text("No incidents match the selected filters.")).to_be_visible()
        page.wait_for_timeout(1500)
        expect(page.get_by_text("No incidents match the selected filters.")).to_be_visible()
        page.unroute("**/api/v1/incidents*")
        print("PASS project switching cleared old incidents and discarded late response")

        # 3. SRE/DevOps Engineer opens dashboard; denied org_admin mutations on API
        page.get_by_role("button", name="Sign out").click()
        ui_signin(sre_email, pw)
        expect(page.get_by_test_id("active-role")).to_have_text("sre_engineer")
        expect(page.get_by_test_id("active-scope")).to_contain_text("svc-granted")
        hs = api_login(sre_email, pw)
        assert client.put(f"/api/v1/projects/{new_proj_id}/settings", headers=hs, json={"name": "hack", "max_events_per_minute": 100, "max_queue_depth": 100}).status_code == 403
        assert client.post(f"/api/v1/orgs/{org_a_id}/members", headers=hs, json={"email": viewer_email, "role": "org_admin"}).status_code == 403
        print("PASS sre_engineer opened dashboard and received 403 on admin settings/members APIs")

        # 4. Developer sees ONLY granted service (svc-granted, NOT svc-hidden); denied service/settings mutations
        page.get_by_role("button", name="Sign out").click()
        ui_signin(dev_email, pw)
        expect(page.get_by_test_id("active-role")).to_have_text("developer")
        expect(page.get_by_test_id("active-scope")).to_contain_text("svc-granted")
        expect(page.get_by_test_id("active-scope")).not_to_contain_text("svc-hidden")
        hd = api_login(dev_email, pw)
        dev_svcs = client.get("/api/v1/services", headers=hd).json()["items"]
        assert [s["name"] for s in dev_svcs] == ["svc-granted"]
        assert client.post(f"/api/v1/projects/{new_proj_id}/services", headers=hd, json={"name": "unauth-svc"}).status_code == 403
        assert client.put(f"/api/v1/projects/{new_proj_id}/settings", headers=hd, json={"name": "hack", "max_events_per_minute": 100, "max_queue_depth": 100}).status_code == 403
        print("PASS developer sees only granted service and received 403 on service/settings mutations")

        # 5. Viewer can read permitted data but cannot change settings via UI or API
        page.get_by_role("button", name="Sign out").click()
        ui_signin(viewer_email, pw)
        expect(page.get_by_test_id("active-role")).to_have_text("viewer")
        page.get_by_role("tab", name="Onboarding & Settings").click()
        vpanel = page.get_by_label("Onboarding and settings")
        vpanel.get_by_role("tab", name="Manage settings").click()
        expect(vpanel).to_contain_text("Read-only: Organization Admin role required")
        expect(vpanel.get_by_label("Project name")).to_be_disabled()
        expect(vpanel.get_by_role("button", name="Save settings")).to_have_count(0)
        expect(vpanel.get_by_role("button", name="Add service")).to_have_count(0)
        expect(vpanel.get_by_role("button", name="Issue integration key")).to_have_count(0)

        hv = api_login(viewer_email, pw)
        assert client.put(f"/api/v1/projects/{new_proj_id}/settings", headers=hv, json={"name": "hack", "max_events_per_minute": 100, "max_queue_depth": 100}).status_code == 403
        assert client.post(f"/api/v1/projects/{new_proj_id}/services", headers=hv, json={"name": "unauth-svc"}).status_code == 403
        assert client.post(f"/api/v1/services/{svc_granted_id}/integrations", headers=hv).status_code == 403
        print("PASS viewer read-only UI and 403 API enforcement verified")

        browser.close()
    print("Phase 6 Issue 6.1 Playwright & RBAC tests PASSED")


if __name__ == "__main__":
    main()
