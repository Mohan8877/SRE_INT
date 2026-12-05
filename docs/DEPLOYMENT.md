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
