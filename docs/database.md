# Companies, sites, users, memberships and scoped roles

Migration `0001` creates companies and sites. Migration `0002` adds
user profiles and independent company memberships. Migration `0003` adds
company-scoped roles, permission codes and explicit role assignments. The existing web
application still uses its temporary document index. No HTTP endpoint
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
Both are schema owners for development only. It applies migrations to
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
EPOREDIA_TEST_DATABASE_URL for the database named eporedia_test.
The test role must be able to create schemas there.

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

No authorization caches, permission administration routes, sessions or
row-level security are enabled. Before connecting business records, add
the restricted runtime role and transaction-scoped row isolation.
Do not give request roles DDL, TRUNCATE, catalog administration or unrestricted
grant-writing privileges. Review approval policy, session revocation,
transaction races, and authorized audit events before enabling sensitive
actions. Keep use restricted to synthetic data.
