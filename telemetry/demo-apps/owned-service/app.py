"""Owned FastAPI monitored application (orders-api) with fixed-interval metrics and controlled delay."""

import asyncio
import json
import math
import os
import secrets
import ssl
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

SRE_API_URL = os.getenv("SRE_API_URL", "https://api:8443")
SRE_API_KEY = os.getenv("SRE_API_KEY", "")
SRE_CA_FILE = os.getenv("SRE_CA_FILE", "/ca.pem")
SERVICE_NAME = os.getenv("SERVICE_NAME", "orders-api")
APP_VERSION = os.getenv("APP_VERSION", "1.1.0")
COMMIT_SHA = os.getenv("COMMIT_SHA", "phase4-metrics")
INTERVAL_SECONDS = int(os.getenv("METRIC_INTERVAL_SECONDS", "2"))

_ssl_ctx = (
    ssl.create_default_context(cafile=SRE_CA_FILE)
    if os.path.exists(SRE_CA_FILE)
    else ssl.create_default_context()
)

_lock = threading.Lock()
_latencies_ms: list[float] = []
_req_count = 0
_err_count = 0
_injected_delay_ms = 0
_delay_mode = "internal"
_stop_event = threading.Event()


_ship_pool = ThreadPoolExecutor(max_workers=2)


def _post_telemetry(signal: str, items: list[dict]) -> None:
    req = urllib.request.Request(
        f"{SRE_API_URL}/api/v1/ingest/{signal}",
        data=json.dumps({"service_name": SERVICE_NAME, "items": items}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {SRE_API_KEY}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, context=_ssl_ctx, timeout=3):
            pass
    except Exception:
        pass


def ship(signal: str, items: list[dict]) -> None:
    if not SRE_API_KEY or not items:
        return
    _ship_pool.submit(_post_telemetry, signal, items)


def _flush_loop() -> None:
    next_tick = math.ceil(time.time() / INTERVAL_SECONDS) * INTERVAL_SECONDS
    while not _stop_event.is_set():
        wait = next_tick - time.time()
        if wait > 0:
            _stop_event.wait(wait)
        if _stop_event.is_set():
            break
        bucket_ns = int(next_tick * 1_000_000_000)
        next_tick += INTERVAL_SECONDS

        with _lock:
            global _req_count, _err_count
            req_c = _req_count
            err_c = _err_count
            lats = list(_latencies_ms)
            _req_count = 0
            _err_count = 0
            _latencies_ms.clear()

        metrics_batch = [
            {
                "source_event_id": str(uuid4()),
                "event_ns": bucket_ns,
                "metric_name": "orders_requests_per_interval",
                "metric_type": "sum",
                "unit": "count",
                "value": float(req_c),
                "attributes": {"interval_s": INTERVAL_SECONDS, "agg": "sum"},
            },
            {
                "source_event_id": str(uuid4()),
                "event_ns": bucket_ns,
                "metric_name": "orders_errors_per_interval",
                "metric_type": "sum",
                "unit": "count",
                "value": float(err_c),
                "attributes": {"interval_s": INTERVAL_SECONDS, "agg": "sum"},
            },
        ]
        if lats:
            lats.sort()
            mean_ms = sum(lats) / len(lats)
            p95_idx = max(0, math.ceil(0.95 * len(lats)) - 1)
            p95_ms = lats[p95_idx]
            metrics_batch.extend(
                [
                    {
                        "source_event_id": str(uuid4()),
                        "event_ns": bucket_ns,
                        "metric_name": "orders_latency_mean_ms",
                        "metric_type": "gauge",
                        "unit": "ms",
                        "value": round(mean_ms, 4),
                        "attributes": {"interval_s": INTERVAL_SECONDS, "agg": "mean"},
                    },
                    {
                        "source_event_id": str(uuid4()),
                        "event_ns": bucket_ns,
                        "metric_name": "orders_latency_p95_ms",
                        "metric_type": "gauge",
                        "unit": "ms",
                        "value": round(p95_ms, 4),
                        "attributes": {"interval_s": INTERVAL_SECONDS, "agg": "p95"},
                    },
                ]
            )
        ship("metrics", metrics_batch)


@asynccontextmanager
async def lifespan(_: FastAPI):
    ship(
        "deployments",
        [
            {
                "source_event_id": str(uuid4()),
                "event_ns": time.time_ns(),
                "version": APP_VERSION,
                "environment_name": "production",
                "commit_sha": COMMIT_SHA,
                "deployed_by": "ci-pipeline",
                "metadata": {"runtime": "python-fastapi", "interval_s": INTERVAL_SECONDS},
            }
        ],
    )
    t = threading.Thread(target=_flush_loop, daemon=True)
    t.start()
    try:
        yield
    finally:
        _stop_event.set()
        t.join(timeout=2)


app = FastAPI(title="Orders API (Monitored Service)", lifespan=lifespan)


@app.middleware("http")
async def telemetry_middleware(request: Request, call_next):
    # Exclude fault-control endpoint from workload request metrics
    if request.url.path.startswith("/control/"):
        return await call_next(request)

    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    request.state.trace_id = trace_id
    request.state.span_id = span_id
    start_ns = time.time_ns()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        end_ns = time.time_ns()
        duration_ms = (end_ns - start_ns) / 1_000_000.0
        is_error = status_code >= 500
        with _lock:
            global _req_count, _err_count
            _req_count += 1
            if is_error:
                _err_count += 1
            _latencies_ms.append(duration_ms)
        ship(
            "traces",
            [
                {
                    "source_event_id": str(uuid4()),
                    "trace_id": trace_id,
                    "span_id": span_id,
                    "name": f"{request.method} {request.url.path}",
                    "kind": "SERVER",
                    "status_code": "ERROR" if is_error else "OK",
                    "start_ns": start_ns,
                    "end_ns": end_ns,
                    "attributes": {
                        "http.method": request.method,
                        "http.route": request.url.path,
                        "http.status_code": status_code,
                        "peer.service": "checkout",
                    },
                }
            ],
        )


class DelayControl(BaseModel):
    delay_ms: int = Field(ge=0, le=5000)
    mode: str = Field(default="internal", pattern="^(internal|downstream)$")


@app.post("/control/delay")
def set_delay(body: DelayControl):
    global _injected_delay_ms, _delay_mode
    _injected_delay_ms = body.delay_ms
    _delay_mode = body.mode
    return {"delay_ms": _injected_delay_ms, "mode": _delay_mode}


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE_NAME, "version": APP_VERSION}


async def _downstream_authorize(trace_id: str, parent_span_id: str):
    c_start = time.time_ns()
    if _delay_mode == "downstream" and _injected_delay_ms > 0:
        await asyncio.sleep(_injected_delay_ms / 1000.0)
    else:
        await asyncio.sleep(0.002)
    c_end = time.time_ns()
    ship(
        "traces",
        [
            {
                "source_event_id": str(uuid4()),
                "trace_id": trace_id,
                "span_id": secrets.token_hex(8),
                "parent_span_id": parent_span_id,
                "name": "downstream.checkout.authorize",
                "kind": "CLIENT",
                "status_code": "OK",
                "start_ns": c_start,
                "end_ns": c_end,
                "attributes": {"peer.service": "checkout"},
            }
        ],
    )


@app.post("/orders")
async def create_order(request: Request, item: str = "telescope"):
    if _delay_mode == "internal" and _injected_delay_ms > 0:
        await asyncio.sleep(_injected_delay_ms / 1000.0)
    await _downstream_authorize(request.state.trace_id, request.state.span_id)
    return {"order_id": str(uuid4()), "item": item, "status": "accepted"}


@app.get("/simulate/error")
def simulate_error():
    raise HTTPException(status_code=500, detail="simulated downstream failure")
