#!/usr/bin/env bash
# Development only. Use from the repository root with the Python venv active.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
state="$HOME/.local/share/eporedia/dev-postgres"
data="$state/data"
port=55435
mkdir -p "$state"
chmod 700 "$state"

# Match the existing cluster major version on Debian and Ubuntu.
major='*'
if [[ -f "$data/PG_VERSION" ]]; then major=$(cat "$data/PG_VERSION"); fi
if ! command -v pg_ctl >/dev/null; then
    bin=$(find /usr/lib/postgresql -path "*/$major/bin/pg_ctl" 2>/dev/null | sort -V | tail -1 || true)
    if [[ -z "$bin" ]]; then
        echo 'PostgreSQL server binaries missing. See docs/database.md.' >&2
        exit 1
    fi
    export PATH="$(dirname "$bin"):$PATH"
fi

case "${1:-check}" in
  stop)
    if [[ -s "$data/PG_VERSION" ]] && pg_ctl -D "$data" status >/dev/null; then
        pg_ctl -D "$data" -w -m fast stop
    fi
    exit 0 ;;
  check|cache-live) ;;
  *) echo 'Usage: bash scripts/dev_database.sh [check|cache-live|stop]' >&2; exit 2 ;;
esac
python -c 'import alembic, psycopg, pytest, sqlalchemy'
if [[ ! -s "$data/PG_VERSION" ]]; then
    if [[ ! -s "$state/admin.key" ]]; then
        python -c 'import secrets; print(secrets.token_urlsafe(32))' > "$state/admin.key"
    fi
    initdb -D "$data" --encoding=UTF8 --locale=C --username=bootstrap \
        --auth=scram-sha-256 --pwfile="$state/admin.key" >/dev/null
fi
if ! pg_ctl -D "$data" status >/dev/null; then
    pg_ctl -D "$data" -l "$state/postgres.log" \
        -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories='' -p $port" -w start
fi
python - "$state" "$port" <<'PY'
from pathlib import Path
import secrets
import sys
import psycopg
from psycopg import sql

state = Path(sys.argv[1])
port = int(sys.argv[2])
with psycopg.connect(host="127.0.0.1", port=port, dbname="postgres",
                     user="bootstrap", password=(state / "admin.key").read_text().strip(),
                     connect_timeout=5, autocommit=True) as db:
    if Path(db.execute("SHOW data_directory").fetchone()[0]).resolve() != (state / "data").resolve():
        raise SystemExit("Unexpected cluster")
    for database in ("eporedia_dev", "eporedia_test"):
        role = database + "_owner"
        key = state / (role + ".key")
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
            pwd = secrets.token_urlsafe(32)
            key.write_text(pwd)
            db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(pwd)))
        if not db.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
            db.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(database), sql.Identifier(role)))
        db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
            sql.Identifier(database)))
        runtime = database + "_runtime"
        runtime_key = state / (runtime + ".key")
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (runtime,)).fetchone():
            pwd = secrets.token_urlsafe(32)
            runtime_key.write_text(pwd)
            db.execute(sql.SQL(
                "CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB "
                "NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
            ).format(sql.Identifier(runtime), sql.Literal(pwd)))
        if not runtime_key.is_file():
            raise SystemExit("Missing runtime key; inspect the development cluster.")
        safe = db.execute(
            """SELECT rolcanlogin AND NOT rolinherit AND NOT rolsuper
                    AND NOT rolcreatedb AND NOT rolcreaterole
                    AND NOT rolreplication AND NOT rolbypassrls
                    AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = rol.oid)
               FROM pg_roles AS rol WHERE rolname=%s""",
            (runtime,),
        ).fetchone()
        if safe != (True,):
            raise SystemExit("Unsafe existing development runtime role.")
        db.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
            sql.Identifier(database), sql.Identifier(runtime)))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.Identifier(runtime)))
PY
export EPOREDIA_DATABASE_URL="postgresql+psycopg://eporedia_dev_owner:$(cat "$state/eporedia_dev_owner.key")@127.0.0.1:$port/eporedia_dev"
export EPOREDIA_TEST_DATABASE_URL="postgresql+psycopg://eporedia_test_owner:$(cat "$state/eporedia_test_owner.key")@127.0.0.1:$port/eporedia_test"
export EPOREDIA_RUNTIME_DATABASE_URL="postgresql+psycopg://eporedia_dev_runtime:$(cat "$state/eporedia_dev_runtime.key")@127.0.0.1:$port/eporedia_dev"
export EPOREDIA_TEST_RUNTIME_DATABASE_URL="postgresql+psycopg://eporedia_test_runtime:$(cat "$state/eporedia_test_runtime.key")@127.0.0.1:$port/eporedia_test"
python -m alembic upgrade head
python -m alembic current
python -m alembic check
python - <<'PY'
from backend.app.db.connection import migration_engine
from backend.app.db.runtime import grant_runtime_reads, runtime_engine, verify_runtime
from sqlalchemy.orm import Session

engine = migration_engine()
with engine.begin() as conn:
    grant_runtime_reads(conn, schema="public", role="eporedia_dev_runtime")
engine.dispose()
runtime = runtime_engine()
try:
    with Session(runtime) as session:
        verify_runtime(session)
finally:
    runtime.dispose()
PY
if [[ "${1:-check}" == cache-live ]]; then
    EPOREDIA_ARCHIVE_CACHE_LIVE=1 python -m pytest -q tests/archive_cache_live_checks.py
else
    python -m pytest -q tests/postgres_checks.py
fi
