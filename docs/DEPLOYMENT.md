# Deployment and infrastructure plan

[Phase 0 blueprint](BLUEPRINT.md)

## Local topology

Run the pinned OpenTelemetry Demo with its own dependencies, connected to the product by a private Collector route. Keep the product Redis and PostgreSQL independent of the monitored application's stores. Docker Compose runs the Collector, FastAPI, ingestion worker, PostgreSQL, Redis and Vite-built React app behind a same-origin TLS endpoint. Use local CA trust, non-root images, private service networks, named encrypted volumes and injected secrets. Provide CPU, memory and disk measurements from the first successful run.

## Bring-up sequence

Pin image digests and dependency locks. Start data stores, apply versioned migrations once with a migration role, provision test memberships, service grants and separate write keys, then start receiver, worker and UI. Wait for dependency readiness, start the Collector and trigger Demo checkout. Readiness checks reflect DB and Redis availability as required by each process. Liveness checks detect stalled processes without restart loops during a dependency outage.

## Durability budget

For the local slice use Redis AOF with fsync always on persistent storage and a bounded Collector persistent sending queue on encrypted storage. Redact and filter in the Collector before disk spooling, validate again at ingress. A single host can survive process restarts with intact volumes. Host/disk loss requires separate backups and a later availability design. Set queue capacity against measured disk; reject new input with backpressure before exhaustion. Count exporter retries and exhausted deliveries. Use a proposed 24-hour intake/replay age limit and bound exporter retries accordingly. Drain pending entries before cleanup. Retain deduplication tombstones across any permitted internal redrive after log expiry.

## Operate and recover

Emit accepted/rejected counts, queue length/age, pending deliveries, worker commits, duplicate/conflict counts, quarantine depth, request latency and last successful read. Scrub log context and keep event IDs out of metric labels. Prometheus scrapes platform metrics and Grafana shows intake versus commits and backlog. During PostgreSQL outage, preserve pending work and resume after readiness. During Redis restart, replay from persistent exporter queue. Investigate quarantined entries under restricted access and redrive with original identity. Back up PostgreSQL encrypted, restore to an isolated database, recheck tenant isolation and reconcile queue offsets/IDs before reconnecting workers.

## Delivery path

GitHub Actions should check locked builds, lint/type checks, migrations, unit/integration/security tests and Compose smoke tests before publishing versioned Docker images. Later deploy static frontend/CDN, containerized API and workers, managed PostgreSQL, private Redis and S3-compatible ML artifacts. Assess Render service limits and budget first. Keep training jobs independent, store checkpoints, record MLflow lineage and stop scheduled GPU capacity after training. Rehearse version-compatible rollbacks and restoration from backup. Set retention, recovery point/time objectives and a hosted resource budget before accepting external traffic.

## Phase 8 staging restore & erasure-reconciliation runbook

### Release candidate identity
- **Source revision**: `6243e23c280df741b4e0f124014b5ababaa3bc0e` (+ Phase 5–8 changes)
- **Container images**:
  - `sre-checkout-app:phase1` (`sha256:febfc4aa0db9f33fd4ece4465890b0b3ac5b4d2c28875617594f8387b22d1642` before Phase 8 rebuild; rebuilt for `erasure.py`)
  - `postgres:16.8-alpine` (`sha256:3b057e1c2c6dfee60a30950096f3fab33be141dbb0fdd7af3d477083de94166c`)
  - `redis:7.4.2-alpine` (`sha256:02419de7eddf55aa5bcf49efb74e88fa8d931b4d77c07eff8a6b2144472b6952`)
  - `otel/opentelemetry-collector-contrib:0.123.0` (`sha256:e39311df1f3d941923c00da79ac7ba6269124a870ee87e3c3ad24d60f8aee4d2`)
- **Loaded shadow models (`model_versions`)**:
  - `hdfs-log-sequence-transformer` v`1.0.0` (`artifact_sha256=481034aca47e81b661d21146ad9a1618db6a39093b68bc856980d64892024c98`, `SHADOW_UNVERIFIED_RUN_ID`)
  - `orders-api-metric-isolation-forest` v`1.0.0` (`artifact_sha256=b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733`, `SHADOW_VERIFIED`)
  - `orders-api-metric-gru-forecaster` v`1.0.0` (`artifact_sha256=ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad`, `SHADOW_VERIFIED`)

### Restore & reconciliation sequence (with external access closed)
1. Start only backing stores on fresh volumes (`api` and `worker` stopped):
   `docker compose up -d --wait db redis`
2. Provision runtime roles (`sre_reader`, `sre_writer`) and restore PostgreSQL custom dump:
   `docker compose exec -T db pg_restore -U postgres -d sre --no-owner < backup.dump`
3. Reconcile the durable erasure ledger (`/app/.local/erasures/erasure_ledger.jsonl`) against DB and Redis streams before reopening:
   `docker compose run --rm -e PG_ADMIN="$PG_ADMIN" worker python -m backend.reconcile_erasures`
4. Verify idempotency by running `python -m backend.reconcile_erasures` a second time (`deleted_rows: 0`, `scrubbed_stream_entries: 0`), inspect `checkout:quarantine` for zero retained payloads, then reopen `api` and `worker`:
   `docker compose up -d --wait api worker`

### Rehearsal evidence (`tests/test_phase8_rehearsal.py`)
- Executed two-tenant (`EraseTenant` + `KeepTenant`) backup, post-backup deletion + stale queued delivery, fresh-volume restore, pre-reopen reconciliation (`14` DB rows deleted, `1` stale stream entry scrubbed), idempotent second pass (`0`/`0`), and post-reopen verification (`EraseTenant` login `401`, report `404`, `KeepTenant` logs intact, restored model forecast `38.93029022216797 ms` verified).
- **Total restore-to-safe-reopen time**: `27.47 s`.

### Outstanding deployment decisions
- **Automated retention jobs**: Implement scheduled TTL purges (7-day PostgreSQL logs, 24h acknowledged Redis entries, 7-day quarantine trim).
- **Encrypted backup scheduling**: Configure automated encrypted `pg_dump`/WAL archiving and off-host model artifact replication.
- **Reset-email delivery**: Replace the local `RESET_OUTBOX_ENABLED` Redis outbox with an authenticated SMTP/email provider (keeping `RESET_OUTBOX_ENABLED=0` in production).
- **Collector disk-spool recovery**: Benchmark and document Collector persistent queue drain during prolonged `api` downtime on target hosting.
