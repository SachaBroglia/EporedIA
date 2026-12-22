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


def record_archive_access(
    engine: Engine,
    token: str,
    context: UUID,
    action: str,
    *,
    denied: bool = False,
    site: UUID | None = None,
    versions: tuple[tuple[UUID, UUID], ...] = (),
) -> None:
    """Commit a complete release decision or withhold the entire response."""
    if denied:
        if site is not None or versions:
            raise ValueError("A denial must not identify an unverified resource.")
    elif action == "archive.list":
        if versions:
            raise ValueError("Catalog results are audited once per page.")
    elif not (
        (action == "archive.download" and len(versions) == 1)
        or (action == "archive.ask" and 1 <= len(versions) <= 2)
    ):
        raise ValueError("Invalid archive operation.")

    with verified_session(engine, token) as (session, digest, _):
        session.execute(sa.text("SET LOCAL statement_timeout = '5s'"))
        for document, version in versions or ((None, None),):
            recorded = session.scalar(
                sa.text("""
                    SELECT audit_archive_event(
                        :token, :context, :action, :denied, :site, :document, :version
                    )
                """),
                {
                    "token": digest,
                    "context": context,
                    "action": action,
                    "denied": denied,
                    "site": site,
                    "document": document,
                    "version": version,
                },
            )
            if recorded is not True:
                # A stale context cannot attribute a denial to a different
                # company. A rejected release rolls back all earlier rows.
                if denied:
                    return
                raise PermissionError


def record_business_access(
    engine: Engine, token: str, context: UUID, action: str, *, denied: bool = False
) -> None:
    """Commit a scoped decision before releasing the protected JSON response."""
    with verified_session(engine, token) as (session, digest, _):
        session.execute(sa.text("SET LOCAL statement_timeout = '5s'"))
        recorded = session.scalar(
            sa.text("SELECT audit_business_event(:token, :context, :action, :denied)"),
            {"token": digest, "context": context, "action": action, "denied": denied},
        )
        if recorded is not True and not denied:
            raise PermissionError
