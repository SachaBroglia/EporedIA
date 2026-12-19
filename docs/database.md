# Companies, sites, users and memberships

Migration `0001` creates companies and sites. Migration `0002` adds
user profiles and independent company memberships. The existing web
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
runner with PostgreSQL 16. It checks the migration and sends the 35
integration test results to the unified summary as `postgres.xml`.
Run this suite explicitly. The default pytest command covers the 228
backend cases separately.

Do not downgrade a database whose contents you need to keep.
Downgrading to `0001` drops users and memberships. Downgrading to
`base` also drops sites and companies.

## Invariants

- Company names need not be unique. Use the generated UUID for identity.
- A site must belong to an existing company. The code is unique within
  its company. Use uppercase letters, digits, underscores and hyphens.
  The first character must be a letter or digit.
- Companies with sites cannot be deleted. Prefer deactivation for
  ordinary operations. Active status alone does not enforce access.
- Future site-owned records should reference the company and site pair.
  Add fiscal profiles, roles, a restricted runtime role and row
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
