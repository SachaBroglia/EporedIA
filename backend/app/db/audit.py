"""Small, company-wide review window for the trusted server only."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from backend.app.db.business_access import verified_session


def recent_activity(engine: Engine, token: str, context: UUID) -> list[dict]:
    """Use only the session's current selection. Never accept a target company."""
    if not isinstance(context, UUID):
        raise PermissionError
    with verified_session(engine, token) as (session, digest, _):
        result = session.scalar(
            sa.text("SELECT audit_recent(:digest, :context)"),
            {"digest": digest, "context": context},
        )
    # Commit any scoped denial before raising. Invalid contexts have no target.
    if result is None:
        raise PermissionError
    return result
