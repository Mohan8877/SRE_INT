# Database design

[Phase 0 blueprint](BLUEPRINT.md)

## First migration · who owns a log?

Read the diagram along two paths. On the write path, follow project → environment → integration and service → log event. On the read path, follow user → organization membership → project grant → service grant. Both paths converge on the service whose logs the engineer wants to see.

The diagram shows ownership and access paths. UUIDs identify entities. Every scoped child repeats its parents' scope in a composite foreign key. Use UTC timestamps for lifecycle fields.

```mermaid
erDiagram
   ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERS : admits
   USERS ||--o{ ORGANIZATION_MEMBERS : joins
   ROLES ||--o{ ORGANIZATION_MEMBERS : authorizes
   ORGANIZATIONS ||--o{ PROJECTS : owns
   ORGANIZATION_MEMBERS ||--o{ PROJECT_GRANTS : receives
   PROJECTS ||--o{ PROJECT_GRANTS : grants
   PROJECTS ||--o{ ENVIRONMENTS : contains
   ENVIRONMENTS ||--o{ SERVICES : registers
   ENVIRONMENTS ||--o{ INTEGRATIONS : connects
   INTEGRATIONS ||--o{ API_KEYS : authenticates
   SERVICES ||--o{ INTEGRATION_SERVICES : accepts
   INTEGRATIONS ||--o{ INTEGRATION_SERVICES : permits
   INTEGRATION_SERVICES ||--o{ LOG_EVENTS : produces
   SERVICES ||--o{ SERVICE_GRANTS : restricts
   PROJECT_GRANTS ||--o{ SERVICE_GRANTS : narrows
   USERS ||--o{ REFRESH_TOKENS : holds
   ORGANIZATIONS ||--o{ AUDIT_LOGS : records
```

### Keys and indexes

| Tables | Keys, constraints and query fields |
|---|---|
| organizations, users, roles | UUID primary keys, unique normalized email, Argon2id password digest. Role permissions enumerated centrally. |
| organization_members, project_grants, service_grants | Unique (org,user), (org,project,user), (org,project,service,user). FKs to membership and scoped parent. Developers require service assignments. |
| projects, environments, services | Unique (org,id) on projects, (org,project,id) on environments, (org,project,env,id) on services. Unique service name per environment. Include created_at and service status. |
| integrations, integration_services, api_keys | Integration scoped to one environment. Mapping PK (org,project,env,integration,service) references scoped integration and service. Keys reference one integration, with globally unique lookup ID, digest, scope, expiry and revoked_at. |
| log_events | UUID row PK, mapping FK, source_event_id UUID, event_ns bigint, UTC event_time, received_at, body text, severity, trace/span IDs, scope and sanitized attributes JSONB. Unique replay key specified in API reference. Index (org,project,service,event_time DESC,id DESC) for reads. |
| refresh_tokens, audit_logs, ingestion_conflicts | Store token family, digest, user, expiry and revocation. Append actor, action, scope, target, time and outcome to audit. Record conflict key and sanitized content digests once per distinct mismatch. |

## Subsequent migrations

```mermaid
erDiagram
   SERVICES ||--o{ METRIC_SAMPLES : emits
   METRIC_DEFINITIONS ||--o{ METRIC_SAMPLES : types
   TRACES ||--o{ SPANS : contains
   SERVICES ||--o{ SPANS : emits
   SERVICES ||--o{ SERVICE_DEPENDENCIES : participates
   SERVICES ||--o{ DEPLOYMENT_EVENTS : changes
   DATASETS ||--o{ TRAINING_RUNS : trains
   TRAINING_RUNS ||--o{ MODEL_VERSIONS : produces
   MODEL_REGISTRY ||--o{ MODEL_VERSIONS : versions
   MODEL_VERSIONS ||--o{ EVALUATION_RESULTS : measures
   MODEL_VERSIONS ||--o{ MODEL_PREDICTIONS : scores
   MODEL_PREDICTIONS ||--o{ ANOMALY_EVENTS : flags
   INCIDENTS ||--o{ INCIDENT_EVIDENCE : cites
   ANOMALY_EVENTS ||--o{ INCIDENT_EVIDENCE : supports
   INCIDENTS ||--o{ ROOT_CAUSE_HYPOTHESES : ranks
   INCIDENTS ||--o{ INCIDENT_COMMENTS : discusses
```

Key traces by tenant/project/trace ID, spans also by span ID. Dependencies have source and target service FKs in the same project. Predictions include horizon, interval and artifact version. Anomalies include score, threshold version, service and detection time. Incidents carry severity, status, first/last seen, resolution and scoped assignee. Evidence references typed telemetry or anomalies through scoped FKs. Keep model feedback attributable to a user and prediction. Add collector agents/sources, incident groups, alert rules, notifications and preferences with their owning integration, project or member as each workflow ships.

Require project-qualified indexes on time-range reads. Use transaction-local scope, forced row-level security and restricted runtime roles. Data expiration must cover events, exports, quarantine and backups. The replay guarantee lasts while the event or a deduplication tombstone exists. Keep tombstones until every eligible queue/export replay expires. Reject intake older than the approved replay horizon before deleting tombstones.
