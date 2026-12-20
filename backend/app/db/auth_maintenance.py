"""Narrow maintenance operations using the restricted runtime connection."""

from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.db.runtime import verify_runtime


@dataclass(frozen=True, slots=True)
class PurgeCounts:
    attempts_deleted: int
    sessions_deleted: int


def purge_authentication(engine: Engine) -> PurgeCounts:
    """Commit a bounded batch of terminal auth rows; return only counts."""
    with Session(engine) as session, session.begin():
        # Bound database execution/lock waits for the maintenance operation.
        # Transaction-local settings are reverted when the connection returns.
        session.execute(sa.text("SET LOCAL statement_timeout = '5s'"))
        session.execute(sa.text("SET LOCAL lock_timeout = '1s'"))
        verify_runtime(session)
        row = session.execute(sa.text("SELECT * FROM auth_purge_expired()")).one()
        return PurgeCounts(row.attempts_deleted, row.sessions_deleted)
