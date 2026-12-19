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
  check) ;;
  *) echo 'Usage: bash scripts/dev_database.sh [check|stop]' >&2; exit 2 ;;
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
        db.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
            sql.Identifier(database)))
PY
export EPOREDIA_DATABASE_URL="postgresql+psycopg://eporedia_dev_owner:$(cat "$state/eporedia_dev_owner.key")@127.0.0.1:$port/eporedia_dev"
export EPOREDIA_TEST_DATABASE_URL="postgresql+psycopg://eporedia_test_owner:$(cat "$state/eporedia_test_owner.key")@127.0.0.1:$port/eporedia_test"
python -m alembic upgrade head
python -m alembic current
python -m alembic check
python -m pytest -q tests/postgres_checks.py
