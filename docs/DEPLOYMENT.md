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
- **Source revision**: `728d7bac89b93037375bb848d02269a276e5cbf1` (clean-checkout RC build for Phase 5–8)
- **Container images**:
  - `sre-checkout-app:phase1` (`45c832264c02`, `sha256:45c832264c0266fb3f38140c5d6f5e9114edd754d245aa942e5213c7bf64b35d`)
  - `postgres:16.8-alpine` (`sha256:3b057e1c2c6dfee60a30950096f3fab33be141dbb0fdd7af3d477083de94166c`)
  - `redis:7.4.2-alpine` (`sha256:02419de7eddf55aa5bcf49efb74e88fa8d931b4d77c07eff8a6b2144472b6952`)
  - `otel/opentelemetry-collector-contrib:0.123.0` (`sha256:e39311df1f3d941923c00da79ac7ba6269124a870ee87e3c3ad24d60f8aee4d2`)
- **Loaded shadow models (`model_versions`)**:
  - `hdfs-log-sequence-transformer` v`1.0.0` (`artifact_sha256=481034aca47e81b661d21146ad9a1618db6a39093b68bc856980d64892024c98`, `SHADOW_UNVERIFIED_RUN_ID`)
  - `orders-api-metric-isolation-forest` v`1.0.0` (`artifact_sha256=b53b15c11c071fc84b63c946c4da1a67deae558925b90b2f29a5aaa2bb719733`, `SHADOW_VERIFIED`)
  - `orders-api-metric-gru-forecaster` v`1.0.0` (`artifact_sha256=ef34a2908e39ac0df273ecdcae9f938d263c7a596e52c674474eaf5eba303aad`, `SHADOW_VERIFIED`)

### Restore & reconciliation sequence (with external access closed)
1. Decrypt off-host backups (`openssl enc -d -aes-256-cbc -pbkdf2`) for the PostgreSQL dump, model artifacts (`.local/metrics_phase4_v2/`), independently recovered erasure ledger (`erasure_ledger.jsonl`), and independent deletion checkpoint (`erasure_checkpoint.json` holding `max_seq`, `ledger_digest`, and `updated_at`).
2. Start only backing stores on fresh volumes (`api` and `worker` stopped):
   `docker compose up -d --wait db redis`
3. Provision runtime roles (`sre_reader`, `sre_writer`) and restore PostgreSQL custom dump:
   `docker compose exec -T db pg_restore -U postgres -d sre --no-owner < backup.dump`
4. Reconcile the durable erasure ledger (`/app/.local/erasures/erasure_ledger.jsonl`) against DB and Redis streams before reopening, enforcing the recovery-point and completeness gate (`--backup-time`, `--ledger-checkpoint`, and `--checkpoint-file` / `--expected-seq` / `--expected-digest`). If the ledger is missing, tampered, predates `backup_time`, or is missing any accepted deletion (`max_seq < expected_seq` or digest mismatch), `reconcile_erasures` writes `{"allowed": false}` to `.reopen_gate.json` and exits with code `2`; both `api` (via FastAPI `lifespan`) and `worker` (via `run()`) check `.reopen_gate.json` at startup and refuse to start while blocked:
   `docker compose run --rm -e PG_ADMIN="$PG_ADMIN" worker python -m backend.reconcile_erasures --backup-time "$BACKUP_TIME" --checkpoint-file /app/.local/erasures/recovered_checkpoint.json`
5. Verify idempotency by running `python -m backend.reconcile_erasures` a second time (`deleted_rows: 0`, `scrubbed_stream_entries: 0`), inspect `checkout:quarantine` for zero retained payloads, then reopen `api` and `worker`:
   `docker compose up -d --wait api worker`

### Crash consistency between acceptance and durable recording
- Before `DELETE /api/v1/orgs/{org_id}` executes `purge_org_db` or returns `200`, `record_erasure(..., status="pending")` acquires an exclusive `flock`, appends a monotonically sequenced (`seq`), SHA-256 hash-chained (`prev_digest`, `entry_digest`) record to `erasure_ledger.jsonl`, calls `os.fsync`, atomically updates + `fsync`s `erasure_checkpoint.json` (`max_seq`, `ledger_digest`), and synchronously replicates **both** `erasure_ledger.jsonl` (first) and `erasure_checkpoint.json` (second) to `ERASURE_REPLICA_DIR` (off-host) **before returning**.
- Only after DB commit does `record_erasure(..., status="completed")` append, fsync, and replicate the checkpoint before the API returns HTTP `200`. Thus, by the time the deletion API returns `200`, the latest `(max_seq, ledger_digest)` is already durable off-host.
- A crash before `pending` fsync leaves the org intact and unacknowledged (`5xx`/connection error for client retry); a crash after `pending` fsync leaves the sequenced `pending` entry in the ledger for `reconcile_erasures` to finish. Any recovered ledger missing an accepted deletion fails the `(expected_seq, expected_digest)` hash-chain check even if its timestamp is newer than the database backup or paired with a matching older checkpoint.
- On fresh restore storage with no prior `.reopen_gate.json`, set `REQUIRE_RECONCILE_GATE=1` so `api` and `worker` refuse startup until `reconcile_erasures` succeeds.

### Scheduled encrypted backups (`backend/backup_scheduler.py`)
- Run `python -m backend.backup_scheduler --dest <off-host-dir> --interval-seconds 3600 --max-runs 0` with `BACKUP_KEY` and `BACKUP_SIGNING_KEY` injected out-of-band (never stored in the backup destination or `backup_manifest.json`).
- Each run writes `db.dump.enc` (`pg_dump -Fc` encrypted with AES-256-CBC PBKDF2), `models.tar.gz.enc`, `backup_manifest.json` (`backup_time`, `source_revision`, `key_id`, and `artifact_hashes`), and `backup_manifest.sig` (HMAC-SHA256 over `backup_manifest.json`), plus `latest.json`.
- Before decryption, `pg_restore`, archive extraction, or model deserialization, run `python -m backend.backup_scheduler --verify <backup-run-dir>` to authenticate the manifest signature and ciphertext hashes.

### Rehearsal evidence (`tests/test_phase8_rehearsal.py` & `tests/test_phase8_host_loss.py`)
- **Local-ledger rehearsal (`tests/test_phase8_rehearsal.py`)**: Two-tenant (`EraseTenant` + `KeepTenant`) backup, post-backup deletion + stale queued delivery, fresh-volume restore, pre-reopen reconciliation (`14` DB rows deleted, `1` stale stream entry scrubbed), idempotent second pass (`0`/`0`), and post-reopen verification (`EraseTenant` login `401`, report `404`, `KeepTenant` logs intact, restored model forecast `38.93029022216797 ms` verified). **Total restore-to-safe-reopen time**: `27.47 s`.
- **Host-loss rehearsal (`tests/test_phase8_host_loss.py`)**: Encrypted DB + model backups and independently recovered ledger on fresh storage without the original ledger mount, including an interrupted `"pending"` deletion (`CrashTenant`). Missing-ledger and stale-ledger gates both exited `2` (`api`/`worker` kept offline). Reconciliation removed `14` rows (`EraseTenant`, `completed`) and `12` rows (`CrashTenant`, `pending`) plus `1` stale stream entry; `KeepTenant` and restored GRU forecast (`38.93029022216797 ms`) verified. **Backup time**: `2026-12-05T17:24:10.618249+00:00`; **Ledger recovery point**: `2026-12-05T17:24:23.622933+00:00`; **Total restore-to-safe-reopen time**: `30.11 s`.

### Telemetry retention automation (`backend/retention_cleanup.py`)
- Run `python -m backend.retention_cleanup --interval-seconds 3600 --max-runs 0` (bounded per run via `--batch-size` and `--max-deletes`).
- **Cutoff timestamps & scope**:
  - **PostgreSQL stored logs (`log_events`)**: `7` days, defined by `event_ns <= (now - 7 days)` in nanoseconds.
  - **Acknowledged Redis stream entries (`checkout:logs:v1` and residual entries on other telemetry streams)**: `24` hours, defined by Redis stream entry ID millisecond timestamp `ms <= (now - 24 hours)`, restricted to entries `<= last-delivered-id` that are **not** in `XPENDING`. `METRICS_STREAM`, `TRACES_STREAM`, and `DEPLOYMENTS_STREAM` already `XACK`+`XDEL` on commit/quarantine in `worker.py`. Unread and pending stream entries are always preserved.
  - **Quarantine entries (`checkout:quarantine`)**: `7` days, defined by Redis stream entry ID millisecond timestamp `ms <= (now - 7 days)`.
  - **Excluded from telemetry cleanup**: `erasure_ledger.jsonl`, `erasure_checkpoint.json`, `ERASURE_REPLICA_DIR`, and `.reopen_gate.json` are never touched by retention cleanup.

### Backup expiration policy (separate from telemetry retention)
- **Undecided**: No fixed backup expiration/retention period (days/count) is defined yet (`docs/DATABASE_DESIGN.md` and `docs/DEPLOYMENT.md` leave final hosted retention/RPO/budget decisions open before external traffic). Automated telemetry retention (`backend/retention_cleanup.py`) does **not** expire or delete encrypted backups.

### Authenticated SMTP password-reset delivery (`backend/email_delivery.py`)
- Set `RESET_OUTBOX_ENABLED=0`, `PUBLIC_APP_URL=https://<public-host>`, `SMTP_HOST`, `SMTP_PORT` (`587` for `starttls` or `465` for `ssl`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, and `SMTP_TLS` via runtime secrets/environment (never in Git).
- **SMTP outage handling**: `POST /api/v1/auth/password-reset/request` returns the same `200` generic message for known, unknown, and SMTP-outage cases (preventing account enumeration). Operators see a sanitized warning (`Password reset email delivery failed: <ExceptionType>`) in `api` logs with zero tokens, URLs, recipients, or credentials logged. Once SMTP recovers, the user retries `POST /api/v1/auth/password-reset/request` to receive a fresh 15-minute single-use link.

### Clean-checkout Phase 8 verification results (`728d7bac89b93037375bb848d02269a276e5cbf1`)
- **Retention automation** (`.venv/bin/python tests/test_phase8_retention.py`): `PASSED` — Pass 1 deleted `3` PostgreSQL logs (`1` retained), `3` acknowledged `checkout:logs:v1` entries (`2` retained, `1` pending), `0` unread `telemetry:deployments:v1` entries (`1` retained), `2` `checkout:quarantine` entries (`1` retained); Pass 2 idempotent (`0` deleted); expired pending entry reclaimed & persisted after worker restart; erasure ledger/checkpoint untouched.
- **SMTP password-reset delivery** (`.venv/bin/python tests/test_phase8_reset_email.py`): `PASSED` — `RESET_OUTBOX_ENABLED=0` (`sre:test:reset_outbox` empty), identical `200` response for known/unknown emails, `2` SMTP deliveries captured via authenticated local capture, reset link built from `PUBLIC_APP_URL`, old password/pre-reset session/token reuse blocked, outage handled with sanitized operator log and zero secrets/tokens in `api` logs.
- **Collector disk-spool recovery** (`.venv/bin/python tests/test_phase8_collector_spool.py`): `PASSED` — `queue_size: 1000` batches on `/state` (`capacity_reached=false`, batch queue depth not directly exported; `peak_spool_bytes=163840`), `api` outage `14.343 s` with `collector` recreated mid-outage, drain time `10.779 s`; `logs` (`25`/`25`), `metrics` (`25`/`25`), and `traces` (`25`/`25`) all persisted with `0` missing and `0` duplicates.

### Release status
| Area | Status | Notes |
| --- | --- | --- |
| Staging verification | Verified | Clean-checkout RC `728d7bac89b93037375bb848d02269a276e5cbf1` (`sre-checkout-app:phase1` `sha256:45c832264c0266fb3f38140c5d6f5e9114edd754d245aa942e5213c7bf64b35d`) passed retention, SMTP reset, and Collector disk-spool rehearsals. |
| Real SMTP inbox delivery | Pending | Authenticated SMTP delivery verified against local capture; real inbox delivery awaits verified sender domain and provider credentials (`SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `PUBLIC_APP_URL`). |
| Backup expiration policy | Undecided | Telemetry TTLs (`7d` logs/quarantine, `24h` acked streams) are automated; encrypted backup/WAL expiration period remains undecided and excluded from telemetry cleanup. |
| Deployment to target host | Pending | Local RC built and verified in isolated staging only; external publishing and target-host deployment remain separate actions. |

### Outstanding deployment decisions
- **Backup expiration period**: Decide and implement off-host encrypted backup/WAL retention & expiration separately from telemetry TTLs.
- **External email delivery**: Pending sender domain verification and real SMTP provider credentials (`SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `PUBLIC_APP_URL`, `RESET_OUTBOX_ENABLED=0`).
- **Collector disk-spool recovery**: Benchmark Collector persistent queue drain under prolonged `api` downtime on target hosting.
