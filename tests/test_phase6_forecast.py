"""Phase 6 acceptance & Playwright test: live GRU + persistence forecasts, gap/warm-up, pending->observed, replay, and org isolation."""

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

BUCKET_NS = 2_000_000_000
REF_WINDOW = [
    (6.0, 7.2312, 37.3098),
    (6.0, 89.1441, 412.0282),
    (6.0, 54.2954, 193.0344),
    (6.0, 32.1405, 68.3905),
    (6.0, 36.7391, 91.6607),
]
REF_TARGET = (6.0, 17.7371, 65.892)


def eventually(call, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = call()
        if res:
            return res
        time.sleep(0.4)
    raise AssertionError("timed out waiting for condition")


def send_bucket(api_key: str, svc_name: str, ns: int, req: float, mean_ms: float, p95_ms: float):
    r = client.post(
        "/api/v1/ingest/metrics",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "service_name": svc_name,
            "items": [
                {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_requests_per_interval", "metric_type": "sum", "unit": "count", "value": req},
                {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_latency_mean_ms", "metric_type": "gauge", "unit": "ms", "value": mean_ms},
                {"source_event_id": str(uuid4()), "event_ns": ns, "metric_name": "orders_latency_p95_ms", "metric_type": "gauge", "unit": "ms", "value": p95_ms},
            ],
        },
    )
    assert r.status_code == 200, r.text


def main():
    ha = {
        "Authorization": "Bearer "
        + client.post(
            "/api/v1/auth/login",
            json={"email": "operator-a@sre.local", "password": cfg["A_PASSWORD"]},
        ).json()["access_token"]
    }
    svcs = client.get("/api/v1/services", headers=ha).json()["items"]
    orders_svc = next(s for s in svcs if s["name"] == "orders-api")
    svc_id = orders_svc["service"]

    integ = client.post(
        f"/api/v1/services/{svc_id}/integrations",
        headers=ha,
        json={"integration": f"phase6-fc-{uuid4().hex[:8]}", "environment_name": "production"},
    )
    assert integ.status_code in (200, 201), integ.text
    orders_key = integ.json()["api_key"]
    orders_env = integ.json()["environment"]

    base_ns = ((time.time_ns() // BUCKET_NS) - 12) * BUCKET_NS

    # 1. Warm-up + gap test: send t0, t0+2s, skip t0+4s (gap!), send t0+6s..t0+10s (3 consecutive)
    send_bucket(orders_key, "orders-api", base_ns, 6.0, 10.0, 20.0)
    send_bucket(orders_key, "orders-api", base_ns + BUCKET_NS, 6.0, 11.0, 21.0)
    # Gap at base_ns + 2 * BUCKET_NS
    for i in range(3):
        req, mean_ms, p95_ms = REF_WINDOW[i]
        send_bucket(orders_key, "orders-api", base_ns + (3 + i) * BUCKET_NS, req, mean_ms, p95_ms)

    def check_gap_readiness():
        res = client.get(f"/api/v1/services/{svc_id}/forecasts", headers=ha, params={"environment": orders_env}).json()
        r0 = next((r for r in res["readiness"] if r["state"] == "gap_detected" and r["consecutive_buckets"] == 3), None)
        return res if r0 else None

    gap_res = eventually(check_gap_readiness)
    target_ns = base_ns + 8 * BUCKET_NS
    assert not any(f["target_bucket_ns"] == str(target_ns) for f in gap_res["items"])
    print("PASS warm-up & gap detection verified (3/5 consecutive buckets after gap, 0 forecasts issued)")

    # 2. Complete the 5 consecutive buckets (indices 3,4 of REF_WINDOW at t0+12s, t0+14s) -> pending forecast for t0+16s
    send_bucket(orders_key, "orders-api", base_ns + 6 * BUCKET_NS, *REF_WINDOW[3])
    send_bucket(orders_key, "orders-api", base_ns + 7 * BUCKET_NS, *REF_WINDOW[4])

    def check_pending():
        res = client.get(f"/api/v1/services/{svc_id}/forecasts", headers=ha, params={"environment": orders_env}).json()
        return next((f for f in res["items"] if f["target_bucket_ns"] == str(target_ns)), None)

    fc_pending = eventually(check_pending)
    assert fc_pending["status"] == "pending"
    assert fc_pending["last_input_bucket_ns"] == str(base_ns + 7 * BUCKET_NS)
    assert fc_pending["artifact_version"] == "1.0.0"
    assert abs(fc_pending["forecast_latency_mean_ms"] - 38.93029022216797) < 1e-4
    assert abs(fc_pending["pi90_lower_ms"] - 9.840621948242188) < 1e-4
    assert abs(fc_pending["pi90_upper_ms"] - 96.68388366699219) < 1e-4
    assert fc_pending["forecast_request_count"] == 6.0
    print(f"PASS pending forecast issued with exact parity: lat={fc_pending['forecast_latency_mean_ms']:.4f} PI=[{fc_pending['pi90_lower_ms']:.4f}, {fc_pending['pi90_upper_ms']:.4f}]")

    # 3. Browser verification: chart rendering, auto-update without Refresh, replay, late-response clearing, and org isolation
    target_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(target_ns // 1_000_000_000))
    hb = {
        "Authorization": "Bearer "
        + client.post(
            "/api/v1/auth/login",
            json={"email": "operator-b@sre.local", "password": cfg["B_PASSWORD"]},
        ).json()["access_token"]
    }
    assert client.get(f"/api/v1/services/{svc_id}/forecasts", headers=hb).status_code == 404
    print("PASS direct API isolation: Org B gets 404 for Org A service forecasts")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=os.getenv("CHROME_BIN") or shutil.which("google-chrome"),
            args=["--disable-dev-shm-usage", "--renderer-process-limit=1"],
        )
        page = browser.new_page(ignore_https_errors=True)
        page.goto(API_BASE)
        page.get_by_role("button", name="Sign in").first.click()

        def signin(letter: str):
            page.get_by_label("Email").fill(f"operator-{letter.lower()}@sre.local")
            page.get_by_label("Password").fill(cfg[letter + "_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()

        signin("A")
        proj_sel = page.get_by_label("Project")
        expect(proj_sel).to_be_visible()
        if proj_sel.locator("option", has_text="Default Project").count() > 0:
            proj_sel.select_option(label="Default Project")
        page.get_by_label("Service").select_option(label="orders-api")
        page.get_by_role("tab", name="Forecasts").click()
        expect(page.get_by_role("heading", name="Live forecasts")).to_be_visible()
        page.get_by_label("Forecast environment").select_option(orders_env)
        expect(page.get_by_text("5 / 5 buckets")).to_be_visible()

        lat_chart = page.get_by_role("img", name="Latency forecast chart")
        req_chart = page.get_by_role("img", name="Request count chart")
        expect(lat_chart).to_be_visible()
        expect(req_chart).to_be_visible()
        expect(lat_chart.locator("[data-testid='pi90-band']")).to_have_count(1)

        fc_pt = lat_chart.locator(f"[data-testid='forecast-point'][data-target='{target_ns}']")
        obs_pt = lat_chart.locator(f"[data-testid='observed-point'][data-target='{target_ns}']")
        expect(fc_pt).to_have_count(1)
        expect(fc_pt).to_have_attribute("data-status", "pending")
        expect(obs_pt).to_have_count(0)

        tooltip = page.get_by_test_id("forecast-tooltip")
        expect(tooltip).to_contain_text("Issued:")
        expect(tooltip).to_contain_text("38.93 ms")
        expect(tooltip).to_contain_text("[9.84, 96.68] ms")
        expect(tooltip).to_contain_text("Pending")

        # Send target observation (t0+16s) and verify chart updates AUTOMATICALLY without clicking Refresh
        send_bucket(orders_key, "orders-api", target_ns, *REF_TARGET)
        expect(obs_pt).to_have_count(1, timeout=10000)
        expect(fc_pt).to_have_attribute("data-status", "observed", timeout=10000)
        fc_pt.hover()
        expect(tooltip).to_contain_text("17.74 ms", timeout=10000)

        # Replay 5th and 6th buckets -> verify still only ONE point for target_ns
        send_bucket(orders_key, "orders-api", base_ns + 7 * BUCKET_NS, *REF_WINDOW[4])
        send_bucket(orders_key, "orders-api", target_ns, *REF_TARGET)
        page.wait_for_timeout(2500)
        expect(fc_pt).to_have_count(1)
        expect(obs_pt).to_have_count(1)

        # Late-arriving earlier API response + switching service clears old chart data
        def delay_env_route(route):
            if f"environment={orders_env}" in route.request.url:
                time.sleep(1.2)
            route.continue_()

        page.route("**/api/v1/services/*/forecasts*", delay_env_route)
        page.get_by_label("Forecast environment").select_option(orders_env)
        page.get_by_label("Service").select_option(label="checkout")
        expect(lat_chart).to_have_count(0)
        page.wait_for_timeout(1500)
        expect(lat_chart).to_have_count(0)
        page.unroute("**/api/v1/services/*/forecasts*")

        # Org isolation: sign out and sign in as Org B -> Org A's forecast is not visible
        page.get_by_role("button", name="Sign out").click()
        signin("B")
        page.get_by_role("tab", name="Forecasts").click()
        expect(page.get_by_role("heading", name="Live forecasts")).to_be_visible()
        expect(page.get_by_role("row").filter(has_text=target_iso)).to_have_count(0)

        browser.close()
    print("Phase 6 live forecast Playwright tests PASSED")


if __name__ == "__main__":
    main()
