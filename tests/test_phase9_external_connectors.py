"""End-to-end verification for GitHub Status external connector, ML guard, RLS, and External Feeds UI."""

from __future__ import annotations

import os
import shutil
import ssl
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines() if "=" in line)
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")

client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=15,
)


def api_login(email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def main() -> None:
    tag = uuid4().hex[:6]
    ha = api_login("operator-a@sre.local", cfg["A_PASSWORD"])
    hb = api_login("operator-b@sre.local", cfg["B_PASSWORD"])
    me_a = client.get("/api/v1/auth/me", headers=ha).json()
    proj_id = next(p["project"] for p in me_a["projects"] if p["name"] == "Default Project")

    gh_svc_name = f"github-{tag}"
    r_svc = client.post(f"/api/v1/projects/{proj_id}/services", headers=ha, json={"name": gh_svc_name})
    assert r_svc.status_code == 201, r_svc.text
    gh_svc_id = r_svc.json()["service"]
    r_key = client.post(
        f"/api/v1/services/{gh_svc_id}/integrations",
        headers=ha,
        json={"environment": f"prod-{tag}"},
    )
    assert r_key.status_code == 201, r_key.text
    gh_key = r_key.json()["api_key"]

    gh_env = {
        **os.environ,
        "SRE_API_BASE": API_BASE,
        "SRE_TLS_CA": ".local/cert.pem",
        "GITHUB_INGEST_KEY": gh_key,
        "GITHUB_SERVICE_NAME": gh_svc_name,
    }
    r_gh = subprocess.run(
        [".venv/bin/python", "scripts/connectors/github_status.py", "--once"],
        env=gh_env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert r_gh.returncode == 0, r_gh.stderr + r_gh.stdout

    gh_ext = None
    prev_n = -1
    for _ in range(20):
        gh_ext = client.get(f"/api/v1/services/{gh_svc_id}/external", headers=ha).json()
        if gh_ext["total_events"] == prev_n and prev_n > 0:
            break
        prev_n = gh_ext["total_events"]
        time.sleep(0.5)

    assert gh_ext and gh_ext["total_events"] >= 1, gh_ext
    assert gh_ext["github_health"] is not None, gh_ext
    assert len(gh_ext["external_incidents"]) >= 1, gh_ext
    assert gh_ext["ml_compatibility"]["status"] == "unscored_unsupported"

    # Duplicate prevention check.
    first_count = gh_ext["total_events"]
    r_gh2 = subprocess.run(
        [".venv/bin/python", "scripts/connectors/github_status.py", "--once"],
        env=gh_env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert r_gh2.returncode == 0
    time.sleep(1.5)
    gh_ext_after = client.get(f"/api/v1/services/{gh_svc_id}/external", headers=ha).json()
    assert gh_ext_after["total_events"] == first_count

    # Tenant isolation: Org B gets 404.
    assert client.get(f"/api/v1/services/{gh_svc_id}/external", headers=hb).status_code == 404

    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        page.goto(f"{API_BASE}/login")
        page.get_by_label("Email").fill("operator-a@sre.local")
        page.locator("#login-password").fill(cfg["A_PASSWORD"])
        page.locator('button[type="submit"]').click()
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible(timeout=8000)

        page.get_by_test_id("active-scope").get_by_label("Project").select_option(label="Default Project")
        page.get_by_test_id("active-scope").get_by_label("Service").select_option(label=gh_svc_name)
        page.get_by_role("tab", name="External Feeds").click()
        expect(page.get_by_test_id("external-feeds-view")).to_be_visible(timeout=8000)
        expect(page.get_by_text("External service health (GitHub Status)")).to_be_visible(timeout=8000)
        expect(page.get_by_text("External · github").first).to_be_visible()
        b.close()

    print("PASS GitHub Status connector, ML guard, tenant isolation, and External Feeds UI verified")


if __name__ == "__main__":
    main()
