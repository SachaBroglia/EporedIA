"""Resolve a previously verified OIDC identity, never an asserted browser identity."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.auth.oidc import VerifiedIdentity
from backend.app.db.runtime import verify_runtime


def resolve_verified_user(engine: Engine, identity: VerifiedIdentity) -> UUID | None:
    """Return only the active, pre-enrolled profile UUID for the exact identity.

    No account creation, email-based linking, membership access or session
    creation is performed. Call solely after the server's OIDC verification.
    """
    if not isinstance(identity, VerifiedIdentity):
        raise TypeError("A verified identity is required.")
    with Session(engine) as session:
        verify_runtime(session)
        return session.scalar(
            sa.text("SELECT resolve_verified_user(:issuer, :subject)"),
            {"issuer": identity.issuer, "subject": identity.subject},
        )
