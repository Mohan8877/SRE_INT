# Threat model and security checklist

[Phase 0 blueprint](BLUEPRINT.md)

## Assets and trust boundaries

Assets include credentials, memberships, telemetry, incident evidence, model artifacts and audit records. Trust boundaries occur at browser/API, monitored application/Collector, receiver/stream, worker/database and research storage/registry. Treat source fields and log text as untrusted throughout.

## Threats, controls and evidence

| Threat | Required control | Verification |
|---|---|---|
| Forged tenancy or service identity | Resolve integration and allowlist from key digest. Reject supplied org/project claims. Scope grants per session and service. | Exercise foreign service, forged claim, expired and revoked keys. Assert zero new entries. |
| Disclosure via search, detail, cursor or browser cache | Authorize the parent before fetching children. Bind pagination to scope, suppress existence in errors, disable shared caching, clear UI state on identity change. | Run two-organization test with actual rows and a known source ID. |
| Pool connection scope persists | Set local tenant/project inside each transaction after authorization. Force RLS on scoped tables, separate migrations owner, deny BYPASSRLS and superuser to runtime. Missing context yields zero accessible rows. | Alternate A/B on the same connection, read through runtime role and attempt mismatched scoped FK inserts. |
| Secret or personal data enters storage | Allowlist attributes, mask bodies before persistence including Collector disk queue, sanitize errors and audit metadata. Restrict network, TLS and encrypted volumes/backups. | Send a harmless secret-shaped canary and inspect queue, DB, logs, quarantine and UI. |
| Credential theft or replay | Inject secrets, store key digests and Argon2id password hashes, rotate/revoke keys and refresh tokens. Expire access tokens and verify issuer/audience. | Reuse a revoked key and rotated refresh token. Verify denial and audit trail. |
| Replay, overload or loss | Validate request sizes, rate-limit per integration, bound memory, monitor queue age, preserve pending work, deduplicate transactionally. | Replay under concurrency and apply bounded outage tests. |
| Harmful content or tampered model | Escape logs as text. Treat logs only as data in ML prompts. Limit inference resources. Verify model provenance, artifact checksums and access rights. | Render markup inertly, reject unapproved or mismatched artifacts. |
| Excess privilege or unauthorized changes | Restrict Redis to receiver/worker ACLs, audit privileged operations to tamper-evident storage. Require ML admin for promotion. Human operator controls remediation. | Review grants and audit event completeness. |

## Review gates

- **First working demo.** Verify TLS trust, secret injection, service registration, runtime database roles, redaction, quotas, denial-path logging and two-tenant isolation. 
- **External deployment.** Verify MFA plan, restricted exports, tenant-specific retention/deletion and consent, regional handling, dependency scanning, backup restore and WebSocket grant revocation. Capture test evidence and assign an owner for each failing control.
