"""GitHub Status polling connector for SRE Intelligence."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
import signal
import ssl
import sys
import time
from uuid import NAMESPACE_URL, uuid5

import httpx

SUMMARY_URL = "https://www.githubstatus.com/api/v2/summary.json"
INCIDENTS_URL = "https://www.githubstatus.com/api/v2/incidents.json"

STATUS_SCORE = {
    "operational": 1.0,
    "degraded_performance": 0.5,
    "partial_outage": 0.25,
    "major_outage": 0.0,
    "under_maintenance": 0.5,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s github_status: %(message)s",
)
logger = logging.getLogger("github_status")


class PollerState:
    def __init__(self) -> None:
        self.running = True

    def stop(self, *_args: object) -> None:
        logger.info("Shutdown signal received; stopping cleanly.")
        self.running = False


def _to_valid_ns(iso_str: str | None) -> int:
    now_ns = time.time_ns()
    if not iso_str:
        return now_ns
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ns = int(dt.timestamp() * 1_000_000_000)
    except ValueError:
        return now_ns
    # Clamp older provider timestamps into the API's 24h ingestion window while keeping raw ISO in JSON body.
    min_ns = now_ns - 86000 * 1_000_000_000
    max_ns = now_ns + 250 * 1_000_000_000
    return max(min_ns, min(max_ns, ns))


def build_tls_context(ca_path: str | None) -> ssl.SSLContext | bool:
    if ca_path:
        return ssl.create_default_context(cafile=ca_path)
    return True


def _post_with_backoff(
    client: httpx.Client,
    url: str,
    api_key: str,
    payload: dict,
) -> bool:
    for attempt in range(4):
        resp = client.post(url, headers={"Authorization": f"Bearer {api_key}"}, json=payload)
        if resp.status_code == 200:
            return True
        if resp.status_code in (429, 503):
            retry_after = resp.headers.get("Retry-After")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2.0 ** (attempt + 1)
            logger.warning("Ingest HTTP %s on %s; sleeping %.1fs", resp.status_code, url, delay)
            time.sleep(delay)
            continue
        resp.raise_for_status()
    return False


def poll_once(
    ext_client: httpx.Client,
    ingest_client: httpx.Client,
    api_base: str,
    api_key: str,
    service_name: str,
    seen_keys: set[str],
    last_component_states: dict[str, str],
) -> tuple[int, int]:
    """Fetch GitHub summary & incidents and ingest new/changed external telemetry."""
    r_sum = ext_client.get(SUMMARY_URL)
    if r_sum.status_code in (429, 503):
        logger.warning("GitHub summary HTTP %s; skipping cycle", r_sum.status_code)
        return 0, 0
    r_sum.raise_for_status()
    summary = r_sum.json()

    r_inc = ext_client.get(INCIDENTS_URL)
    if r_inc.status_code in (429, 503):
        logger.warning("GitHub incidents HTTP %s; skipping cycle", r_inc.status_code)
        return 0, 0
    r_inc.raise_for_status()
    incidents_payload = r_inc.json()

    now_ns = time.time_ns()
    log_items: list[dict] = []
    metric_items: list[dict] = []

    overall = summary.get("status") or {}
    overall_ind = str(overall.get("indicator") or "unknown")
    overall_desc = str(overall.get("description") or "")
    summary_updated = str((summary.get("page") or {}).get("updated_at") or "")
    summary_key = f"summary:{overall_ind}:{summary_updated}"

    components = summary.get("components") or []
    comp_snapshot = []
    for comp in components:
        cname = str(comp.get("name") or "")
        cstatus = str(comp.get("status") or "unknown")
        cid = str(comp.get("id") or cname)
        if not cname or comp.get("group"):
            continue
        comp_snapshot.append({"id": cid, "name": cname, "status": cstatus, "updated_at": comp.get("updated_at")})
        prev = last_component_states.get(cid)
        if prev != cstatus:
            last_component_states[cid] = cstatus
            metric_items.append(
                {
                    "source_event_id": str(
                        uuid5(NAMESPACE_URL, f"github-comp:{cid}:{cstatus}:{comp.get('updated_at')}")
                    ),
                    "event_ns": now_ns,
                    "metric_name": "github_component_status",
                    "metric_type": "gauge",
                    "unit": "status_score",
                    "value": STATUS_SCORE.get(cstatus, 0.5),
                    "attributes": {
                        "provider": "github",
                        "origin": "external_provider",
                        "component": cname,
                        "status": cstatus,
                    },
                }
            )

    if summary_key not in seen_keys:
        seen_keys.add(summary_key)
        log_items.append(
            {
                "source_event_id": str(uuid5(NAMESPACE_URL, summary_key)),
                "event_ns": now_ns,
                "severity": "INFO" if overall_ind == "none" else "WARN",
                "trace_id": "",
                "body": json.dumps(
                    {
                        "source": "github_status_summary",
                        "provider": "github",
                        "origin": "external_provider",
                        "indicator": overall_ind,
                        "description": overall_desc,
                        "updated_at": summary_updated,
                        "components": comp_snapshot,
                    },
                    separators=(",", ":"),
                ),
            }
        )

    for inc in (incidents_payload.get("incidents") or [])[:25]:
        inc_id = str(inc.get("id") or "")
        status = str(inc.get("status") or "unknown")
        updated_at = str(inc.get("updated_at") or inc.get("created_at") or "")
        if not inc_id:
            continue
        dedup_key = f"github-inc:{inc_id}:{status}:{updated_at}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        updates = inc.get("incident_updates") or []
        latest_update = updates[0] if updates else {}
        sev = "INFO" if status in ("resolved", "postmortem") else (
            "ERROR" if inc.get("impact") in ("major", "critical") else "WARN"
        )
        log_items.append(
            {
                "source_event_id": str(uuid5(NAMESPACE_URL, dedup_key)),
                "event_ns": _to_valid_ns(updated_at),
                "severity": sev,
                "trace_id": "",
                "body": json.dumps(
                    {
                        "source": "github_status_incident",
                        "provider": "github",
                        "origin": "external_provider",
                        "incident_id": inc_id,
                        "name": str(inc.get("name") or "GitHub Status Incident"),
                        "status": status,
                        "impact": str(inc.get("impact") or "minor"),
                        "created_at": inc.get("created_at"),
                        "updated_at": updated_at,
                        "resolved_at": inc.get("resolved_at"),
                        "update_body": str(latest_update.get("body") or "")[:600],
                    },
                    separators=(",", ":"),
                ),
            }
        )

    ingested_logs = 0
    ingested_metrics = 0
    for i in range(0, len(log_items), 100):
        chunk = log_items[i : i + 100]
        if _post_with_backoff(
            ingest_client,
            f"{api_base.rstrip('/')}/api/v1/ingest/logs",
            api_key,
            {"service_name": service_name, "items": chunk},
        ):
            ingested_logs += len(chunk)

    for i in range(0, len(metric_items), 100):
        chunk = metric_items[i : i + 100]
        if _post_with_backoff(
            ingest_client,
            f"{api_base.rstrip('/')}/api/v1/ingest/metrics",
            api_key,
            {"service_name": service_name, "items": chunk},
        ):
            ingested_metrics += len(chunk)

    return ingested_logs, ingested_metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="GitHub Status polling connector")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    args = parser.parse_args()

    api_base = os.getenv("SRE_API_BASE", "https://localhost:18443")
    api_key = os.getenv("GITHUB_INGEST_KEY") or os.getenv("SRE_INGEST_KEY", "")
    if not api_key:
        logger.error("Missing GITHUB_INGEST_KEY environment variable.")
        return 2
    service_name = os.getenv("GITHUB_SERVICE_NAME", "github-status")
    poll_seconds = max(15.0, float(os.getenv("GITHUB_POLL_SECONDS", "60")))
    ca_path = os.getenv("SRE_TLS_CA") or None

    state = PollerState()
    signal.signal(signal.SIGINT, state.stop)
    signal.signal(signal.SIGTERM, state.stop)

    seen_keys: set[str] = set()
    last_component_states: dict[str, str] = {}
    verify_ctx = build_tls_context(ca_path)

    with (
        httpx.Client(timeout=15.0, headers={"User-Agent": "SRE-Intelligence-GitHubStatus/1.0"}) as ext_client,
        httpx.Client(verify=verify_ctx, timeout=15.0) as ingest_client,
    ):
        while state.running:
            try:
                logs_n, metrics_n = poll_once(
                    ext_client=ext_client,
                    ingest_client=ingest_client,
                    api_base=api_base,
                    api_key=api_key,
                    service_name=service_name,
                    seen_keys=seen_keys,
                    last_component_states=last_component_states,
                )
                logger.info("Sync complete: %d log events, %d component metric updates", logs_n, metrics_n)
            except (httpx.HTTPError, OSError) as exc:
                logger.warning("Poll cycle failed (%s); will retry next interval", type(exc).__name__)

            if args.once:
                break
            for _ in range(int(poll_seconds)):
                if not state.running:
                    break
                time.sleep(1)

    return 0


if __name__ == "__main__":
    sys.exit(main())
