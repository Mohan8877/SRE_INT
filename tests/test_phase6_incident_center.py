"""Phase 6 Playwright acceptance test for the Incident Center."""

import os
import shutil
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
base = "https://localhost:" + os.getenv("UI_PORT", "18443")

INTERNAL_ID = "19d99dac-f65a-4e6b-8981-d9091783f408"
DOWNSTREAM_ID = "0444f788-4ac2-4cf9-91ee-a081a6d353b4"
METRIC_ONLY_ID = "29ff5bde-8603-4631-80f0-c93b8ec910ae"


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(base)
        page.get_by_role("button", name="Sign in").first.click()

        def signin(letter: str):
            page.get_by_label("Email").fill(f"operator-{letter.lower()}@sre.local")
            page.get_by_label("Password").fill(cfg[letter + "_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()

        signin("A")
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible()
        proj_sel = page.get_by_test_id("active-scope").get_by_label("Project")
        if proj_sel.locator("option", has_text="Default Project").count() > 0:
            proj_sel.select_option(label="Default Project")

        # Navigate to Incident Center and filter by service/environment/status
        page.get_by_role("tab", name="Incidents").click()
        expect(page.get_by_role("heading", name="Incident Center")).to_be_visible()

        page.get_by_label("Filter by service").select_option(label="orders-api")
        page.get_by_label("Filter by status").select_option("resolved")
        expect(page.get_by_role("table")).to_be_visible()

        # 1. Inspect internal-delay incident from list
        page.goto(f"{base}/?incident={INTERNAL_ID}")
        detail = page.get_by_label("Incident detail")
        expect(detail).to_be_visible()
        expect(detail).to_contain_text(INTERNAL_ID)
        expect(detail).to_contain_text("0.7141 (th 0.7051)")
        expect(detail).to_contain_text("Recovery evidence")
        expect(detail).to_contain_text("healthy interval score")
        expect(detail).to_contain_text("Heuristic ranking score: 0.78")
        expect(detail).to_contain_text("Internal application processing delay")
        expect(detail).to_contain_text("Nearby deployments (context only)")

        # Click trace link from span table -> switches to Traces tab with trace filter
        trace_btn = detail.locator("table button.link").first
        expect(trace_btn).to_be_visible()
        trace_btn.click()
        expect(page.get_by_role("heading", name="Distributed traces")).to_be_visible()
        expect(page.get_by_role("button", name="Clear trace filter")).to_be_visible()

        # 2. Downstream-delay incident
        page.goto(f"{base}/?incident={DOWNSTREAM_ID}")
        detail = page.get_by_label("Incident detail")
        expect(detail).to_be_visible()
        expect(detail).to_contain_text("Downstream dependency call delay")
        expect(detail).to_contain_text("Heuristic ranking score: 0.85")
        expect(detail).to_contain_text("th 0.7051")
        expect(detail).to_contain_text("Nearby deployments (context only)")

        # 3. Metric-only (cause_undetermined) incident with unavailable trace evidence
        page.goto(f"{base}/?incident={METRIC_ONLY_ID}")
        detail = page.get_by_label("Incident detail")
        expect(detail).to_be_visible()
        expect(detail).to_contain_text("Cause undetermined")
        expect(detail).to_contain_text("Trace evidence is unavailable for this incident window")

        # 4. Sign out clears previous incident; Org B cannot open Org A incident by direct URL
        page.get_by_role("button", name="Sign out").click()
        signin("B")
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible()
        expect(page.get_by_label("Incident detail")).to_have_count(0)

        page.goto(f"{base}/?incident={DOWNSTREAM_ID}")
        expect(page.get_by_role("alert")).to_contain_text(
            "Incident not found or not accessible in this organization."
        )
        expect(page.get_by_label("Incident detail")).to_have_count(0)

        browser.close()
    print("Phase 6 Incident Center Playwright tests PASSED")


if __name__ == "__main__":
    main()
