# Activity log | 6.43E

The private PostgreSQL activity log has a read-only company view.
Export and agent access are outside this release.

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

## Protected business operations

Migration `0016` covers the existing temporary-input business API.

| Operation | Event | Recorded outcome |
| --- | --- | --- |
| `/generate` | `assistant.generate` | Success or scoped denial |
| `/documents/upload` | `documents.upload` | Success or scoped denial |
| `/rag/ask` | `documents.ask` | Success or scoped denial |
| `/business/check` | `assistant.check`, `documents.upload_check`, `documents.ask_check` | Scoped denial only |
| `/business/select` | `company.select` | Successful selection or scoped denial |

The business listener commits a successful operation event only after the
existing JSON response is ready and the caller's authority is rechecked.
The database recorder also locks and validates the live session, user,
company and membership and requires all company-wide operation grants.
The connection is released during model work. If the final audit write
fails, the protected response is withheld. Success records authorization of
a release, without guaranteeing that the network delivered the response.
Retries may produce separate events for separate requests.

Permission refusals after admission are recorded only with a live selected
company and its exact current context. A failed company switch is attributed
to the existing selection, without recording the requested target. Initial
selection failures, stale contexts, revoked sessions and earlier HTTP
rejections cannot nominate a company. Successful preflights, company
option lists, malformed inputs, processing errors and health checks do not
generate these events. A write failure can replace a refusal with a generic
service error. No prompt, temporary document text, response, filename,
header value, session identifier or client-supplied identity is recorded.
The resource is the current company UUID and the site is absent.

The fixed recorder has no generic resource or user parameter. Direct
internal authorization checks are not HTTP release events. A trusted
application caller reports the outcome and the runtime cannot read or edit
stored events. Reapply restricted runtime grants after the migration.

## Authentication events

Migration `0015` keeps authentication history in a separate private table,
`auth_events`. A login can precede company selection. A company reviewer
cannot see this history, even with `audit.read`. Only trusted database
operators can inspect it. No authentication history endpoint is provided.

| Event | Meaning | User UUID |
| --- | --- | --- |
| `login.started` | PostgreSQL stored a new login attempt | Absent |
| `callback.failed` | The login service rejected a callback | Absent |
| `session.issued` | PostgreSQL created a session | Required |
| `session.revoked` | A session changed from unrevoked to revoked | Required |

Each row also has an independent event UUID and server timestamp. The table
has no company, session or attempt identifier, credential digest, network
address, callback parameter, provider claim or error text. User UUIDs remain
sensitive. Session cleanup leaves this history intact.

Attempts and session issuance commit with their events. A write failure
blocks those operations. Revocation takes priority over recording it. If the
event insert fails, including a lock wait over 500 ms, the trigger emits a
generic database warning and lets revocation proceed. An overall database
outage, cancellation or transaction failure can still prevent logout.
Re-login can issue one session and revoke another. Issuance does not confirm
cookie delivery. Session checks, expiry and cleanup create no events.

The application records a rejected callback in a separate transaction.
Replay, unregistered identities and provider errors share the same outcome.
This is not evidence of a wrong password. Only callbacks reaching the login
service are covered. Earlier HTTP rejections, admission limits and provider
activity outside EporedIA are excluded. The restricted runtime can record
only a fixed anonymous failure directly and cannot nominate a user.
The writer trusts the application to report that failure truthfully.
A crash before the separate commit can leave a gap.

Reapply runtime grants after migration. The development database script
does this automatically. Previous sessions and failures are not backfilled.

## Company activity view

Open `/it/activity` or `/en/activity` after signing in and selecting a
company with a company-wide `audit.read` grant. The dashboard card and
navigation entry follow that grant. Synthetic demo mode hides the view.
The UI shows the company name and up to 50 recent events. It uses local
time and a short user ID. Expand a row for full historical identifiers.
A short prefix is a display hint and may match multiple users.

Search by operation or ID and filter by outcome within this window.
Filtering is local. Opening the view, refreshing it or returning from a
hidden tab requests a new review. The previous review appears in the
next result. Changing company unmounts the previous view. Old replies,
mixed-company rows and unexpected fields are discarded. No browser
persistence is used. Authentication history remains private.

The bodyless POST to `/api/audit/recent` forwards only the authenticated
session, origin metadata and current context to `/audit/recent` on the
protected business listener. No company or site override is accepted.
The listener uses the existing restricted review function. Review write
failure withholds the result. No schema change or automatic grant is needed.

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

Migration 0016 refuses downgrade when new business events exist.
Migration 0015 refuses downgrade when authentication history exists.
Migration 0014 refuses downgrade when archive access events exist.
Migration 0013 refuses to discard a nonempty log. Preserve the database and
use a forward migration for corrections. Encrypted development backups include
both logs and continue to exclude session and login attempt rows. See the
[recovery rehearsal](backup-recovery.md) for older copies.

## Remaining work

Extend coverage to earlier HTTP rejections, future business operations,
exports, approvals and corrections when those workflows exist. Define retention, independent
monitoring, audit access review and safe handling of failures before production.
Keep authorization and stale-response tests for future browser features.
