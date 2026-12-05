# Software requirements specification

[Phase 0 blueprint](BLUEPRINT.md)

The product connects to instrumented services and helps operators investigate degradation. 

## Who uses the product?

| Role | Scope of work |
|---|---|
| Organization admin | Manage members, integrations and settings. |
| SRE or DevOps engineer | Monitor authorized projects and investigate incidents. |
| Developer | Investigate assigned services. |
| Viewer | Read permitted dashboards. |

Model promotion requires a separately granted ML administrator permission.

## Product capabilities and acceptance

| Confirmed capability | Acceptance evidence at release | Phase |
|---|---|---|
| FR-01 Accounts | Register, log in, refresh, revoke, reset credentials, create an organization, manage membership and scoped keys. Exercise allowed and denied actions for each role. | 1 minimum identity, 6 full workflows, 7 audit |
| FR-02 Integrations | Register project, environment and services, issue and rotate Collector credentials, verify first arrival. Exercise Demo, then owned FastAPI service, then external integrations. | 1–2, 6 |
| FR-03 Telemetry | Validate, redact, normalize, persist and query structured logs, metrics, traces and deployment markers. Navigate from service to distributed request path. | 1 log slice, 2 expansion |
| FR-04 Intelligence | Identify unusual event sequences and metric windows, forecast with intervals, group related anomalies and rank causes. Each result links evidence, model version, uncertainty and time. Evaluate on held-out cases. | 3–5 |
| FR-05 Incidents | Open, group, assign severity and owner, annotate, resolve and close an incident. Retain ordered timeline, evidence and engineer feedback. | 5–6 |
| FR-06 Reports | Produce service health, incident timeline, prediction, anomaly trend and performance reports from authorized records. Verify drill-down against original evidence. | 5–6 |

## User experience

Login and onboarding lead to project/environment selection. Dashboard, service explorer/details, live logs, metrics, traces and topology support time ranges, filters and keyboard navigation. Anomaly, incident, root-cause, prediction and model pages expose evidence and measured versus predicted values. Integrations, reports and settings respect permissions. Verify responsive layout, accessible severity labels and live updates in Phase 6.

## Quality requirements

Tenant and project isolation applies at every read, write, subscription, export and model boundary. Protect transit, secrets and stored data. Scale API and restartable workers independently. Verify idempotence, queue recovery, health checks, backups, versioned APIs, reproducible builds and platform telemetry. Benchmark ingestion, inference and UI latency on recorded hardware. Section 10.4 figures are candidate release targets. Measured capacity, availability and model quality remain open.

## Engineering rules

Display actual observations and model outputs. Label controlled experiments. Deliver meaningful custom-trained and fine-tuned models. Present probable causes as hypotheses with supporting evidence. Authenticate, authorize, validate and protect secrets from the first slice. Release requires tests, evaluation, monitoring and recovery evidence.

## Scope boundary

Autonomous remediation, large-language-model training from scratch, automated promotion, multi-region infrastructure, Kubernetes-wide orchestration and a plugin marketplace are deferred. The first demo ends at an authenticated log row. Scores and incident workflows enter once their evidence exists.
