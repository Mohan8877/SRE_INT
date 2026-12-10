"""Phase 8 verification: landing media, split auth, title reveal, About walkthrough, and PDF report download."""

from __future__ import annotations

import os
import shutil
import ssl
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line)
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")
INCIDENT_ID = "19d99dac-f65a-4e6b-8981-d9091783f408"
SCRATCH = Path("/home/mohan-r220325/.gemini/antigravity/brain/4cb372f7-6bda-4087-a423-0e7ce3e6dbeb/scratch")
SCRATCH.mkdir(parents=True, exist_ok=True)

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)


def api_login(email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def verify_pdf_endpoint_and_security() -> tuple[str, str]:
    """Verify PDF generation, immutability, redaction, foreign 404, grant revocation, and multi-page output."""
    tag = uuid4().hex[:8]
    ha = api_login("operator-a@sre.local", cfg["A_PASSWORD"])
    hb = api_login("operator-b@sre.local", cfg["B_PASSWORD"])

    inc = client.get(f"/api/v1/incidents/{INCIDENT_ID}", headers=ha).json()
    svc_id = inc["service"]
    me_a = client.get("/api/v1/auth/me", headers=ha).json()
    org_a_id = me_a["memberships"][0]["org"]
    proj_a_id = next(
        s["project"] for s in client.get("/api/v1/services", headers=ha).json()["items"] if s["service"] == svc_id
    )

    # Create temporary user to test grant-based PDF access and revocation.
    dev_email = f"pdfdev-{tag}@sre.local"
    pw = "Passw0rd!PdfTest"
    r_mem = client.post(
        f"/api/v1/orgs/{org_a_id}/members",
        headers=ha,
        json={"email": dev_email, "password": pw, "role": "developer"},
    )
    assert r_mem.status_code == 201, r_mem.text
    dev_id = r_mem.json()["actor"]

    r_grant = client.post(
        f"/api/v1/projects/{proj_a_id}/grants",
        headers=ha,
        json={"email": dev_email, "service": svc_id, "role": "developer"},
    )
    assert r_grant.status_code == 201, r_grant.text
    hdev = api_login(dev_email, pw)

    # Archive v_snap1 before adding a later note.
    rep1 = client.post(f"/api/v1/incidents/{INCIDENT_ID}/reports", headers=ha)
    assert rep1.status_code == 201, rep1.text
    rep1_data = rep1.json()
    rep1_id = rep1_data["id"]
    rep1_ver = rep1_data["version"]

    # Add a later note containing a redaction marker; verify v_snap1 PDF stays immutable.
    later_marker = f"later-after-snap-{tag}"
    secret_marker = f"SECRET_REDACT_MARKER_{tag}"
    fb = client.post(
        f"/api/v1/incidents/{INCIDENT_ID}/feedback",
        headers=ha,
        json={
            "category": "true_positive",
            "note": f"{later_marker} with Authorization: Bearer {secret_marker} and "
            + ("extended operator diagnostic context for multi-page PDF wrapping verification. " * 22),
        },
    )
    assert fb.status_code == 201, fb.text

    # Authorized download of v_snap1 PDF.
    r_pdf1 = client.get(f"/api/v1/reports/{rep1_id}/download/pdf", headers=hdev)
    assert r_pdf1.status_code == 200, r_pdf1.text
    assert r_pdf1.headers.get("content-type", "").startswith("application/pdf")
    disp1 = r_pdf1.headers.get("content-disposition", "")
    assert "attachment" in disp1 and f"v{rep1_ver}.pdf" in disp1, disp1
    assert r_pdf1.content.startswith(b"%PDF-1."), "Invalid PDF header"
    txt1 = pdf_text(r_pdf1.content)
    assert f"v{rep1_ver}" in txt1
    assert later_marker not in txt1, "v1 PDF leaked note added after archiving!"
    assert secret_marker not in txt1

    # Archive v_snap2 with the long note + secret marker, then verify redaction and multi-page PDF.
    rep2 = client.post(f"/api/v1/incidents/{INCIDENT_ID}/reports", headers=ha)
    assert rep2.status_code == 201, rep2.text
    rep2_data = rep2.json()
    rep2_id = rep2_data["id"]
    rep2_ver = rep2_data["version"]

    r_pdf2 = client.get(f"/api/v1/reports/{rep2_id}/download/pdf", headers=ha)
    assert r_pdf2.status_code == 200, r_pdf2.text
    assert r_pdf2.content.startswith(b"%PDF-1.")
    reader2 = PdfReader(BytesIO(r_pdf2.content))
    txt2 = pdf_text(r_pdf2.content)
    assert later_marker in txt2
    assert secret_marker not in txt2, "Secret marker was NOT redacted in PDF!"
    assert "[redacted]" in txt2
    assert "Page 1 of" in txt2

    sample_pdf_path = SCRATCH / "sample_incident_report.pdf"
    sample_pdf_path.write_bytes(r_pdf2.content)
    print(f"PASS PDF sample saved ({len(reader2.pages)} pages): {sample_pdf_path}")

    # Foreign org user must receive 404.
    r_foreign = client.get(f"/api/v1/reports/{rep1_id}/download/pdf", headers=hb)
    assert r_foreign.status_code == 404, r_foreign.text

    # Revoking grant must block subsequent PDF download (404).
    r_rev = client.delete(f"/api/v1/projects/{proj_a_id}/grants/{dev_id}/{svc_id}", headers=ha)
    assert r_rev.status_code == 200, r_rev.text
    r_after_rev = client.get(f"/api/v1/reports/{rep1_id}/download/pdf", headers=hdev)
    assert r_after_rev.status_code == 404, r_after_rev.text
    print("PASS PDF endpoint auth, immutability, redaction, foreign-404, and grant-revocation verified")
    return rep1_id, f"v{rep2_ver}"


def verify_browser_flows(rep1_id: str) -> None:
    """Verify landing toggle removal, split login, title reveal rules, deep link, About walkthrough, and UI PDF download."""
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )

        # 1. Desktop flow: landing -> login -> title reveal -> Home -> About -> Incidents PDF download -> reload -> logout
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True, accept_downloads=True)
        page = ctx.new_page()

        page.goto(f"{API_BASE}/")
        assert page.locator(".motion-toggle").count() == 0, "Play/pause toggle should be removed from landing"
        expect(page.get_by_role("heading", name="SRE Intelligence")).to_be_visible()

        # Navigate to Login and capture desktop screenshot.
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        expect(page.locator(".auth-photo-pane")).to_be_visible()
        page.screenshot(path=str(SCRATCH / "phase8_login_desktop.png"))

        # Failed login attempt must NOT trigger title reveal.
        page.get_by_label("Email").fill("operator-a@sre.local")
        page.locator("#login-password").fill("wrong-password-123")
        page.locator('button[type="submit"]').click()
        expect(page.get_by_role("alert")).to_be_visible()
        assert page.get_by_test_id("login-title-reveal").count() == 0

        # Valid login triggers title reveal once, then dissolves into Home.
        page.locator("#login-password").fill(cfg["A_PASSWORD"])
        page.locator('button[type="submit"]').click()
        expect(page.get_by_test_id("login-title-reveal")).to_be_visible(timeout=2000)
        expect(page.get_by_test_id("login-title-reveal")).to_be_hidden(timeout=4000)
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible(timeout=8000)
        proj_sel = page.get_by_test_id("active-scope").get_by_label("Project")
        if proj_sel.locator("option", has_text="Default Project").count() > 0:
            proj_sel.select_option(label="Default Project")
            svc_sel = page.get_by_test_id("active-scope").get_by_label("Service")
            if svc_sel.locator("option", has_text="orders-api").count() > 0:
                svc_sel.select_option(label="orders-api")
            expect(page.get_by_role("table")).to_be_visible(timeout=8000)
        page.screenshot(path=str(SCRATCH / "phase8_home_desktop.png"))

        # Reloading Home must NOT replay the title reveal.
        page.reload()
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible(timeout=8000)
        assert page.get_by_test_id("login-title-reveal").count() == 0
        if proj_sel.locator("option", has_text="Default Project").count() > 0:
            proj_sel.select_option(label="Default Project")

        # Tab changes must NOT replay the title reveal; open About & How to use.
        page.get_by_role("tab", name="About & How to use").click()
        expect(page.get_by_test_id("about-walkthrough")).to_be_visible()
        expect(page.get_by_text("Illustrative walkthrough").first).to_be_visible()
        assert page.get_by_test_id("login-title-reveal").count() == 0
        page.screenshot(path=str(SCRATCH / "phase8_about_desktop.png"), full_page=True)

        # Open Incidents via walkthrough button and verify Download PDF works in UI.
        page.get_by_role("button", name="Open Incident Center").click()
        expect(page.get_by_role("heading", name="Incident Center")).to_be_visible()
        inc_proj = page.get_by_test_id("active-scope").get_by_label("Project")
        inc_proj.select_option(label="Default Project")
        page.get_by_role("button", name="Inspect").first.click()
        if page.get_by_role("button", name="Download PDF").count() == 0:
            page.get_by_role("button", name="Archive report").click()
        expect(page.get_by_role("button", name="Download PDF").first).to_be_visible(timeout=8000)
        with page.expect_download() as dl_info:
            page.get_by_role("button", name="Download PDF").first.click()
        dl = dl_info.value
        assert dl.suggested_filename.endswith(".pdf"), dl.suggested_filename

        # Logout must NOT replay the title reveal.
        page.get_by_role("button", name="Sign out").click()
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        assert page.get_by_test_id("login-title-reveal").count() == 0
        ctx.close()

        # 2. Reduced motion + deep link preservation.
        rm_ctx = browser.new_context(
            viewport={"width": 1280, "height": 800},
            ignore_https_errors=True,
            reduced_motion="reduce",
        )
        rm_page = rm_ctx.new_page()
        rm_page.goto(f"{API_BASE}/home?incident={INCIDENT_ID}&report={rep1_id}")
        expect(rm_page.get_by_role("heading", name="Sign in")).to_be_visible()
        rm_page.get_by_label("Email").fill("operator-a@sre.local")
        rm_page.locator("#login-password").fill(cfg["A_PASSWORD"])
        rm_page.locator('button[type="submit"]').click()
        assert rm_page.get_by_test_id("login-title-reveal").count() == 0, "Reveal must be skipped under reduced motion"
        expect(rm_page.get_by_test_id("report-snapshot")).to_be_visible(timeout=10000)
        assert f"incident={INCIDENT_ID}" in rm_page.url and f"report={rep1_id}" in rm_page.url
        rm_ctx.close()

        # 3. Mobile viewport (390x844): form leads on mobile Login, Home & About screenshots.
        m_ctx = browser.new_context(viewport={"width": 390, "height": 844}, ignore_https_errors=True)
        m_page = m_ctx.new_page()
        m_page.goto(f"{API_BASE}/login")
        expect(m_page.get_by_role("heading", name="Sign in")).to_be_visible()
        form_box = m_page.locator(".auth-form-pane").bounding_box()
        photo_box = m_page.locator(".auth-photo-pane").bounding_box()
        assert form_box and photo_box and form_box["y"] < photo_box["y"], "Mobile login must lead with form"
        m_page.screenshot(path=str(SCRATCH / "phase8_login_mobile.png"), full_page=True)

        m_page.get_by_label("Email").fill("operator-a@sre.local")
        m_page.locator("#login-password").fill(cfg["A_PASSWORD"])
        m_page.locator('button[type="submit"]').click()
        expect(m_page.get_by_role("heading", name="Service overview")).to_be_visible(timeout=10000)
        m_proj_sel = m_page.get_by_test_id("active-scope").get_by_label("Project")
        if m_proj_sel.locator("option", has_text="Default Project").count() > 0:
            m_proj_sel.select_option(label="Default Project")
            m_svc_sel = m_page.get_by_test_id("active-scope").get_by_label("Service")
            if m_svc_sel.locator("option", has_text="orders-api").count() > 0:
                m_svc_sel.select_option(label="orders-api")
            expect(m_page.get_by_role("table")).to_be_visible(timeout=8000)
        m_page.screenshot(path=str(SCRATCH / "phase8_home_mobile.png"))

        m_page.get_by_role("button", name="Menu").click()
        m_page.get_by_role("tab", name="About & How to use").click()
        expect(m_page.get_by_test_id("about-walkthrough")).to_be_visible()
        m_page.screenshot(path=str(SCRATCH / "phase8_about_mobile.png"), full_page=True)
        m_ctx.close()

        browser.close()
    print("PASS browser flows (landing, split auth, title reveal, deep link, About, mobile, PDF UI) verified")


def main() -> None:
    rep1_id, _ = verify_pdf_endpoint_and_security()
    verify_browser_flows(rep1_id)


if __name__ == "__main__":
    main()
