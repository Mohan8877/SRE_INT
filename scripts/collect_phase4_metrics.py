"""Reproducible 9-run metric dataset collector for Phase 4 (orders-api)."""

import argparse
import csv
import json
import math
import os
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

cfg = dict(line.split("=", 1) for line in Path(".env").read_text().splitlines())
API_BASE = "https://localhost:" + os.getenv("UI_PORT", "18443")
APP_BASE = "http://127.0.0.1:" + os.getenv("OWNED_APP_PORT", "18095")
OUT_DIR = Path(".local/metrics_phase4_v2")
INTERVAL_S = 2
RUN_INTERVALS = 22  # 44 seconds per run
COOLDOWN_S = 4

RUN_PLAN = [
    ("train", "normal"),
    ("train", "high_traffic"),
    ("train", "normal"),
    ("train", "high_traffic"),
    ("train", "normal"),
    ("train", "high_traffic"),
    ("train", "delay_fault"),
    ("validation", "normal"),
    ("validation", "high_traffic"),
    ("validation", "delay_fault"),
    ("validation", "normal"),
    ("validation", "high_traffic"),
    ("validation", "delay_fault"),
    ("test", "normal"),
    ("test", "high_traffic"),
    ("test", "delay_fault"),
    ("test", "normal"),
    ("test", "high_traffic"),
    ("test", "delay_fault"),
]

api_client = httpx.Client(
    base_url=API_BASE,
    verify=ssl.create_default_context(cafile=".local/cert.pem"),
    timeout=10,
)
app_client = httpx.Client(base_url=APP_BASE, timeout=10)


def iso_utc(epoch_s: float) -> str:
    return datetime.fromtimestamp(epoch_s, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def setup_service_and_app() -> tuple[dict, str]:
    r = api_client.post(
        "/api/v1/auth/login",
        json={"email": "operator-a@sre.local", "password": cfg["A_PASSWORD"]},
    )
    r.raise_for_status()
    headers = {"Authorization": "Bearer " + r.json()["access_token"]}
    svcs = api_client.get("/api/v1/services", headers=headers).json()["items"]
    project_id = svcs[0]["project"]

    existing = next((s for s in svcs if s["name"] == "orders-api"), None)
    if existing:
        service_id = existing["service"]
    else:
        cr = api_client.post(
            f"/api/v1/projects/{project_id}/services",
            headers=headers,
            json={"name": "orders-api"},
        )
        cr.raise_for_status()
        service_id = cr.json()["service"]

    ir = api_client.post(f"/api/v1/services/{service_id}/integrations", headers=headers)
    ir.raise_for_status()
    api_key = ir.json()["api_key"]

    env = os.environ.copy()
    env["OWNED_APP_KEY"] = api_key
    subprocess.run(
        ["docker", "compose", "--profile", "phase2", "up", "-d", "--force-recreate", "owned-app"],
        env=env,
        check=True,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if app_client.get("/health").status_code == 200:
                return headers, service_id
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError("owned-app failed to become healthy")


def send_order():
    try:
        app_client.post("/orders", params={"item": "telescope"})
    except httpx.HTTPError:
        pass


def drive_run(split: str, condition: str) -> dict:
    run_id = f"{split}_{condition}_{uuid4().hex[:8]}"
    # Align start to an exact 2-second boundary
    start_tick = math.ceil((time.time() + 1.0) / INTERVAL_S) * INTERVAL_S
    end_tick = start_tick + RUN_INTERVALS * INTERVAL_S
    fault_start = start_tick + 7 * INTERVAL_S if condition == "delay_fault" else None
    fault_end = start_tick + 15 * INTERVAL_S if condition == "delay_fault" else None
    recovery_end = end_tick if condition == "delay_fault" else None

    if time.time() < start_tick:
        time.sleep(start_tick - time.time())

    app_client.post("/control/delay", json={"delay_ms": 0}).raise_for_status()
    rps = 20 if condition == "high_traffic" else 3
    fault_on = False

    with ThreadPoolExecutor(max_workers=16) as pool:
        while time.time() < end_tick:
            now = time.time()
            if condition == "delay_fault":
                if not fault_on and fault_start <= now < fault_end:
                    app_client.post("/control/delay", json={"delay_ms": 350}).raise_for_status()
                    fault_on = True
                elif fault_on and now >= fault_end:
                    app_client.post("/control/delay", json={"delay_ms": 0}).raise_for_status()
                    fault_on = False
            tick_start = time.monotonic()
            for _ in range(rps):
                pool.submit(send_order)
            elapsed = time.monotonic() - tick_start
            if elapsed < 1.0:
                time.sleep(1.0 - elapsed)

    app_client.post("/control/delay", json={"delay_ms": 0}).raise_for_status()
    return {
        "run_id": run_id,
        "split": split,
        "condition": condition,
        "start_tick": start_tick,
        "end_tick": end_tick,
        "start_utc": iso_utc(start_tick),
        "end_utc": iso_utc(end_tick),
        "fault_start_tick": fault_start,
        "fault_end_tick": fault_end,
        "fault_start_utc": iso_utc(fault_start) if fault_start else None,
        "fault_end_utc": iso_utc(fault_end) if fault_end else None,
        "recovery_utc": iso_utc(recovery_end) if recovery_end else None,
        "duration_s": RUN_INTERVALS * INTERVAL_S,
        "intervals": RUN_INTERVALS,
    }


def fetch_all_metrics(headers: dict, service_id: str, since_utc: str, until_utc: str) -> dict:
    # Returns {(bucket_s, metric_name): value}
    by_bucket = {}
    cursor = None
    while True:
        params = {"from": since_utc, "to": until_utc, "limit": 100}
        if cursor:
            params["cursor"] = cursor
        r = api_client.get(f"/api/v1/services/{service_id}/metrics", headers=headers, params=params)
        r.raise_for_status()
        payload = r.json()
        for item in payload["items"]:
            bucket_s = int(item["time_unix_nano"]) // 1_000_000_000
            by_bucket[(bucket_s, item["metric_name"])] = item["value"]
        cursor = payload["next_cursor"]
        if not cursor:
            break
    return by_bucket


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    headers, service_id = setup_service_and_app()
    print(f"Configured orders-api ({service_id}); starting {len(RUN_PLAN)} runs...")

    runs = []
    for idx, (split, condition) in enumerate(RUN_PLAN, 1):
        print(f"[{idx}/{len(RUN_PLAN)}] Running {split} / {condition}...")
        meta = drive_run(split, condition)
        runs.append(meta)
        if idx < len(RUN_PLAN):
            time.sleep(COOLDOWN_S)

    # Allow final interval flush and worker persistence, then re-authenticate (15m token TTL)
    time.sleep(INTERVAL_S + 3)
    r_login = api_client.post(
        "/api/v1/auth/login",
        json={"email": "operator-a@sre.local", "password": cfg["A_PASSWORD"]},
    )
    r_login.raise_for_status()
    headers = {"Authorization": "Bearer " + r_login.json()["access_token"]}
    since_utc = iso_utc(runs[0]["start_tick"] - INTERVAL_S)
    until_utc = iso_utc(runs[-1]["end_tick"] + INTERVAL_S)
    by_bucket = fetch_all_metrics(headers, service_id, since_utc, until_utc)

    series_path = OUT_DIR / "metric_series.csv"
    labels_path = OUT_DIR / "run_labels.csv"
    manifest_path = OUT_DIR / "run_manifest.json"

    with series_path.open("w", newline="") as sf, labels_path.open("w", newline="") as lf:
        sw = csv.writer(sf)
        lw = csv.writer(lf)
        sw.writerow([
            "run_id",
            "split",
            "interval_idx",
            "timestamp_utc",
            "request_count",
            "error_count",
            "latency_mean_ms",
            "latency_p95_ms",
            "observed",
        ])
        lw.writerow(["run_id", "split", "condition", "interval_idx", "fault_active", "label"])

        for run in runs:
            for idx in range(RUN_INTERVALS):
                tick = run["start_tick"] + idx * INTERVAL_S
                req = by_bucket.get((tick, "orders_requests_per_interval"))
                err = by_bucket.get((tick, "orders_errors_per_interval"))
                lat_mean = by_bucket.get((tick, "orders_latency_mean_ms"))
                lat_p95 = by_bucket.get((tick, "orders_latency_p95_ms"))
                observed = int(req is not None)
                sw.writerow([
                    run["run_id"],
                    run["split"],
                    idx,
                    iso_utc(tick),
                    int(req) if req is not None else "",
                    int(err) if err is not None else "",
                    round(lat_mean, 4) if lat_mean is not None else "",
                    round(lat_p95, 4) if lat_p95 is not None else "",
                    observed,
                ])
                fault_active = int(
                    run["fault_start_tick"] is not None
                    and run["fault_start_tick"] <= tick < run["fault_end_tick"]
                )
                lw.writerow([
                    run["run_id"],
                    run["split"],
                    run["condition"],
                    idx,
                    fault_active,
                    fault_active,
                ])

    manifest = {
        "service": "orders-api",
        "service_id": service_id,
        "interval_seconds": INTERVAL_S,
        "run_intervals": RUN_INTERVALS,
        "metrics_schema": {
            "request_count": {"metric_name": "orders_requests_per_interval", "unit": "count", "aggregation": "sum"},
            "error_count": {"metric_name": "orders_errors_per_interval", "unit": "count", "aggregation": "sum"},
            "latency_mean_ms": {"metric_name": "orders_latency_mean_ms", "unit": "ms", "aggregation": "mean"},
            "latency_p95_ms": {"metric_name": "orders_latency_p95_ms", "unit": "ms", "aggregation": "p95"},
        },
        "runs": runs,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Exported Phase 4 dataset to {OUT_DIR}")


if __name__ == "__main__":
    main()
