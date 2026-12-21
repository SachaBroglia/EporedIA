"""Session-bound company selection and live company-wide access checks."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.auth.sessions import secret_digest
from backend.app.db.authorization import authorized_action_revision
from backend.app.db.models import Membership, RoleAssignment, RolePermission
from backend.app.db.runtime import bind_tenant, verify_runtime

# These operations consume temporary inputs and can return text or excerpts.
REQUIRED = {
    "/generate": ("assistant.generate",),
    "/documents/upload": ("documents.upload", "documents.read"),
    "/rag/ask": ("documents.upload", "documents.read", "documents.ask"),
}


class InvalidSession(Exception):
    """Missing, expired or revoked identity credential."""


@dataclass(frozen=True, slots=True)
class Decision:
    user_id: UUID
    company_id: UUID
    context_id: UUID
    revision: UUID
    operation: str


@contextmanager
def verified_session(
    engine: Engine, token: str
) -> Iterator[tuple[Session, bytes, UUID]]:
    """Hold a verified session only for a short database transaction."""
    digest = secret_digest(token)
    if digest is None:
        raise InvalidSession
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        # This update serializes switches and logout for one short decision.
        user = session.scalar(
            sa.text("SELECT auth_touch_session(:token)"), {"token": digest}
        )
        if user is None:
            raise InvalidSession
        yield session, digest, user


def company_options(engine: Engine, token: str) -> list[dict]:
    """Return only active choices for this session, without exposing revisions."""
    with verified_session(engine, token) as (session, digest, user):
        rows = session.execute(
            sa.text("SELECT * FROM auth_company_options(:token)"), {"token": digest}
        ).all()
        choices = []
        for row in rows:
            permissions = []
            if row.selected_revision is not None:
                bind_tenant(session, user_id=user, company_id=row.company_id)
                # Same assignment and company-wide scope. Exact revision prevents
                # a changed membership from supplying a new grant to an old context.
                permissions = list(
                    session.scalars(
                        sa.select(RolePermission.permission_code)
                        .join(
                            RoleAssignment,
                            sa.and_(
                                RoleAssignment.company_id == RolePermission.company_id,
                                RoleAssignment.role_id == RolePermission.role_id,
                            ),
                        )
                        .join(
                            Membership,
                            sa.and_(
                                Membership.company_id == RoleAssignment.company_id,
                                Membership.user_id == RoleAssignment.user_id,
                            ),
                        )
                        .where(
                            RoleAssignment.user_id == user,
                            RoleAssignment.company_id == row.company_id,
                            RoleAssignment.scope == "company",
                            Membership.status == "active",
                            Membership.access_revision == row.selected_revision,
                        )
                        .distinct()
                        .order_by(RolePermission.permission_code)
                    )
                )
            choices.append(
                {
                    "id": str(row.company_id),
                    "name": row.company_name,
                    "context": str(row.context_id),
                    "selected": row.selected_revision is not None,
                    "permissions": permissions,
                }
            )
        return choices


def select_company(engine: Engine, token: str, expected: UUID, company: UUID) -> UUID:
    """Compare and swap, including when reselecting the same company."""
    with verified_session(engine, token) as (session, digest, _):
        context = session.scalar(
            sa.text("SELECT auth_select_company(:token, :expected, :company)"),
            {"token": digest, "expected": expected, "company": company},
        )
        if context is None:
            raise PermissionError
        return context


def authorize(engine: Engine, token: str, context: UUID, path: str) -> Decision:
    """Check all grants under RLS. Release the connection before inference."""
    required = REQUIRED.get(path)
    if not required or not isinstance(context, UUID):
        raise PermissionError
    with verified_session(engine, token) as (session, digest, user):
        row = session.execute(
            sa.text("""
                SELECT company_id, selected_revision
                FROM auth_company_options(:token)
                WHERE context_id = :context AND selected_revision IS NOT NULL
            """),
            {"token": digest, "context": context},
        ).one_or_none()
        if row is None:
            raise PermissionError
        bind_tenant(session, user_id=user, company_id=row.company_id)
        for action in required:
            revision = authorized_action_revision(
                session,
                user_id=user,
                company_id=row.company_id,
                permission=action,
                scope="company",
            )
            if revision != row.selected_revision:
                raise PermissionError
        return Decision(user, row.company_id, context, row.selected_revision, path)
