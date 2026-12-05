"""Phase 6 Issue 6.2 Playwright & API acceptance test: incident feedback, immutable report archive/download, redaction, viewer denial, and grant revocation."""

import json
import os
import shutil
import ssl
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")
INCIDENT_ID = "19d99dac-f65a-4e6b-8981-d9091783f408"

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
    note1 = f"first-assessment-{tag}"
    note2 = f"later-note-{tag}"
    viewer_email = f"viewer62-{tag}@sre.local"
    dev_email = f"dev62-{tag}@sre.local"
    pw = "Passw0rd!Issue62"

    ha = api_login("operator-a@sre.local", cfg["A_PASSWORD"])
    hb = api_login("operator-b@sre.local", cfg["B_PASSWORD"])
    inc = client.get(f"/api/v1/incidents/{INCIDENT_ID}", headers=ha).json()
    orders_svc_id = inc["service"]
    me_a = client.get("/api/v1/auth/me", headers=ha).json()
    org_a_id = me_a["memberships"][0]["org"]
    proj_a_id = next(s["project"] for s in client.get("/api/v1/services", headers=ha).json()["items"] if s["service"] == orders_svc_id)

    # Setup viewer & developer with grant to orders-api
    v_res = client.post(f"/api/v1/orgs/{org_a_id}/members", headers=ha, json={"email": viewer_email, "role": "viewer", "password": pw})
    assert v_res.status_code == 201, v_res.text
    d_res = client.post(f"/api/v1/orgs/{org_a_id}/members", headers=ha, json={"email": dev_email, "role": "developer", "password": pw})
    assert d_res.status_code == 201, d_res.text
    dev_actor = d_res.json()["actor"]
    assert client.post(f"/api/v1/projects/{proj_a_id}/grants", headers=ha, json={"email": viewer_email, "service": orders_svc_id}).status_code == 201
    assert client.post(f"/api/v1/projects/{proj_a_id}/grants", headers=ha, json={"email": dev_email, "service": orders_svc_id}).status_code == 201

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(f"{API_BASE}/?incident={INCIDENT_ID}")

        def ui_signin(email: str, password: str):
            page.get_by_label("Email").fill(email)
            page.get_by_label("Password").fill(password)
            page.get_by_role("button", name="Sign in").click()

        # 1. Admin adds first assessment, archives report v1, downloads it
        ui_signin("operator-a@sre.local", cfg["A_PASSWORD"])
        detail = page.get_by_label("Incident detail")
        expect(detail).to_be_visible()

        detail.get_by_label("Assessment category").select_option("true_positive")
        detail.get_by_label("Investigation note").fill(note1)
        detail.get_by_role("button", name="Submit assessment").click()
        expect(detail.get_by_test_id("feedback-list")).to_contain_text(note1)

        detail.get_by_role("button", name="Archive report").click()
        snap = page.get_by_test_id("report-snapshot")
        expect(snap).to_be_visible()
        expect(snap).to_contain_text(note1)
        rep_id = snap.locator("code").first.inner_text()

        with page.expect_download() as dl_info:
            detail.get_by_role("row").filter(has_text="operator-a@sre.local").first.get_by_role("button", name="Download JSON").click()
        dl = dl_info.value
        dl_data = json.loads(Path(dl.path()).read_text())
        assert dl_data["report_id"] == rep_id
        assert dl_data["snapshot"]["triggering_score"] is not None
        assert len(dl_data["snapshot"]["supporting_evidence_ids"]) > 0
        assert len(dl_data["snapshot"]["hypotheses"]) > 0
        assert len(dl_data["snapshot"]["recovery_evidence"]) > 0
        assert any(f["note"] == note1 for f in dl_data["snapshot"]["operator_feedback"])

        # Add a second note AFTER archiving v1, then reopen v1 and verify v1 is unchanged
        detail.get_by_label("Assessment category").select_option("resolved")
        detail.get_by_label("Investigation note").fill(note2)
        detail.get_by_role("button", name="Submit assessment").click()
        expect(detail.get_by_test_id("feedback-list")).to_contain_text(note2)

        snap.get_by_role("button", name="Close snapshot").click()
        detail.locator("tbody tr").filter(has_text=f"v{dl_data['version']}").get_by_role("button", name="Open snapshot").click()
        expect(snap).to_contain_text(note1)
        expect(snap).not_to_contain_text(note2)
        print(f"PASS archived report v{dl_data['version']} ({rep_id}) remained immutable after later feedback")

        # 2. Viewer read-only UI and 403 mutation denial
        page.get_by_role("button", name="Sign out").click()
        page.goto(f"{API_BASE}/?incident={INCIDENT_ID}&report={rep_id}")
        ui_signin(viewer_email, pw)
        expect(page.get_by_label("Incident detail")).to_contain_text("Read-only: Viewer role cannot submit incident assessments or archive reports.")
        expect(page.get_by_role("button", name="Submit assessment")).to_have_count(0)
        expect(page.get_by_role("button", name="Archive report")).to_have_count(0)
        expect(page.get_by_test_id("report-snapshot")).to_contain_text(note1)

        hv = api_login(viewer_email, pw)
        assert client.post(f"/api/v1/incidents/{INCIDENT_ID}/feedback", headers=hv, json={"category": "unknown", "note": "x"}).status_code == 403
        assert client.post(f"/api/v1/incidents/{INCIDENT_ID}/reports", headers=hv).status_code == 403
        print("PASS viewer read-only report access and 403 mutation denial verified")

        # 3. Developer can download before grant revocation, and gets 404 after grant revocation
        hd = api_login(dev_email, pw)
        assert client.get(f"/api/v1/reports/{rep_id}/download", headers=hd).status_code == 200
        assert client.delete(f"/api/v1/projects/{proj_a_id}/grants/{dev_actor}/{orders_svc_id}", headers=ha).status_code == 200
        assert client.get(f"/api/v1/reports/{rep_id}/download", headers=hd).status_code == 404

        page.get_by_role("button", name="Sign out").click()
        ui_signin(dev_email, pw)
        expect(page.get_by_test_id("active-role")).to_be_visible()
        page.goto(f"{API_BASE}/?report={rep_id}")
        expect(page.get_by_role("alert").last).to_contain_text("Report not found or not accessible with your current grants.")
        expect(page.get_by_test_id("report-snapshot")).to_have_count(0)
        print("PASS revoked-grant blocked previously copied report URL and download (404)")

        # 4. Cross-organization access denial
        assert client.get(f"/api/v1/reports/{rep_id}", headers=hb).status_code == 404
        assert client.get(f"/api/v1/reports/{rep_id}/download", headers=hb).status_code == 404
        page.get_by_role("button", name="Sign out").click()
        ui_signin("operator-b@sre.local", cfg["B_PASSWORD"])
        expect(page.get_by_test_id("active-role")).to_be_visible()
        page.goto(f"{API_BASE}/?report={rep_id}")
        expect(page.get_by_role("alert").last).to_contain_text("Report not found or not accessible with your current grants.")
        expect(page.get_by_test_id("report-snapshot")).to_have_count(0)
        print("PASS cross-organization report access denied (404)")

        browser.close()
    print("Phase 6 Issue 6.2 Playwright & API tests PASSED")


if __name__ == "__main__":
    main()
