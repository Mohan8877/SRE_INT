# Phase 1 checkout milestone

**Passed on 3 December 2026.** One completed telescope order generated a checkout confirmation that Organization A could read after a React page reload. Organization B's session returned an empty view on the same browser.

## Event in the local review stack

| Observation | Value |
|---|---|
| Demo order ID | `efc2238a-ef24-11f1-84fd-2ed409c43418` |
| Checkout occurrence UUID | `540d5390-975b-4b3f-8bb6-2892856bd121` |
| Source timestamp | `2026-12-03T14:22:16.635116111Z` |
| Redis entry | `1796307737134-0` |
| Worker | Recorded commit, then acknowledgement, for that entry and occurrence |
| PostgreSQL | One log row in the review database, event time `1796307736635116111` nanoseconds |
| React | Organization A saw `payment went through` and the occurrence UUID after reload. Organization B saw the empty state. |

## Independent acceptance run

The verifier started with an empty database in its own Compose project. Its real checkout occurrence was `c4f9ca3e-d546-49df-91f1-8d19931d2414`, source time `2026-12-03T14:20:34.972656003Z`, Redis entry `1796307635166-0`. Its synthetic replay and isolation probes stayed in the disposable test project.

| Check | Observed result |
|---|---|
| Boot and identity | Fresh stores, zero initial rows, two seeded operators, each with one separately granted checkout service |
| End to end | Checkout completed a real order. Collector exported successfully. Source time and occurrence matched the stored event. React showed the row across reload. |
| Idempotency | Concurrent replay under original and rotated keys kept one row. Changed content produced one conflict. Identical text under a fresh ID produced a separate row. |
| Worker interruptions | Terminating the worker before commit left zero rows. Terminating after commit and before acknowledgement left one. Reclaim produced one final row and cleared pending work in both cases. |
| Read isolation | B read its own control row, received the same 404 for A's service as an unknown service, found no A occurrence in its own service and received 400 for A's cursor. Switching accounts cleared A's row in Chrome. |
| Database isolation | A, B and missing tenant context on one connection returned counts of 1, 0 and 0 for A's event. A mismatched organization/service mapping failed its foreign key. |
| Input handling | Invalid or revoked credentials, wrong credential type, forged organization claims, unknown service and a mixed malformed batch produced zero appends. A secret-shaped test body was masked before persistence. |
| Store recovery | Redis interruption triggered a 503 and Collector retry. The outage order appeared once. PostgreSQL interruption left a worker delivery pending until recovery and commit. |

## Implementation choices

The first profile accepts the Demo 2.0.2 checkout confirmation. The existing payment transaction UUID identifies this single log occurrence. The Collector extracts it before export and reduces the message to a permitted template. Other arbitrary message text submitted to the receiver is masked. Times are stored in nanoseconds and displayed in UTC to milliseconds.

Each integration key is a generated opaque bearer secret looked up by digest. Its database mapping supplies organization, project, environment and service. The local schema uses explicit service grants for the two operators. The API and worker use separate non-owner database roles. Production-wide retention automation, disk encryption configuration, full account administration and broader telemetry schemas remain design items beyond this milestone.

The local run used Docker on a four-CPU x86-64 host with 7.4 GiB RAM and headless Chrome. Pinned upstream image digests are in the Compose file. The tested application image ID was `sha256:6b4c8bf99aa7e5830cca5a688394902f5d3c983af1c97bcdc76daa4084a9c2ba`. No project commit existed at verification. These checks establish functional behavior on this host.

[Run the demo or repeat verification](../README.md) · [Acceptance test implementation](../tests/verify.py) · [Original pass/fail criteria](TESTING.md#first-demo-passfail-sheet)
