# API contract

[Phase 0 blueprint](BLUEPRINT.md)

## Write path · Collector to ingestion API

The Collector exports to an explicit logs endpoint over TLS, `POST /v1/logs`, with `Content-Type: application/x-protobuf` and `Authorization: Bearer <key-id>.<secret>`. Body is an OTLP ExportLogsServiceRequest with resourceLogs → scopeLogs → logRecords. Pin and test the Demo/Collector versions together. Configure the Demo route to export qualifying checkout records for this profile. Preserve the stable source attribute through batching, persistent sending queue and retries. [OTLP specification](https://opentelemetry.io/docs/specs/otlp/)

| Input | Proposed local profile and normalized representation |
|---|---|
| Resource | Require service.name matching a registered service on this integration. Resolve project, environment and service IDs server-side. |
| Log record | Require positive timeUnixNano, nonempty string body and string attribute sre.event_id containing a UUID unique per occurrence. The producer assigns it once at the actual logging call. Store UTC display time and original nanoseconds. |
| Optional | Preserve valid severity number/text and trace/span IDs. Store allowlisted scalar attributes, scope name/version and observed timestamp if present. Strip credentials and mask sensitive body content before queuing. |
| Limits | Start with uncompressed protobuf, 1 MiB per request, 256 records, 8 KiB per body and 32 attributes per record. Reject malformed values, unexpected encodings or reserved tenant/project claims anywhere in attributes or headers. Pin Collector batching accordingly. |

### Credential and ownership

Resolve the key ID to a stored secret digest and compare in constant time. Check expiry, revocation, logs-write scope and active integration on each request. Copy organization, project, environment, integration and service IDs from trusted rows into the envelope. Rotated keys for the same integration resolve to the same scope. Readers authenticate separately.

### Queue acceptance and HTTP responses

Validate the entire batch before writes. Append one immutable, sanitized v1 envelope per record containing the normalized fields above, resolved IDs and server receive time. Return HTTP 200 with protobuf ExportLogsServiceResponse and no partial success only after every append is confirmed under the local durability policy. This acknowledges queue acceptance. The worker commit determines visibility. Empty valid requests return empty success after authentication.

| Outcome | HTTP contract and exporter behavior |
|---|---|
| Malformed protobuf, invalid record or reserved claim | 400, reject whole batch before enqueue |
| Missing, revoked or invalid key / valid key outside scope | 401 / 403 respectively |
| Size or media type rejected | 413 / 415 respectively |
| Quota or backpressure | 429 with Retry-After |
| Redis unavailable or append outcome uncertain | 503, retry complete request with exponential backoff and jitter. Prior appends may reappear. |
| Lost response | Replay unchanged records, including occurrence IDs. |

Return sanitized protobuf google.rpc.Status on OTLP errors. Count failures by bounded reason. 

### Worker recovery and deduplication

Quarantine permanent worker schema failures in a restricted stream before acknowledging the original, using an atomic Redis operation. For transient PostgreSQL failures leave the entry pending, back off and reclaim it after the consumer lease expires. Repeated outages raise an alert. Never trim undelivered or pending work. A full queue applies backpressure.

Use a PostgreSQL unique constraint on (organization_id, project_id, integration_id, source_event_id). Compare normalized immutable fields on conflict, excluding receive time, stream ID and key ID. Equal replay commits as a no-op. A differing payload with the same identity leaves the original intact and records a deduplicated restricted conflict in the same transaction. Acknowledge with XACK only after commit. Concurrent inserts, re-batching, key rotation and consumer takeover all use this same rule.

## Read path · React to query API

POST /api/v1/auth/login accepts email and password. Return a short-lived bearer access token and a rotating HttpOnly, Secure, SameSite refresh cookie. Use same-origin delivery and validate origin on cookie endpoints. Recheck membership on reads. The seeded local operator issues keys out of band through the integration module.

### Search service logs

`GET /api/v1/services/{id}/logs` accepts optional event_id (source UUID), from/to UTC times and an opaque cursor, with limit 1–100 (default 50). Return 200 with items and next_cursor, ordered by event time then row ID descending. Each item includes row ID, source UUID, time, service, sanitized message, optional severity and trace ID. Bind cursor to authorized scope, filters and ordering. Reject invalid cursors with 400. Use Cache-Control: no-store. Unauthenticated calls return 401. Conceal inaccessible services with the same 404 as unknown services. An allowed search with no matches returns an empty list. React clears prior session data at logout or scope change.

## Later API surface

All management routes live under /api/v1. JSON create returns 201 with ID, reads/updates return 200, successful revocation returns 204. Use 400 for invalid filters, 422 for invalid JSON fields, 409 for lifecycle conflicts and 403 for prohibited actions on visible resources. Paginate list responses with items/next_cursor. Apply the same authorization on detail, counts and evidence.

| Resource | Requests and result |
|---|---|
| Identity and inventory | Register, login, refresh, logout, me, password/reset. Create/list organizations and projects, get organization, register/list project services and read service dependencies. Only authorized admins manage keys and grants. |
| Telemetry | Add OTLP metrics/traces. Compatibility POST /ingest/{logs,metrics,traces,deployments} uses the same credential resolver, validation and replay rules. GET service metrics/traces/health returns scoped measurements. |
| Intelligence | List/detail anomalies, list predictions, request analysis, service forecast and health-score, generate root-cause hypotheses for an incident. Include model version, evidence IDs, time window and uncertainty. |
| Incidents | Create/list/detail, patch status/severity, assign, append comments and feedback, read timeline and evidence. Check transitions and same-project assignments transactionally. |
| Models | List models/versions/metrics. Authorized ML admins request evaluation, promotion and rollback with artifact ID, evaluation reference and audit reason. Return operation ID for asynchronous jobs. |
| Live | /ws/v1/projects/{project_id}/live verifies identity and grants on subscribe, scopes events by service access and disconnects on expiry/revocation. Send event ID/type, project, service and time. Refetch authorized details. |
