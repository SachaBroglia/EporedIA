"""Company membership checks for internal callers with a verified user ID."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.models import Company, Membership, User


def active_membership_revision(
    session: Session, *, user_id: UUID, company_id: UUID
) -> UUID | None:
    """Return the current revision only for an active user, company and link.

    This lookup neither authenticates the caller nor grants any business action.
    Select a scalar from the database, avoiding stale ORM identity map values.
    """
    statement = (
        sa.select(Membership.access_revision)
        .join(User, User.id == Membership.user_id)
        .join(Company, Company.id == Membership.company_id)
        .where(
            Membership.user_id == user_id,
            Membership.company_id == company_id,
            Membership.status == "active",
            User.active.is_(True),
            Company.active.is_(True),
        )
    )
    return session.scalar(statement)
