# Testing strategy

[Phase 0 blueprint](BLUEPRINT.md)

## Test layers

| Layer | What it proves | Test environment |
|---|---|---|
| Unit | Validation, identity resolution, redaction, thresholds and authorization decisions | pytest |
| Integration | PostgreSQL constraints and row-level security, Redis pending deliveries and replay | Testcontainers with real stores |
| Protocol | Collector export, ingestion responses and authenticated reads | Pinned Collector and authenticated API clients |
| End to end | A real checkout log reaches the correct browser session | Demo and product stack in Docker Compose |

CI should run the first-demo sheet on an isolated volume set. Seed identities and inventory only. Produce telemetry through application activity.

### Evidence to retain

Record commit, image digests, hardware, sanitized producer UUID, trace ID when present, stream entry ID, worker commit/ack observation, DB result and HTTP/browser evidence. Persist the evidence outside operational logs with test-run scope and no credentials.

## First-demo pass/fail sheet

The Phase 1 run passed the checks below on a fresh local Compose stack. The [acceptance report](PHASE1.md) records the observed event and isolation results. Repeat the checks with `scripts/verify.sh`.

| Check | Action | Pass condition |
|---|---|---|
| Clean start | Bring up pinned stack with empty stores and provision A/B with separate users, projects, services and keys. | Both users authenticate. Each can list their own granted service. The monitored log table starts empty. |
| Real occurrence | Place an order, identify one qualifying checkout record by its source UUID and event time. Inspect redacted Collector export and Redis envelope. | Same UUID and service at both hops, with trusted A scope on the envelope and a confirmed OTLP response. |
| Durable view | Observe worker transaction, XACK and A's authenticated React fetch. Reload the page. | PostgreSQL count for the scoped UUID is one. Worker acknowledgement follows commit. API and rendered row match source time, service and sanitized body after reload. |
| Export replay | Re-export the captured record in another batch and concurrently using a rotated key for the same integration. Emit a second occurrence with identical text and a fresh UUID. | First UUID has one row, second has its own row. A conflicting payload using the first UUID leaves original intact and produces a restricted conflict record. |
| Worker recovery | Stop worker before commit, reclaim and retry. Repeat with a crash after commit and before XACK. | Each test UUID has exactly one row, pending entries drain, and the read API returns one item per UUID. |
| Second organization | Generate an independent event under B and read it with B's session. With B, request A's service URL using its exact source UUID, search B's own service for A's UUID, try A's cursor, then switch the browser from A to B. | B can read its control event. Foreign service gives 404 identical to unknown service, scoped search returns zero items, foreign cursor is rejected and browser shows no A data. No response bodies, counts or pagination metadata reveal A's event. |
| Database isolation | Alternate A/B reads on a reused DB connection under the application role. Omit scope, then attempt a mismatched scoped FK write in a test transaction. | A reads its event, B and missing context return zero A rows, invalid write fails. |
| Authentication and validation | Try missing/revoked key, a user token on intake, write key on read, reserved tenant claim, foreign service and a mixed valid/malformed batch. | Documented denial/status, no new entries or rows. Redaction canary is absent from persisted queues, logs, quarantine, DB and UI. |
| Store outage | Interrupt Redis during export, recover with its volume. Then pause PostgreSQL while worker processes a new event and restore it. | Receiver reports temporary failure for unconfirmed append, Collector retries, DB outage leaves work pending. After recovery each UUID appears once and backlog drains. |

## Gates after the first slice

Test metrics and traces for schema evolution and linking. Replay controlled service faults with independent ground truth. Validate grouped split integrity, parser freezing, class imbalance, forecast horizon leakage, artifact fallback and rollback. Check role changes during WebSocket subscriptions, tenant deletion/export, scoped model outputs and rate limits. Use k6 or Locust to measure sustainable intake, queue age, event-to-alert latency, API p50/p95/p99, inference cost, dropped events and recovery time. Publish methodology, workload mix, duration and hardware with results. Review section 10.4 target values only after collecting measurements.
