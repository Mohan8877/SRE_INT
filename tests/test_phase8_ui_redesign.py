"""Playwright verification for Phase 8 dark console redesign: landing interaction, mobile drawer, Home-to-Trace, and 1440px/390px layouts."""

import json
import os
import shutil
import time
from pathlib import Path
from uuid import uuid4

import httpx
from PIL import Image
from playwright.sync_api import expect, sync_playwright

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
BASE = "https://localhost:18443"
OUT_DIR = Path("/home/mohan-r220325/.gemini/antigravity/brain/4cb372f7-6bda-4087-a423-0e7ce3e6dbeb/scratch")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Ensure at least one trace span exists on checkout for Home TraceWaterfall verification
    client = httpx.Client(base_url=BASE, verify=".local/cert.pem", timeout=10)
    now_ns = time.time_ns()
    trace_hex = uuid4().hex
    parent_hex = uuid4().hex[:16]
    child_hex = uuid4().hex[:16]
    r_tr = client.post(
        "/api/v1/ingest/traces",
        headers={"Authorization": f"Bearer {cfg['A_KEY']}"},
        json={
            "service_name": "checkout",
            "items": [
                {
                    "source_event_id": str(uuid4()),
                    "trace_id": trace_hex,
                    "span_id": parent_hex,
                    "parent_span_id": "",
                    "name": "POST /checkout/ui-test",
                    "kind": "SERVER",
                    "status_code": "OK",
                    "start_ns": now_ns - 250_000_000,
                    "end_ns": now_ns,
                },
                {
                    "source_event_id": str(uuid4()),
                    "trace_id": trace_hex,
                    "span_id": child_hex,
                    "parent_span_id": parent_hex,
                    "name": "downstream.payment.charge",
                    "kind": "CLIENT",
                    "status_code": "OK",
                    "start_ns": now_ns - 247_900_000,
                    "end_ns": now_ns - 1_000_000,
                },
            ],
        },
    )
    assert r_tr.status_code == 200, r_tr.text
    time.sleep(1.2)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )

        # 1. Desktop 1440px verification + animated WebP capture + screenshots
        ctx_d = browser.new_context(
            viewport={"width": 1440, "height": 900},
            ignore_https_errors=True,
        )
        page = ctx_d.new_page()
        page.goto(f"{BASE}/")
        expect(page.get_by_role("heading", name="SRE Intelligence")).to_be_visible()
        expect(page.get_by_text("Monitor your services. Trace slow requests. Investigate incidents.")).to_be_visible()
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Desktop landing overflow"

        # Capture hero motion frames + Landing -> /login transition into animated WebP
        frames = []
        for i in range(5):
            f_path = OUT_DIR / f"_rec_{i}.png"
            page.screenshot(path=str(f_path))
            frames.append(Image.open(f_path).convert("RGB"))
            page.wait_for_timeout(250)

        # Verify Pause/Play motion control works
        motion_btn = page.get_by_role("button", name="Pause background motion")
        motion_btn.click()
        expect(page.get_by_role("button", name="Play background motion")).to_be_visible()
        page.get_by_role("button", name="Play background motion").click()

        # Scroll to Trace section and test interactive investigation: Request -> Downstream call
        page.get_by_role("link", name="Explore the platform").click()
        page.wait_for_timeout(400)
        page.get_by_role("button", name="Request").scroll_into_view_if_needed()
        page.get_by_role("button", name="Request").click()
        expect(page.get_by_test_id("example-explanation")).to_contain_text("2.1 ms self-time")
        page.get_by_role("button", name="Downstream call").focus()
        page.keyboard.press("Enter")
        expect(page.get_by_test_id("example-explanation")).to_contain_text("Checkout occupied 247.9 ms of the 250.0 ms request.")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT_DIR / "pass3_landing_desktop.png"), full_page=True)

        # Login screen (shows transition from landing -> /login in recording)
        page.get_by_role("button", name="Sign in").first.click()
        for j in range(5, 8):
            f_path = OUT_DIR / f"_rec_{j}.png"
            page.screenshot(path=str(f_path))
            frames.append(Image.open(f_path).convert("RGB"))
            page.wait_for_timeout(120)
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Desktop login overflow"
        page.screenshot(path=str(OUT_DIR / "pass3_login_desktop.png"), full_page=True)

        rec_path = OUT_DIR / "hero_and_nav_transition.webp"
        frames[0].save(rec_path, save_all=True, append_images=frames[1:], duration=280, loop=0)
        for p_tmp in OUT_DIR.glob("_rec_*.png"):
            p_tmp.unlink(missing_ok=True)
        print("RECORDING_SAVED:", rec_path)

        # Sign in -> /home
        page.get_by_label("Email").fill("operator-a@sre.local")
        page.get_by_label("Password").fill(cfg["A_PASSWORD"])
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Service overview")).to_be_visible()
        page.get_by_test_id("active-scope").get_by_label("Project").select_option(label="Default Project")
        page.get_by_test_id("active-scope").get_by_label("Service").select_option(label="orders-api")
        expect(page.get_by_role("img", name="Latency forecast chart")).to_be_visible()
        assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Desktop home overflow"
        page.screenshot(path=str(OUT_DIR / "pass3_home_desktop.png"), full_page=True)

        # Switch back to checkout and test Home-to-Trace navigation via TraceWaterfall
        page.get_by_test_id("active-scope").get_by_label("Service").select_option(label="checkout")
        wf = page.get_by_label("Trace waterfall", exact=True)
        expect(wf).to_be_visible()
        wf.locator(".waterfall-row").first.click()
        detail = page.get_by_test_id("waterfall-detail")
        expect(detail).to_be_visible()
        detail.get_by_role("button", name="Open in Traces").click()
        expect(page.get_by_role("heading", name="Distributed traces")).to_be_visible()
        ctx_d.close()

        # 2. Mobile 390px verification + accessible drawer (Escape-to-close + focus return) + screenshots
        ctx_m = browser.new_context(viewport={"width": 390, "height": 844}, ignore_https_errors=True)
        mpage = ctx_m.new_page()
        mpage.goto(f"{BASE}/")
        expect(mpage.get_by_role("heading", name="SRE Intelligence")).to_be_visible()
        assert not mpage.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Mobile landing overflow"
        mpage.screenshot(path=str(OUT_DIR / "pass3_landing_mobile.png"), full_page=True)

        mpage.get_by_role("button", name="Sign in").first.click()
        expect(mpage.get_by_role("heading", name="Sign in")).to_be_visible()
        assert not mpage.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Mobile login overflow"
        mpage.screenshot(path=str(OUT_DIR / "pass3_login_mobile.png"), full_page=True)

        mpage.get_by_label("Email").fill("operator-a@sre.local")
        mpage.get_by_label("Password").fill(cfg["A_PASSWORD"])
        mpage.get_by_role("button", name="Sign in").click()
        expect(mpage.get_by_role("heading", name="Service overview")).to_be_visible()
        mpage.wait_for_timeout(700)
        assert not mpage.evaluate("document.documentElement.scrollWidth > window.innerWidth"), "Mobile home overflow"
        mpage.screenshot(path=str(OUT_DIR / "pass3_home_mobile.png"), full_page=True)

        # Open mobile drawer, press Escape, verify focus returns to Menu button
        menu_btn = mpage.get_by_role("button", name="Open navigation menu")
        menu_btn.click()
        drawer = mpage.get_by_role("dialog", name="Navigation menu")
        expect(drawer).to_be_visible()
        mpage.keyboard.press("Escape")
        expect(drawer).to_have_count(0)
        focused_label = mpage.evaluate("document.activeElement?.getAttribute('aria-label')")
        assert focused_label == "Open navigation menu", f"Expected focus return to Menu button, got {focused_label}"
        ctx_m.close()
        browser.close()

    print("Phase 8 UI redesign Playwright tests PASSED")


if __name__ == "__main__":
    main()
