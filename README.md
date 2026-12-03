# SRE Intelligence · checkout log milestone

Place an order in the OpenTelemetry Demo, then sign in to the React view to find its checkout log. The ingestion key selects the organization and project. The user session determines which service logs the browser can read.

## Run locally

Prerequisites are Linux, Docker with Compose v2 or newer, Python 3.12 with uv, Node 20 with npm, and OpenSSL. Browser verification uses Google Chrome, or a Chromium executable supplied through `CHROME_BIN`. From the repository root:

```sh
scripts/setup.sh
docker compose up -d --wait
.venv/bin/python scripts/order.py
```

Open **https://localhost:18443**. The local HTTPS certificate is in `.local/cert.pem`. Sign in as `operator-a@sre.local` with the generated `A_PASSWORD` from the private root `.env` file and refresh the log list. Organization B uses `operator-b@sre.local` and `B_PASSWORD`. The live Collector uses A's integration key, so B starts with an empty view. Existing data and credentials survive `docker compose stop` and `docker compose up -d`.

## Follow the occurrence

| Hop | Observation |
|---|---|
| Demo | The order command adds one telescope to a cart, calls the pinned checkout gRPC service and prints the completed order ID. The payment service generates a separate transaction UUID. Checkout includes that UUID in one confirmation log per successful payment. |
| Collector | The filelog receiver reads checkout's JSON output, extracts the confirmation UUID as `sre.event_id`, preserves its original timestamp and exports the sanitized message over OTLP/HTTP protobuf with TLS. |
| FastAPI → Redis | The receiver resolves the write credential, validates the whole batch and appends scoped envelopes to `checkout:logs:v1`. An OTLP success means Redis accepted the batch. |
| Worker → PostgreSQL | The worker inserts under a unique organization/project/integration/occurrence key and commits before XACK. Its logs record the occurrence and Redis entry IDs for both steps. |
| React | The browser logs in, fetches its assigned service and reads persisted logs. The API rechecks grants, sets transaction-local database scope and uses PostgreSQL row-level security. The view displays UTC time, severity, sanitized message and occurrence UUID. |

Use `docker compose logs worker` to correlate the UUID shown in React with a stream entry. The Demo's cart, checkout and related upstream services run as pinned containers. The API, worker and PostgreSQL roles are separate. The minimal UI uses React, TypeScript and Vite with local CSS.

## Repeat the acceptance run

```sh
scripts/verify.sh
```

The verifier creates a fresh Compose project and volumes, with its own checkout and browser ports. It checks both organizations, exercises duplicates, interrupts the worker and restarts the test stores. PostgreSQL and Redis have no host-published ports. The test harness checks the development certificate on API requests and allows it in the isolated headless browser. Redacted results are written to `.local/verification.json` on success. The verifier removes the temporary containers and volumes at exit.

[Phase 1 acceptance evidence](docs/PHASE1.md) · [Architecture](docs/ARCHITECTURE.md) · [API design](docs/API_REFERENCE.md)

The upstream Demo protocol and product catalog are from the OpenTelemetry Demo 2.0.2 release. [Source and license](https://github.com/open-telemetry/opentelemetry-demo/tree/2.0.2)
