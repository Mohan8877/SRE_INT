# SRE Intelligence

Multi-tenant observability, latency forecasting, and evidence-backed incident investigation for live services.

![SRE Intelligence landing page](docs/images/landing-desktop.png)

## Navigation

- [Overview & Who Uses It](#overview--who-uses-it)
- [Practical Walkthrough](#practical-walkthrough)
- [Architecture & Tech Stack](#architecture--tech-stack)
- [Sidebar Features, Roles & Tenant Isolation](#sidebar-features-roles--tenant-isolation)
- [ML Models & Shadow Scoring](#ml-models--shadow-scoring)
- [Local Setup & First Source](#local-setup--first-source)
- [Hosted Deployment Guide](#hosted-deployment-guide)
- [Repository Map, Tests & Troubleshooting](#repository-map-tests--troubleshooting)
- [Release Status](#release-status)

---

## Overview & Who Uses It

**SRE Intelligence** connects OpenTelemetry telemetry, external status feeds, and custom HTTP events into a single scoped console where engineers can:
- Track service health, logs, metrics, parent/child trace waterfalls, and deployment markers per organization, project, and service.
- Forecast next-interval latency (`GRUForecaster` + 90% empirical prediction intervals) and request volume (`Persistence`) on compatible `orders-api` telemetry.
- Investigate incidents with ranked root-cause hypotheses, uncertainty labels, operator feedback, immutable archived snapshots, and downloadable PDF reports.

**Primary users:**
- **Organization Admins (`org_admin`)**: Create projects, configure ingestion quotas, manage members/roles, grant service access, and rotate/revoke integration keys.
- **SRE / DevOps Engineers (`sre_engineer`)**: Register services, issue/rotate integration keys, review forecasts, assess incidents, and archive/export reports.
- **Developers (`developer`)**: Inspect logs, metrics, traces, deployments, and incidents for granted services.
- **Viewers (`viewer`)**: Read-only access to permitted telemetry, forecasts, incidents, and archived reports.

---

## Practical Walkthrough

1. **Connect a source**: Open **Onboarding & Settings → Connect a source**, select or create a project, choose or register a service (e.g. `orders-api` or `github-status`), pick a connection method, and click **Generate integration key**. Store the key privately (it is shown once).
2. **Find its first persisted event**: Start your connector or post a JSON event to `/api/v1/ingest/logs` or `/api/v1/ingest/metrics`. In Step 4 (**Verify the connection**), click **Check connection** until status changes from `Waiting for first event` to `Receiving data`, then click **View logs** (or **View metrics**).
3. **Inspect service health**: Open **Health** (or **Home**) to view 15-minute log/metric/span counts, error counts, quota usage, Redis queue backlog, and integration heartbeats.
4. **Investigate an incident** *(requires compatible instrumented service telemetry, such as `orders-api`)*: Open **Incidents**, select an incident to review the leading hypothesis, heuristic score, uncertainty notes, and supporting trace link, then click through to **Traces** for the parent/child span waterfall.
5. **Download a report**: In **Incidents**, record an assessment/outcome if needed, archive an immutable snapshot, and click **Download PDF** (`GET /api/v1/reports/{report_id}/download/pdf`) or download the redacted JSON snapshot.

> **Compatibility note:** Live latency forecasting (`orders_requests_per_interval`, `orders_latency_mean_ms`, `orders_latency_p95_ms`) and `orders-api` metric anomaly detection are trained for compatible `orders-api` telemetry. External connectors (such as `scripts/connectors/github_status.py`) are ingested and visualized in **Logs**, **Metrics**, and **External Feeds**, and marked `unscored_unsupported` by incompatible ML models.

---

## Architecture & Tech Stack

```mermaid
flowchart LR
  App["Instrumented App / OTel Demo"] -->|"OTLP/HTTP (TLS)"| Collector["OTel Collector"]
  Ext["GitHub Status Connector / Direct HTTP"] -->|"HTTPS JSON + Bearer Key"| API["FastAPI API (:8443)"]
  Collector -->|"OTLP/HTTP + A_KEY"| API
  API -->|"Validate + Quota + XADD"| Redis[("Redis Streams (AOF)")]
  Redis -->|"XREADGROUP"| Worker["Python Worker + Shadow ML"]
  Worker -->|"Commit + XACK + RLS"| PG[("PostgreSQL 16 (RLS)")]
  PG -->|"Scoped Queries"| API
  API -->|"HTTPS + Same-Origin Cookie"| UI["React 18 + Vite + TypeScript"]
```

| Component | Technology | Responsibility |
| :--- | :--- | :--- |
| **Frontend** | React 18, TypeScript, Vite | Landing page, split auth, scoped console, SVG forecast/waterfall charts, Onboarding & Settings |
| **API** | FastAPI, Uvicorn (TLS) | Auth (`JWT` + `HttpOnly` strict cookie refresh), RBAC, ingestion endpoints, PDF report export (`ReportLab`), static `frontend/dist` |
| **Queue** | Redis 7.4 (AOF `appendfsync always`) | Durable telemetry streams (`checkout:logs:v1`, metrics, traces, deployments), per-project rate-limit counters, quarantine stream |
| **Worker** | Python 3.12, PyTorch (CPU), scikit-learn, Drain3 | Stream consumer, idempotent PostgreSQL persistence, integration heartbeats, shadow ML scoring & forecasting |
| **Database** | PostgreSQL 16.8 | Row-Level Security (`RLS`) tenant isolation, separate `sre_reader` / `sre_writer` roles, immutable archived incident reports |
| **Collector** | OpenTelemetry Collector Contrib `0.123.0` | Tails Demo checkout logs and receives OTLP traces/metrics, exports to FastAPI with persistent disk spool (`/state`) |

---

## Sidebar Features, Roles & Tenant Isolation

- **Sidebar routes**: **Home**, **Forecasts**, **Incidents**, **Logs**, **Metrics**, **Traces**, **Deployments**, **Health**, **External Feeds**, **About & How to use**, and **Onboarding & Settings**.
- **Tenant & project isolation**: Every query enforces organization membership, project/service `grants`, transaction-local database `scope()`, and PostgreSQL Row-Level Security (`RLS`). Cross-organization requests return HTTP `404` to avoid resource enumeration.
- **RBAC summary**:
  - `org_admin`: Full project/quota/member/grant/service/integration management and report archiving.
  - `sre_engineer`: Register services, issue/rotate/revoke integration keys, assess/archive incidents; receives `403` on org-admin settings & member APIs.
  - `developer`: Read telemetry and traces for granted services only; receives `403` on service/settings mutations.
  - `viewer`: Read-only access to granted services and archived reports; receives `403` on all mutations.

---

## ML Models & Shadow Scoring

All ML models run in **shadow mode** inside `worker` without blocking ingestion.

| Model | Supported Input | Output | Measured Evaluation | Report |
| :--- | :--- | :--- | :--- | :--- |
| **HDFS Causal Transformer** (`Drain3` + `CausalLogTransformer`) | HDFS-style block log sequences (`17`-template vocab) | Sequence anomaly score (`len_norm >= 6.787371943987393`) | Validation PR-AUC **0.997440**, F1 **0.990807**, CPU p95 **2.0649 ms/block** | [HDFS Experiment Report](docs/HDFS_EXPERIMENT_REPORT.md) |
| **Compact Isolation Forest (3d)** (`StandardScaler` + `IsolationForest`) | `orders-api` 2s buckets (`requests`, `latency_mean_ms`, `latency_p95_ms`), `W=5` | Metric anomaly score (`>= 0.7051`) | Validation PR-AUC **0.8874** / F1 **0.9032**; held-out test PR-AUC **0.8147** (`W=5`) | [Phase 4 Metric Report](docs/PHASE4_METRIC_REPORT.md) |
| **GRU Forecaster + Persistence** | `orders-api` 5 consecutive 2s buckets (`W=5`, no gaps) | Next-bucket `latency_mean_ms` + 90% empirical PI; `request_count` persistence | Validation MAE **17.975** / RMSE **21.945**, 90% PI coverage **0.9375** | [Phase 4 Metric Report](docs/PHASE4_METRIC_REPORT.md) |

> **Important distinction:** Evaluation metrics above are measured from held-out offline evaluations (`docs/HDFS_EXPERIMENT_REPORT.md`, `docs/PHASE4_METRIC_REPORT.md`). Live worker tests verify **inference parity** against saved reference outputs (e.g. `38.9303 ms`, `PI=[9.8406, 96.6839]`).  
> **When private model artifacts are absent:** Private weights/datasets live in `.local/hdfs/` and `.local/metrics_phase4_v2/` (excluded from Git). If those mounts are missing on a clean host, `log_intelligence.py` records `unscored_no_model` and `metric_intelligence.py` disables metric shadow scoring cleanly without crashing ingestion or the UI.

---

## Local Setup & First Source

### Prerequisites
- Linux, Docker with Compose v2+
- Python 3.12 with `uv`
- Node 20+ with `npm`
- OpenSSL (for generating local self-signed TLS certs)
- Google Chrome / Chromium (only for Playwright browser tests)

### 1. Configure, Build, and Start
```sh
scripts/setup.sh
docker compose up -d --wait
```
`scripts/setup.sh` generates strong random secrets in your local `.env` (never committed), creates local TLS certs in `.local/cert.pem` and `.local/key.pem`, installs test dependencies into `.venv/`, builds `frontend/dist/` from `package-lock.json`, and builds the `sre-checkout-app:phase1` image.

### 2. Open the App & Sign In
- Open **[https://localhost:18443](https://sre-intelligence.duckdns.org/)** (trust or accept `.local/cert.pem`).
- Default seeded accounts (passwords generated into `.env` by `scripts/configure.py`):
  - Org A admin: `operator-a@sre.local` (`A_PASSWORD` in `.env`)
  - Org B admin: `operator-b@sre.local` (`B_PASSWORD` in `.env`)
- Or click **Create account** on the landing page to register a new organization.

### 3. Connect Your First Real Source
- **Option A — Built-in OpenTelemetry Demo order**:
  ```sh
  .venv/bin/python scripts/order.py
  ```
  Wait a few seconds, then open **Logs** in Org A to see the persisted checkout confirmation event.
- **Option B — Shipped GitHub Status Connector** (`scripts/connectors/github_status.py`):
  In **Onboarding & Settings → Connect a source**, register a service (e.g. `github-status`), click **Generate integration key**, and run:
  ```sh
  GITHUB_INGEST_KEY="<YOUR_INTEGRATION_KEY>" \
  GITHUB_SERVICE_NAME="github-status" \
  SRE_API_BASE="https://localhost:18443" \
  SRE_TLS_CA=".local/cert.pem" \
  .venv/bin/python scripts/connectors/github_status.py --once
  ```
  Return to Step 4 (**Verify the connection**), click **Check connection**, confirm status changes to `Receiving data`, and click **View logs** (or open **External Feeds**).

*(Note: No Wikimedia or website-probe connector is shipped in this checkout; only the OpenTelemetry Collector, `scripts/connectors/github_status.py`, and direct `/api/v1/ingest/*` HTTP ingestion are shipped.)*

---

## Hosted Deployment Guide

### Runtime & Origin Configuration
- **`UI_ORIGIN` and `PUBLIC_APP_URL`**: Set both to your exact public HTTPS origin (e.g. `https://sre.example.com`). `api` enforces `Origin == UI_ORIGIN` on `/api/v1/auth/refresh` and uses `PUBLIC_APP_URL` to build password-reset links.
- **Reverse Proxy**: Terminate public TLS at your reverse proxy (Nginx/Caddy/ALB) and forward HTTPS/HTTP traffic to `api` (`127.0.0.1:${UI_PORT:-18443}:8443`). Keep `db`, `redis`, `worker`, and `collector` private with no public ports.
- **HTTPS & Cookies**: Auth refresh cookies use `secure=True, samesite="strict"`, so the browser must access the app over HTTPS on the same origin configured in `UI_ORIGIN`.
- **Writable Directories & Ownership**: `api` and `worker` run as `${LOCAL_UID:-1000}:${LOCAL_GID:-1000}` (and container user `65532` fallback). Ensure mounted host directories for `.local/erasures`, `.local/erasure-replica`, and `.local/collector-live` are writable by that UID/GID.
- **Model Artifacts**: Mount `.local/hdfs` and `.local/metrics_phase4_v2` read-only into `worker` if shadow ML scoring is desired; otherwise `worker` runs safely with shadow scoring disabled.
- **Optional Demo Services**: In `compose.yaml`, `checkout`, `cart`, `cart-store`, `currency`, `email`, `payment`, `product-catalog`, `quote`, `shipping`, `flagd`, and `owned-app` (profile `phase2`) are demo/testing workloads. For production hosting, run only `db`, `redis`, `seed` (first-time bootstrap), `api`, `worker`, and optionally `collector`.

- Detailed guide: **[AWS EC2 Deployment Guide (`docs/AWS.md`)](docs/AWS.md)** (`compose.aws.yaml`, `deploy/aws/upload.sh`, `deploy/aws/install.sh`, `deploy/aws/Caddyfile`, `.env.production.example`).

<details>
<summary>Actionable hosted deployment sequence & required secrets</summary>

1. **Supply host secrets** in a server-local `.env` (never commit):
   - `PG_ADMIN`, `PG_READER`, `PG_WRITER`, `REDIS_PASS`, `SIGNING_KEY`
   - `A_PASSWORD`, `B_PASSWORD`, `A_KEY`, `B_KEY` (or disable/rotate seeded demo accounts after bootstrap)
   - `UI_ORIGIN=https://your-domain.example` and `PUBLIC_APP_URL=https://your-domain.example`
   - `RESET_OUTBOX_ENABLED=0` and real SMTP credentials (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS`) for password resets.
2. **Build frontend & image** on a clean checkout:
   ```sh
   (cd frontend && npm ci --no-audit --no-fund && npm run build)
   docker compose build api
   ```
   *(Note: `.dockerignore` excludes everything except `backend/` and `frontend/dist/`, so `npm run build` must run before `docker compose build`.)*
3. **Start core production services**:
   ```sh
   docker compose up -d --wait db redis api worker
   ```
4. **Configure reverse proxy** to forward `https://your-domain.example` → `https://127.0.0.1:18443` (or terminate TLS at proxy and update `api` command if running plain HTTP behind trusted proxy).
5. **Run continuously scheduled connectors** (optional, e.g. `scripts/connectors/github_status.py` under `systemd` without `--once`, passing `GITHUB_INGEST_KEY` via an environment file).

</details>

---

## Repository Map, Tests & Troubleshooting

<details>
<summary>Repository map & detailed documentation links</summary>

- `backend/` — FastAPI app (`api.py`), Redis/PostgreSQL worker (`worker.py`), schema (`schema.sql`), seeding (`seed.py`), shadow ML (`log_intelligence.py`, `metric_intelligence.py`, `incident_intelligence.py`), PDF export (`pdf_report.py`), backup/retention/erasure (`backup_scheduler.py`, `retention_cleanup.py`, `erasure.py`, `reconcile_erasures.py`)
- `frontend/` — React + TypeScript + Vite console (`src/pages/`, `src/components/`, `src/console-theme.css`)
- `ml/` — Model definitions, preflight, and offline evaluation scripts (`transformer.py`, `baseline.py`, `phase4_evaluate.py`)
- `scripts/` — Local setup (`setup.sh`, `configure.py`), demo order trigger (`order.py`), acceptance runner (`verify.sh`), external connector (`connectors/github_status.py`)
- `telemetry/` — OTel Collector config (`collector.yaml`), demo catalog/flags, `owned-service` demo app
- `tests/` — Phase 1–9 API, RBAC, forecast, incident, PDF, rehearsal, and Playwright suites
- Detailed docs: [Architecture](docs/ARCHITECTURE.md) · [API Reference](docs/API_REFERENCE.md) · [Database Design](docs/DATABASE_DESIGN.md) · [Deployment & Restore Runbook](docs/DEPLOYMENT.md) · [Security](docs/SECURITY.md) · [Testing](docs/TESTING.md)

</details>

<details>
<summary>Test commands & common troubleshooting</summary>

### Run Tests
```sh
# Full Phase 1 isolated acceptance run
scripts/verify.sh

# Phase 6–9 API, RBAC, Forecast, Incident Center, PDF, and External Connector suites
.venv/bin/python tests/test_phase6_issue61.py
.venv/bin/python tests/test_phase6_issue62.py
.venv/bin/python tests/test_phase6_forecast.py
.venv/bin/python tests/test_phase6_incident_center.py
.venv/bin/python tests/test_phase8_pdf_and_flows.py
.venv/bin/python tests/test_phase9_external_connectors.py
```

### Troubleshooting
- **Accepted events (`202`) do not appear in UI**: Check `docker compose ps` and `docker compose logs worker`. If `worker` is stopped or blocked by `.reopen_gate.json`, events stay in Redis Streams until `worker` is healthy.
- **Empty forecast chart / warm-up message**: Latency forecasts require **5 consecutive, complete 2-second buckets without gaps** for an `orders-api`-compatible service (`orders_requests_per_interval`, `orders_latency_mean_ms`, `orders_latency_p95_ms`), plus mounted artifacts in `.local/metrics_phase4_v2/`.
- **Session refresh returns `403` after hosting**: `UI_ORIGIN` in `compose.yaml` / `.env` does not match the browser's `Origin` header (`https://your-domain.example`). Update `UI_ORIGIN` and `PUBLIC_APP_URL` and recreate `api`.

</details>

---

## Release Status

| Area | Status | Notes |
| :--- | :--- | :--- |
| **Current local revision** | Verified locally | Frontend locked build (`npm ci && npm run build`), Docker image build (`sre-checkout-app:phase1`), Onboarding & Settings redesign, and Phase 6–9 suites run against `https://localhost:18443`. |
| **Historical staging evidence** | Recorded | Phase 8 retention, SMTP local-capture reset, Collector disk-spool, and backup/restore rehearsals recorded in [DEPLOYMENT.md](docs/DEPLOYMENT.md). |
| **Real hosted deployment** | Pending | Not deployed to a live public host yet; requires public DNS/TLS, `UI_ORIGIN`/`PUBLIC_APP_URL`, real SMTP credentials, and production backup expiration policy. |
