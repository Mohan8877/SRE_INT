# Milestones and GitHub issue plan

[Phase 0 blueprint](BLUEPRINT.md)

**Phase 0 is approved. The Phase 1 checkout milestone passed its acceptance run.** See the [implementation evidence](PHASE1.md). Phases 2–8 are planned. IDs are local references for future GitHub issues. The source's 24-week target is provisional. Week allocations below are proposed. P1 delivers the minimum authenticated log path across layers. P2 generalizes that path. P6 completes the user workflows.

## Phase sequence and exit criteria

| Milestone | Proposed weeks | Exit gate |
|---|---|---|
| P0 · Blueprint | Before implementation | Owner reviews section 18 documents and resolves slice decisions. |
| P1 · Product foundation | 1–3 | Reproducible skeleton passes every first-demo check. |
| P2 · Telemetry infrastructure | 4–6 | Demo and owned FastAPI service expose queryable, scoped logs, metrics and traces. |
| P3 · Log intelligence | 7–10 | Licensed corpus, repeatable baseline, custom model and fine-tuning evaluations. |
| P4 · Metric intelligence | 11–13 | Live anomaly detection and validated forecasts with intervals. |
| P5 · Incident intelligence | 14–16 | Correlated incidents, dependency evidence and ranked hypotheses evaluated on controlled incidents. |
| P6 · Complete frontend/backend | 17–19 | Authenticated users complete onboarding, investigation and reporting workflows. |
| P7 · Security and reliability | 20–22 | Security, load, recovery and isolation evidence reviewed. |
| P8 · Production deployment | 23–24 | Reproducible release, monitoring, registry, backup restore and end-to-end verification. |

## Issue dependencies and acceptance artifacts

| Issue | Depends on | Work and acceptance artifact |
|---|---|---|
| 1.1 Reproduce Demo checkout | P0 approval | Pin Demo and Collector, observe one real checkout log, capture sanitized fields, preserve producer UUID on repeat export. |
| 1.2 Provision local stores and identity | P0 approval | Compose networks, secrets, RLS, unique keys and migration. Seed A/B memberships, projects, allowed services, login and scoped ingestion keys. Prove rollback/upgrade on disposable DB. |
| 1.3 Accept OTLP logs | 1.1–1.2 | Implement receiver and Collector export profile. Capture OTLP success after append plus invalid-key, malformed batch and unavailable-queue results. |
| 1.4 Persist stream deliveries | 1.3 | Implement consumer group, reclaim, conflict audit, commit and ack. Demonstrate concurrent duplicate and crash recovery with DB counts. |
| 1.5 Read a service log in React | 1.2, 1.4 | Implement scoped list/search and accessible table with loading, error and empty states. Show source UUID and matching time/body. |
| 1.6 Verify slice end to end | 1.1–1.5 | Execute and archive signed-off first-demo sheet with redacted evidence. |
| 2.1 Expand signals | 1.6 | Add metric/span schemas, deployment markers, trace linking and history query tests. |
| 2.2 Integrate owned service | 2.1 | Prove second application integration, registration, quotas and disconnect/backlog monitoring. |
| 3.1 Qualify and partition HDFS_v1 | Rights review | Produce checksummed manifest and disjoint chronological partitions. |
| 3.2 Establish log baseline | 3.1 | Freeze Drain3 and transition scores, threshold and held-out report. |
| 3.3 Compare and serve models | 3.2, 2.2 | Train custom sequence Transformer, evaluate semantic fine-tuning on suitable labels, register approved candidate and shadow versioned outputs. |
| 4.1 Build labeled metric windows | 2.2 | Record controlled faults and temporal splits. Fit Isolation Forest and LSTM autoencoder and report false alarms/delay. |
| 4.2 Evaluate forecasts | 4.1 | Compare temporal CNN/Transformer with persistence forecast. Measure error and interval coverage per service. |
| 5.1 Correlate incidents | 2.1, 3.3, 4.1 | Combine trace topology, deployments and time windows, evaluate grouping against labeled runs. |
| 5.2 Rank hypotheses and risk | 5.1, 4.2 | Record evidence, temporal ordering and uncertainty, score top-K causes and calibrate degradation risk. |
| 6.1 Complete identity and navigation | 1.5, 2.2 | Exercise all four roles, onboarding, settings, project switching and service observability views. |
| 6.2 Deliver investigation workflows | 5.2, 6.1 | Verify incident lifecycle, feedback, live subscriptions, reports and model/version drill-down. |
| 7.1 Audit security and privacy | 6.2 | Test role matrix, revocation, scoped exports, artifact integrity and deletion. Close critical findings. |
| 7.2 Benchmark and recover | 6.2 | Load test on documented hardware, exercise outages, restore backup and agree measured service objectives. |
| 8.1 Stage release | 7.1–7.2 | Build immutable images in CI, provision approved hosting and registry, exercise shadow/canary and rollback. |
| 8.2 Verify production workflows | 8.1 | Run end-to-end acceptance, check dashboards, restore rehearsal, operator runbook, API/model and user documentation. |
