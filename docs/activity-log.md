# Activity log | 6.43A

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
policy. The owner provisions a single fixed review function and no arbitrary
event writer. This protects against normal application edits. Database
owners and privileged operators remain trusted. A compromised client with
direct SQL control could roll back its own transaction. This is not a
tamper-proof external log.

## Validation and recovery

Run from the repository root in an activated development environment.

```bash
bash scripts/dev_database.sh
python -m scripts.backup_lab
```

The migration refuses to discard a nonempty log. Preserve the database and
use a forward migration for corrections. Encrypted development backups include
the log and continue to exclude session and login attempt rows. See the
[recovery rehearsal](backup-recovery.md) for older copies.

## Remaining work

Extend coverage to authentication failures, business denials, document reads,
downloads, exports, approvals and corrections. Define retention, independent
monitoring, audit access review and safe handling of failures before production.
Any future browser surface needs authorization and stale-response tests.
