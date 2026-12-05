# System architecture and decision records

[Phase 0 blueprint](BLUEPRINT.md)

## Components in the first milestone

| Component | Responsibility | What leaves the boundary |
|---|---|---|
| Demo checkout and Collector | Assign a stable ID at the logging call. Filter and redact before disk spooling. Export over the OpenTelemetry Protocol (OTLP). | A batch of checkout records and a write-only integration credential. |
| FastAPI ingestion | Authenticate the integration, resolve its organization and project, check service access and validate the batch. | A sanitized event with server-resolved ownership for each accepted record. |
| Redis Streams | Buffer accepted events while independently restartable workers process them. | A delivery that stays pending until acknowledged. |
| Worker and PostgreSQL | Write using the scoped occurrence key. Commit the transaction before acknowledging the delivery. | One queryable row per occurrence, including after replay. |
| FastAPI query API and React | Authenticate the user, check service access and read scoped rows. | A permitted log row showing the ID, time, service and sanitized message. |

## When does the event become visible?

```mermaid
sequenceDiagram
   participant C as Collector
   participant I as Ingestion API
   participant R as Redis Streams
   participant W as Worker
   participant P as PostgreSQL
   participant Q as Query API
   participant U as React
   C->>I: Export batch with integration key
   I->>R: Append validated records with resolved scope
   R-->>I: Confirm appends
   I-->>C: HTTP 200 for queue acceptance
   W->>R: Read pending delivery
   R-->>W: Event and stream entry ID
   W->>P: Insert under scoped occurrence key
   P-->>W: Transaction committed
   W->>R: Acknowledge stream entry
   U->>Q: Request service logs with user session
   Q->>P: Read within authorized tenant and service
   P-->>Q: Matching persisted rows
   Q-->>U: Sanitized log list
```

The export response tells the Collector when it can retire its batch. The database commit determines when a reader can see the log. If the worker stops between commit and stream acknowledgement, another worker can reclaim the delivery. The database uniqueness constraint preserves one row. [Retry and conflict handling](API_REFERENCE.md#worker-recovery-and-deduplication)

## How intelligence joins the architecture

Phase 3 introduces offline training against versioned datasets. Inference workers consume normalized inputs and emit predictions through repositories. Each prediction identifies the model version and its supporting evidence. Later workers add metric forecasting, incident correlation and root-cause ranking. [ML experiment plan](ML_DESIGN.md) · [Phased delivery](ROADMAP.md)

## Architecture decisions

| ADR | Status | Choice, reason and consequence | Revisit when |
|---|---|---|---|
| 01 · Process boundaries | Confirmed | Modular event-driven monorepo with separate worker processes. Identity, integrations, ingest, telemetry queries, incident lifecycle and reporting are logical modules. Training stays outside FastAPI. Models receive features through workers. | Measured scaling or release independence warrants separate deployments. |
| 02 · Storage | Confirmed | Start with PostgreSQL and Redis Streams/cache. Instrument backlog, storage growth and historical query cost. TimescaleDB for metrics, ClickHouse for logs and Kafka for larger streaming workloads are later options. Tempo or Jaeger can serve trace exploration. | Benchmark and compare operational costs before migration. |
| 03 · User interface | Confirmed stack, proposed first read | React, TypeScript, Vite, Tailwind and component library, Apache ECharts for analytical views. The first page fetches persisted logs on load and refresh. Later authorized WebSockets signal updates. | Live dashboard workflows in Phase 6. |
| 04 · Delivery | Proposed | OTLP/HTTP protobuf, stable occurrence UUID, at-least-once stream delivery, unique database key and commit before acknowledgement. This tolerates an ambiguous export response and worker restart. Requires identity before the first retry boundary. | A new producer cannot supply stable IDs, or the queue durability requirement changes. |
| 05 · Trust | Proposed | Bind write keys to one integration and service allowlist. Scope reads by session, membership and grants. Enforce tenant keys and row-level security in PostgreSQL. | New integration types, service grants or export surfaces. |
| 06 · ML lifecycle | Confirmed | PyTorch and Hugging Face Transformers, Pandas/NumPy/Polars, MLflow tracking/registry and private S3-compatible artifacts. CPU serves baseline and initial inference. Use on-demand GPU for selected training runs. | Recorded resource profiles and approved budget. |
| 07 · Operations | Confirmed | Docker Compose locally, GitHub Actions for builds and tests, Prometheus and Grafana for platform observability. Render is a candidate hosted environment. | Cost, service constraints, regional and recovery requirements before deployment. |

Keep frontend, backend, workers, ml, telemetry, infrastructure, tests and docs as repository boundaries from section 13. Integrate the owned FastAPI application after the Demo. Keep service dependencies derived from traces and verify them against service metadata before using them in ranking.
