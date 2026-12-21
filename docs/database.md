# Companies, sites, users, memberships and scoped roles

Migration `0001` creates companies and sites. Migration `0002` adds
user profiles and independent company memberships. Migration `0003` adds
company-scoped roles, permission codes and explicit role assignments.
Migration `0004` adds read isolation for tenant metadata under separate
non-owner runtime logins. Migration `0005` adds the narrowly scoped
[verified identity lookup](authentication.md). The existing web application still uses its temporary document index. No HTTP endpoint
has been connected to these tables. Use fictional data only.

## Linux and Codespaces

Run from the repository root with the Python virtual environment active.
Install the project development dependencies, including pytest, first.
Use a supported PostgreSQL server installation with initdb and pg_ctl
on PATH or in the standard Debian or Ubuntu package directory.

```bash
python -m pip install -r requirements-db.txt
python -m pip check
bash scripts/dev_database.sh
```

The helper creates a private development cluster under
`~/.local/share/eporedia/dev-postgres`. It listens on 127.0.0.1 port
55435. Do not expose or forward this port. Keep the directory and its
generated key files private and outside the repository. This development
storage may disappear on a Codespace rebuild or deletion.

The script uses different local owners for eporedia_dev and eporedia_test.
Both are schema owners for development only. It also creates a distinct
read-only runtime login for each database, with a separate generated key.
The runtime logins cannot inherit or assume the owner role. It applies migrations to
eporedia_dev, checks the Alembic revision and runs the PostgreSQL tests
in transaction-scoped schemas in eporedia_test. Run it again after a
restart. Stop just this cluster with the following command.

```bash
bash scripts/dev_database.sh stop
```

## Existing dedicated PostgreSQL databases

Alternatively, provision two disposable databases and provide their
connection URLs in the environment. Keep real credentials out of Git.
Use EPOREDIA_DATABASE_URL for the migration target and
EPOREDIA_TEST_DATABASE_URL for its owner connection to the database named
eporedia_test. Provide EPOREDIA_RUNTIME_DATABASE_URL and
EPOREDIA_TEST_RUNTIME_DATABASE_URL for separate, non-owner login roles
in the respective databases. The test owner must be able to create and
drop disposable schemas and grant reads on their tables. Runtime logins
must have LOGIN and no role memberships, INHERIT, SUPERUSER, CREATEDB,
CREATEROLE, REPLICATION or BYPASSRLS. Grant only database CONNECT, with
no public schema creation or temporary table privileges. Use
`grant_runtime_reads` as the schema owner after migration to provision
the eight explicit metadata tables. The development helper performs
this provisioning automatically; it is not a production installer.

```bash
python -m alembic upgrade head
python -m alembic current
python -m alembic check
python -m pytest -q tests/postgres_checks.py
```

## Continuous integration

The PostgreSQL Database job runs the same helper on a separate Ubuntu
runner with PostgreSQL 16. It checks the migration and sends all
integration test results to the unified summary as `postgres.xml`.
Use the latest successful CI report for the current counts.
Run this suite explicitly. The default pytest command covers the
backend suite separately.

Do not downgrade a database whose contents you need to keep.
Downgrading to `0004` drops the verified identity lookup.
Downgrading to `0003` removes row security policies and refuses to
proceed while tenant table or column grants to non-owners remain.
Do not retain runtime access during a downgrade.
Downgrading to `0002` drops roles, permission codes and assignments.
Downgrading to `0001` also drops users and memberships. Downgrading to
`base` also drops sites and companies.

## Invariants

- Company names need not be unique. Use the generated UUID for identity.
- A site must belong to an existing company. The code is unique within
  its company. Use uppercase letters, digits, underscores and hyphens.
  The first character must be a letter or digit.
- Companies with sites cannot be deleted. Prefer deactivation for
  ordinary operations. Active status alone does not enforce access.
- Future site-owned records should reference the company and site pair.
  Add fiscal profiles, a restricted runtime role and row
  security before exposing business data. See decision 0002.

## Phase 6.36 — User profiles and company memberships

Each profile has a display name, an active flag and a preferred interface
language (`it` by default, or `en`). The issuer and subject together identify
a single profile. They are case-sensitive and cannot be reassigned by
updating a profile. No passwords or login tokens are stored. A future
sign-in service must verify the issuer and subject before using them.

The primary key of `memberships` is the pair `(company_id, user_id)`.
Changing either key is prohibited. A new membership defaults to `pending`.
Only `active` counts as eligible. Suspending Marta at company A leaves
her membership at company B unchanged. Disabling Marta globally blocks
both lookups. Deactivate accounts instead of deleting linked records.

The internal function `active_membership_revision` returns a UUID only
when the user, company and membership are all active. Otherwise it returns
`None`. Every membership update rotates its revision, including suspension
and reactivation. The revision is a change marker, never a credential.

This lookup establishes membership only. Before enabling real accounts,
implement authentication, action and site permissions, row isolation
and session revocation. When disabling a user or company, invalidate
sessions separately so reactivation cannot restore old sessions.

## Phase 6.37 — Scoped role grants

Migration `0003` adds `roles`, a migration-managed `permissions` catalog,
`role_permissions` and `role_assignments`. Each company defines its own
role names. New roles grant nothing, and no existing membership receives
a role automatically. The catalog defines action identifiers rather than
enabled business workflows. For example, `reports.sales.read` does not
imply `sales.read`, `sales.edit`, `sales.export` or `reports.export`.

A role can be assigned at company scope (no site) or site scope (a required
site in the same company). Composite foreign keys reject references to
roles, memberships and sites of other companies. Partial unique indexes
prevent duplicate assignments. A company-wide assignment can grant an
action at an active site; a site-only assignment never grants a
company-wide action or an action at another site. Grant action and scope
must match on the same assignment.

The internal function `authorized_action_revision` returns the current
membership revision when an action is allowed; otherwise it returns
`None`. It checks the live membership, company, user, site and grant in
one SQL statement. Pass the verified identity and resolved resource scope;
do not infer the resource company from a client-supplied identifier.
Test cases use fictional accounting, stock and external reviewer roles.
No API currently calls this function. Do not treat it as authentication,
record-level filtering, workflow approval or a complete enforcement layer.

Grant rows are changed by explicit insert or delete, not by reassignment.
Assignment changes rotate that member's revision. Role permission changes
and site activation changes conservatively rotate revisions of all
memberships in the affected company. This deliberately invalidates some
unaffected members in the same company; other companies are untouched.
Changes roll back with the transaction. Recheck grants on every operation,
including on delivery of AI results. The revision is not a bearer token
and cannot by itself authorize an operation or serialize concurrent revocations.

No authorization caches, permission administration routes or authenticated
web sessions are enabled. The next section describes the metadata-only
row isolation foundation; business records still need their own policies.
Do not give request roles DDL, TRUNCATE, catalog administration or unrestricted
grant-writing privileges. Review approval policy, session revocation,
transaction races, and authorized audit events before enabling sensitive
actions. Keep use restricted to synthetic data.

## Phase 6.38 — Tenant metadata read isolation

PostgreSQL RLS is enabled on companies, sites, users, memberships,
roles, role permissions and role assignments. The action catalog
(`permissions`) is global and contains no tenant data. The migration
creates SELECT policies only; there are no write policies. Schema owners
retain their intended migration bypass. Never connect application requests
as a schema owner, superuser or BYPASSRLS role.

The runtime login receives USAGE on the intended schema and SELECT on the
eight explicit metadata tables, plus EXECUTE on the dedicated verified
identity lookup introduced by migration `0005`. It has no grant to alter memberships,
roles, create schemas or write business data. The helper validates the
runtime role, effective privileges and active RLS before opening a scoped
transaction. It fails instead of falling back to owner credentials.

The application must establish a verified identity before calling
`tenant_session(engine, user_id=..., company_id=...)`. The helper sets
transaction-local context using parameterized SQL, validates the active
membership, and yields a session for one transaction. Commit and rollback
discard local settings; a contaminated pre-existing context is rejected.
Neither the browser nor an AI model may supply a trusted identity or
arbitrary SQL.

Unfiltered tenant queries under the runtime role can read only the
selected active company, its site metadata, and the current user's role
assignments and corresponding role definitions and permissions. They
cannot read other users' profiles or memberships. Own profile and active
membership metadata can be individually visible to the runtime role with
a directly set context, but the session helper denies entry if the company,
user or membership is inactive. Missing context returns no tenant rows;
malformed context fails rather than selecting any tenant.

These controls address accidental filter omissions in server-side queries.
They do not protect against a stolen runtime database credential or
arbitrary SQL execution capable of setting a different trusted context.
Keep the runtime credentials private and never accept raw SQL from users.
The verified identity, permission checks, query parameterization, resource
ownership checks and audit controls remain essential. Site/action decisions
are still evaluated by `authorized_action_revision`; visibility of a site
metadata row is not permission to read its future business records.

Integration tests use a committed disposable schema, an owner login and a
different real runtime login (not a simulated role). They verify both
company and user isolation, pooled connection reuse after commit/rollback,
missing/inactive context, overprivileged connections, action decisions,
and blocked writes. The owner connection is used only for fixture setup
and teardown.

The HTTP endpoints, temporary document uploads, AI prompts, citations and
document indexes are **not yet connected** to this database protection.
Before adding persistent documents or using real data, implement
authentication, trusted identity propagation, operation-level authorization,
resource-specific policies and restricted write procedures. Do not publish
a real-data deployment based on these metadata tests.

## Phase 6.39A — Verified identity lookup

The runtime login may execute the migration-managed, read-only
`resolve_verified_user(text, text)` function to resolve the UUID of a
pre-enrolled active profile by the exact issuer and subject. This is a
narrow SECURITY DEFINER function with PUBLIC execution revoked, a pinned
search path and a schema-bound relation. It is needed before a tenant
context exists. It does not return a user record, create a profile, grant
a membership, authenticate the caller's tokens or create a login session.

Only server code after successful OIDC verification may call the
application wrapper. As with the tenant context variables, the database
runtime login is a trusted service credential, never a user credential.
See [authentication foundation](authentication.md). Existing HTTP
routes remain unprotected pending the next implementation steps.


## Phase 6.39B — Authentication persistence

Migration `0006` adds `auth_login_attempts`, `auth_sessions` and a user
authentication revision. Do not grant the runtime direct table or column
access to these two tables. Its explicit grants now also include five
narrow authentication functions (see [authentication foundation](authentication.md)).
The same provisioning command grants them after migration, and runtime
verification rejects direct privileges to either private table.

The immutable identity policy remains unchanged. User deactivation or
reactivation rotates the authentication revision; changing display language
does not. Membership revisions remain separate and continue to determine
company authorization. The private tables store secret digests, timing
metadata and short-lived callback values. They are not document storage.
The opt-in authentication-only HTTP service now calls these functions
through the dedicated runtime; it includes startup privilege checks.
Existing AI, document and business routes are not protected by this service.
Before deployment, complete real provider and HTTPS proxy integration,
browser validation, resource authorization, ingress rate limits,
secret-handling and audit controls.


## Phase 6.39E — Authentication cleanup

Migration `0007` adds `auth_purge_expired()`, a private, bounded
maintenance procedure. Run migrations and the existing runtime grant
provisioning again before starting the authentication-only service.
The runtime's explicit function allowlist includes the new signature;
direct credential-table access remains forbidden. The development
database script performs these steps and tests the actual PostgreSQL
procedure using separate owner and restricted runtime connections.

The procedure uses database time, skips locked rows and removes at most
200 expired attempts and 200 terminal sessions per committed invocation.
The application runs a startup batch and periodic non-overlapping batches.
See [authentication foundation](authentication.md) for admission bounds,
cleanup semantics and remaining deployment controls. This cleanup is not
a document archive policy, an audit trail or a guarantee of secure erasure.

## Phase 6.39H1 — Company selection and business API

Migration `0008` gives each session an independent context ID. Existing
sessions start without a selection. Rerun the runtime grant step after
migration. The development database script does both. Two private functions
list eligible companies for a session and conditionally change the selection.
The snapshot columns on the session do not grant rights or retain a deleted
membership. A stale snapshot requires selection again.

The new private listener uses
`backend.app.business_app:create_business_app` with Uvicorn's `--factory`
flag. Set the same restricted runtime database as the authentication service
and the exact HTTPS `EPOREDIA_AUTH_PUBLIC_ORIGIN` of the browser application.
Keep it on loopback behind the trusted proxy. Use synthetic data only.
The original `backend.app.main:app` is an unguarded development application.
Do not expose it or run it as an alternate route to these handlers.
The Next.js business proxy and company picker still need integration.

All POST operations require the session cookie and exact trusted Origin.
Use no query string. Only GET /health is public on this listener.

1. POST `/business/companies` with no body. Each active choice has an ID,
   name, selected flag and the current session context. No choices means
   the profile has no active company.
2. POST `/business/select` with the chosen UUID in `X-Eporedia-Company`
   and the displayed context UUID in `X-Eporedia-Context`. Only one switch
   can succeed from a given version. The response has a fresh context.
3. Pin the returned context to the displayed workspace. Send it in
   `X-Eporedia-Context` on each operation. Never retry a stale submission
   automatically using a newer context. Clear old answers and files on
   switch and discard late responses in the browser.

| Temporary operation | Required company-wide permissions |
| --- | --- |
| POST /generate | assistant.generate |
| POST /documents/upload | documents.upload, documents.read |
| POST /rag/ask | documents.upload, documents.read, documents.ask |

The boundary checks the session, selection, membership revision and all
grants before parsing input and again before releasing a JSON response.
No database transaction spans inference. The second check can withhold
a pending answer. It cannot retract bytes already sent, undo processing
or authorize future persistent writes or streaming. Document-level
filtering will be needed before connecting any archive.

Initial per-process budgets allow two simultaneous business operations
with a burst of 20 and a refill of one per second. Company switches use
a separate budget. Ingress size and duration limits, audits and full
browser validation remain deployment work.

## Phase 6.41A — Permanent document catalog foundation

Migration `0009` introduces two metadata tables, not a file upload service:

- `archive_documents`: a logical document, its company, optional site,
  category, title, document date, creator membership and creation timestamp.
- `archive_versions`: individually identified versions, their original
  display filename, MIME type, size, SHA-256 digest and storage state.
  Version numbers are positive and unique within each document. The
  server-generated version UUID can identify the future storage object.
  No absolute path, external URL or file bytes are stored in the catalog.

Composite foreign keys forbid attaching a version, site or creator from
another company's context. Historical creator memberships cannot be deleted
while referenced; they can be suspended. Multiple versions can remain
associated with an old invoice or contract. Identical content across companies is not
deduplicated or shared. The digest identifies content; it is not encryption
or proof of who issued the document. New versions default to `pending`.
Only the future verified storage workflow may mark bytes as `ready`.

The new `archive.read` permission is deliberately independent of the
existing temporary-document permissions. No role receives it by default.
Row-level security restricts both tables to active memberships and the
transaction's selected company. A company-wide archive reader may see
its historical records across sites (including closed sites); a site-only
reader sees records only for the assigned active site. A company-wide
permission for a different action cannot extend a site-only archive grant.
Versions inherit the visibility of their parent document. The revision
snapshot and authenticated session must also be verified by the future
archive HTTP boundary; database context alone is not session authentication.
At this milestone the archive read grant covers all categories within the
assigned scope, not individual documents or departments. More restrictive
classification and document-level access must be designed before mixing
confidential records with broader company readers.

Rerun the normal migration and restricted runtime provisioning. The
runtime has SELECT only, with row security enabled, and no insert/update/
delete grants or policies on the catalog. No archive endpoint exists yet.
The owner is only for migrations and synthetic development fixtures.
Downgrading a populated catalog is explicitly refused.

Subsequent milestones will add a bounded write workflow and storage
provider, verification of actual bytes, separate download and AI
permissions, audit events, backup/restore and retention controls. Local
storage can work over an internal network; a cloud provider is an optional
deployment choice. This catalog is not itself a backup, encrypted vault,
legally compliant long-term preservation service or production deployment.
Use synthetic data until storage and access workflows are validated.

The separate [encrypted archive storage adapter](archive-storage.md)
provides the file-object contract for the next write workflow. Its first
implementation does not yet update catalog rows or mark versions ready.

## Phase 6.41B2 — Verified archive write workflow

Migration `0010` introduces a distinct `archive.upload` permission and an
optional user-scoped upload-request UUID on archive versions. Existing
catalog rows are preserved. No existing role receives upload rights.
Run migrations and the normal runtime grant provisioning again.

The internal new-document workflow requires **both** `archive.read`
and `archive.upload` in the required company or active site scope.
Two narrow database functions reserve and confirm the first version of
a document. They check the real session digest, original selected context,
active identity/company/membership, access revision and both scoped
permissions. The private common authorization helper is not executable
by the runtime login. Function relations are schema-qualified, search
paths pinned and PUBLIC execution revoked within the migration, following
[PostgreSQL function security guidance](https://www.postgresql.org/docs/16/sql-createfunction.html).

The functions serialize short decisions with session, user and membership
changes and lock the selected company/site as needed. The runtime still
has no direct INSERT/UPDATE/DELETE grants on either archive table.
The trusted runtime can call only the explicitly provisioned reserve
and confirm functions; the latter cannot examine the file bytes itself.
It must not be exposed as an independent browser operation.

See [archive storage](archive-storage.md) for the upload sequence,
idempotency and recovery semantics. This is the first internally tested
storage-to-database integration. It is not a public upload API or an
enforcement boundary for document-level classification, malware scanning,
retention or legal preservation.
