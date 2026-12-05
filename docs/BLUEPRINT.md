# SRE Intelligence engineering blueprint

**Phase 0 · Approved · 3 December 2026**

SRE Intelligence collects telemetry from applications and helps engineers investigate failures. The first milestone answers a narrower question: can an engineer place an order, find its checkout log in the dashboard, and prove that only authorized users can read it?

## How the first demo fits together

```mermaid
flowchart TD
    D["OpenTelemetry Demo checkout"] -->|"Emits one log with an occurrence ID"| C["OpenTelemetry Collector"]
    C -->|"Sends log with integration key"| I["FastAPI ingestion"]
    I -->|"Queues a sanitized, scoped event"| R["Redis Streams"]
    R -->|"Delivers pending event"| W["Processing worker"]
    W -->|"Commits one row per occurrence"| P[("PostgreSQL")]
    U["Engineer using React"] -->|"Requests logs with user session"| Q["FastAPI query API"]
    Q -->|"Reads within authorized service"| P
    Q -->|"Returns matching rows"| U
```

**Follow one order.** The checkout service gives its log an ID at creation. The Collector can resend that log with the same ID. The receiver uses the integration key to establish which organization and project own it. Once the worker commits the row, an engineer with access to that service can refresh React and see it.

**Prove the boundary.** Give a user in a second organization the exact service and event IDs. Verify they can read their own control event, then check that the API, database and browser reveal none of the first organization's event. The [demo checklist](TESTING.md#first-demo-passfail-sheet) defines the evidence for each check.

## How to read the design

| Question | Start here | Follow the detail |
|---|---|---|
| What will the product do, and when? | [Requirements and user roles](SRS.md) | [Phases, issues and exit criteria](ROADMAP.md) |
| Where does a log go, and who owns each step? | [Architecture and event sequence](ARCHITECTURE.md) | [API contract](API_REFERENCE.md) · [Database relationships](DATABASE_DESIGN.md) |
| How do we know the system is safe and recoverable? | [Trust boundaries and controls](SECURITY.md) | [Acceptance tests](TESTING.md) · [Deployment and recovery](DEPLOYMENT.md) |
| How will we evaluate the first anomaly detector? | [Experiment and split design](ML_DESIGN.md) | [Dataset acquisition and licensing](DATASETS.md) |

## What is settled

| Status | Meaning in these documents |
|---|---|
| Confirmed | The source design or Phase 0 brief requires it. This includes the selected stack, phased roadmap, tenant isolation and real telemetry. |
| Proposed | An engineering default for review. Examples include the occurrence UUID, protocol limits, schema details, split settings, issue sequence and run procedures. |
| Open | The owner must decide before the stage named below. |

The approved first milestone uses two seeded organizations and a checkout occurrence ID. The shipped Demo already supplies a transaction UUID on its payment-confirmation log.

## Open decisions

| When | Owner decision | Proposed starting point and consequence |
|---|---|---|
| Before collecting demo data | Approve retention and data fields? | Disposable local Demo data, seven days for PostgreSQL logs, 24 hours for acknowledged queue entries and seven days for quarantined entries. Review customer retention, residency and consent before external intake. |
| Before ML acquisition | Is the intended use private research, public distribution or commercial deployment? | Start with a private HDFS_v1 research run after rights review. Obtain clearance for each broader use or switch to controlled first-party data. |
| Before promotion or hosting | Who approves model error trade-offs and what compute/hosting budget is available? | CPU-first locally. Review false alarms and missed blocks with the operator before setting a promotion threshold. Approve spend, region and recovery objectives before hosted deployment. |

The [first-demo checklist](TESTING.md#first-demo-passfail-sheet) is the review gate for the first implementation milestone. The completed run is recorded in the [Phase 1 acceptance report](PHASE1.md).

[Original project design](../PROJECT_DESIGN.md)
