# Activity log | 6.43B

Migration `0013` adds a private PostgreSQL activity log. No audit route,
browser view, agent connector or export is enabled by this change.

## What gets recorded

| Event | When it is written | Resource |
| --- | --- | --- |
| `company.select` | Successful selection or reselection with a fresh session context | Selected company |
| `archive.ready` | A new ready version or a transition into ready state | Version, attributed to its creator and the document's site at that time |
| `audit.read` | A read succeeds or a valid selected member lacks the company-wide permission | Selected company |

The first two events commit with the corresponding database change. A rollback
removes both. A retry that leaves a ready version ready adds no event.
An incomplete upload does not count as ready. For owner imports the recorded
user is the version creator, who may differ from the operator doing the import.
Existing documents are not backfilled.

A row contains its own UUID, server timestamp, company, optional site, user,
action, outcome and resource UUID. Reserved agent, delegation, draft and
approval identifiers remain null. No free-text payload, document title,
filename, body, raw prompt, cookie, login token or credential digest is stored.
IDs are historical references. Deleting a session does not erase its events.

## Protected archive operations

Migration `0014` adds a restricted recording function. The protected business
listener prepares the complete response, then commits the access decision
before releasing the body. If the record cannot be committed, the listener
withholds the result. A success describes the server's decision to release
a response. It cannot prove the browser received or saved it.

| Event | Successful response | Scoped permission denial |
| --- | --- | --- |
| `archive.list` | One event per catalog page, including empty results, with the selected company and optional site filter | One company-level denial |
| `archive.download` | One verified version and its actual site | One company-level denial |
| `archive.ask` | One row per selected version in the same transaction, including an insufficient-evidence answer | One company-level denial for the request |
| `archive.upload` | The existing ready trigger records the state change once | One company-level denial |
| `archive.read_check`, `archive.upload_check` | No event for a successful preflight | One company-level denial per refused preflight |

The function derives the actor and company from a live session. It checks
the selection, membership revision, exact grants and site before recording
a release. It resolves version IDs against ready rows in the selected company.
If the second version fails, the first event rolls back too. No transaction
spans object storage, parsing or model work.

Denials carry the current company as the resource and no site. They cannot
be used to discover whether a particular version exists. Searches, questions,
citations, answers and rejected identifiers are never event fields. The
database verifies scope and resource identity. The application remains
responsible for reporting the actual request and validating the bytes.

Missing credentials, invalid origins, expired or changed contexts, disabled
routes, malformed input, rate limits and processing failures are outside
these events. Never attribute a stale response to a newly selected company.
Direct calls to internal helpers outside the HTTP listener do not produce
these release events.

## Internal review

The trusted server can call `recent_activity(engine, token, context)` from
`backend.app.db.audit`. It returns at most 50 previous events in the selected
company, newest first with event ID as a tie breaker. The current review is
recorded after fetching the result. A denial for a valid current company is
committed before the Python helper raises. An invalid, expired or stale session
context cannot nominate a company to receive a log entry.

The database function checks live session, user, company, membership, revision
and role scope. Only an explicit company-wide `audit.read` grant can open this
window across all sites. A site grant, other company grant or `audit.export`
alone is insufficient. Neither permission is granted by default. Export is
reserved for a later workflow. Do not cache audit results or expose the
internal helper directly to clients.

The runtime has no direct table privileges. Row security has no runtime
policy. The owner provisions a review function and a restricted archive
recorder. There is no general-purpose event writer. This protects against normal application edits. Database
owners and privileged operators remain trusted. A compromised client with
direct SQL control could roll back its own transaction. This is not a
tamper-proof external log.

## Validation and recovery

Run from the repository root in an activated development environment.

```bash
bash scripts/dev_database.sh
python -m scripts.backup_lab
```

Migration 0014 refuses downgrade when archive access events exist.
Migration 0013 refuses to discard a nonempty log. Preserve the database and
use a forward migration for corrections. Encrypted development backups include
the log and continue to exclude session and login attempt rows. See the
[recovery rehearsal](backup-recovery.md) for older copies.

## Remaining work

Extend coverage to authentication failures, other business operations,
exports, approvals and corrections. Define retention, independent
monitoring, audit access review and safe handling of failures before production.
Any future browser surface needs authorization and stale-response tests.
