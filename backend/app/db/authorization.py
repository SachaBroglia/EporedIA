"""Internal, database-backed scoped permission decisions for verified identities."""

from typing import Literal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.models import (
    Company,
    Membership,
    RoleAssignment,
    RolePermission,
    Site,
    User,
)


def authorized_action_revision(
    session: Session,
    *,
    user_id: UUID,
    company_id: UUID,
    permission: str,
    scope: Literal["company", "site"],
    site_id: UUID | None = None,
) -> UUID | None:
    """Return the current membership revision only when the action is allowed.

    The caller must supply a verified identity and the actual resource scope,
    not untrusted fields that claim a particular company's ownership.
    No session authentication or workflow approval is performed here.
    Evaluate a fresh decision in the transaction that uses it; do not cache it.
    """
    if not isinstance(user_id, UUID) or not isinstance(company_id, UUID):
        return None
    if not isinstance(permission, str) or not 1 <= len(permission) <= 80:
        return None
    if scope == "company" and site_id is None:
        assignment_scope = RoleAssignment.scope == "company"
        valid_site = sa.true()
    elif scope == "site" and isinstance(site_id, UUID):
        assignment_scope = sa.or_(
            RoleAssignment.scope == "company",
            sa.and_(RoleAssignment.scope == "site", RoleAssignment.site_id == site_id),
        )
        valid_site = (
            sa.select(Site.id)
            .where(
                Site.id == site_id, Site.company_id == company_id, Site.active.is_(True)
            )
            .exists()
        )
    else:
        return None

    # Action and scope must match on the SAME assignment. Never combine
    # a company-wide read role with a site-only write role.
    grant = (
        sa.select(RoleAssignment.id)
        .join(
            RolePermission,
            sa.and_(
                RolePermission.company_id == RoleAssignment.company_id,
                RolePermission.role_id == RoleAssignment.role_id,
            ),
        )
        .where(
            RoleAssignment.company_id == Membership.company_id,
            RoleAssignment.user_id == Membership.user_id,
            RolePermission.permission_code == permission,
            assignment_scope,
        )
        .exists()
    )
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
            valid_site,
            grant,
        )
    )
    return session.scalar(statement)
