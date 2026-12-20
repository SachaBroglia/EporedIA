"""Company, site, user, membership and scoped role records."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Metadata for Alembic."""


class Entity:
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(sa.String(200))
    active: Mapped[bool] = mapped_column(server_default=sa.true())
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class Company(Entity, Base):
    __tablename__ = "companies"
    __table_args__ = (
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_companies_name"),
    )


class Site(Entity, Base):
    __tablename__ = "sites"
    __table_args__ = (
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_sites_name"),
        sa.CheckConstraint("code ~ '^[A-Z0-9][A-Z0-9_-]*$'", name="ck_sites_code"),
        sa.UniqueConstraint("company_id", "code", name="uq_sites_company_code"),
        sa.UniqueConstraint("company_id", "id", name="uq_sites_company_id"),
    )
    company_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("companies.id", ondelete="RESTRICT")
    )
    code: Mapped[str] = mapped_column(sa.String(32))


class User(Entity, Base):
    """One local profile per verified identity. Names can be shared."""

    __tablename__ = "users"
    __table_args__ = (
        sa.UniqueConstraint("issuer", "subject", name="uq_users_identity"),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_users_name"),
        sa.CheckConstraint("issuer ~ '[^[:space:]]'", name="ck_users_issuer"),
        sa.CheckConstraint("subject ~ '[^[:space:]]'", name="ck_users_subject"),
        sa.CheckConstraint("language IN ('it', 'en')", name="ck_users_language"),
    )
    issuer: Mapped[str] = mapped_column(sa.String(512, collation="C"))
    subject: Mapped[str] = mapped_column(sa.String(255, collation="C"))
    language: Mapped[str] = mapped_column(sa.String(2), server_default="it")
    auth_revision: Mapped[UUID] = mapped_column(
        server_default=sa.text("gen_random_uuid()"), server_onupdate=sa.FetchedValue()
    )


class Membership(Base):
    """Independent status for each company and user pair."""

    __tablename__ = "memberships"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'suspended')",
            name="ck_memberships_status",
        ),
        sa.Index("ix_memberships_user", "user_id"),
    )
    company_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("companies.id", ondelete="RESTRICT"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    status: Mapped[str] = mapped_column(sa.String(16), server_default="pending")
    access_revision: Mapped[UUID] = mapped_column(
        server_default=sa.text("gen_random_uuid()"), server_onupdate=sa.FetchedValue()
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class Role(Base):
    """Company-defined role with no permissions by default."""

    __tablename__ = "roles"
    __table_args__ = (
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_roles_name"),
        sa.UniqueConstraint("company_id", "id", name="uq_roles_company_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_roles_company_name"),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    company_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("companies.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(sa.String(200))


class Permission(Base):
    """Stable action codes populated by migrations, not administrators."""

    __tablename__ = "permissions"
    __table_args__ = (
        sa.CheckConstraint(
            "code ~ '^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+$'",
            name="ck_permissions_code",
        ),
    )
    code: Mapped[str] = mapped_column(sa.String(80, collation="C"), primary_key=True)


class RolePermission(Base):
    """An explicit permission of a role in the same company."""

    __tablename__ = "role_permissions"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["company_id", "role_id"],
            ["roles.company_id", "roles.id"],
            ondelete="RESTRICT",
            name="fk_role_permissions_role",
        ),
    )
    company_id: Mapped[UUID] = mapped_column(primary_key=True)
    role_id: Mapped[UUID] = mapped_column(primary_key=True)
    permission_code: Mapped[str] = mapped_column(
        sa.ForeignKey("permissions.code", ondelete="RESTRICT"), primary_key=True
    )


class RoleAssignment(Base):
    """One role assigned to a membership at company or site scope."""

    __tablename__ = "role_assignments"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["company_id", "role_id"],
            ["roles.company_id", "roles.id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_role",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["memberships.company_id", "memberships.user_id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_membership",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_site",
        ),
        sa.CheckConstraint(
            "(scope = 'company' AND site_id IS NULL) OR "
            "(scope = 'site' AND site_id IS NOT NULL)",
            name="ck_role_assignments_scope",
        ),
        sa.Index(
            "uq_role_assignments_company",
            "company_id",
            "user_id",
            "role_id",
            unique=True,
            postgresql_where=sa.text("scope = 'company'"),
        ),
        sa.Index(
            "uq_role_assignments_site",
            "company_id",
            "user_id",
            "role_id",
            "site_id",
            unique=True,
            postgresql_where=sa.text("scope = 'site'"),
        ),
        sa.Index("ix_role_assignments_role", "company_id", "role_id"),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    company_id: Mapped[UUID]
    user_id: Mapped[UUID]
    role_id: Mapped[UUID]
    scope: Mapped[str] = mapped_column(sa.String(16))
    site_id: Mapped[UUID | None]


class LoginAttempt(Base):
    """Short-lived server-side login values, never directly readable by runtime."""

    __tablename__ = "auth_login_attempts"
    __table_args__ = (
        sa.CheckConstraint(
            "octet_length(state_hash) = 32 AND octet_length(browser_hash) = 32",
            name="ck_auth_login_hashes",
        ),
        sa.CheckConstraint(
            "nonce ~ '^[A-Za-z0-9_-]{43}$' AND code_verifier ~ '^[A-Za-z0-9_-]{43}$'",
            name="ck_auth_login_values",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_login_expiry"),
        sa.Index("ix_auth_login_expiry", "expires_at"),
    )

    state_hash: Mapped[bytes] = mapped_column(sa.LargeBinary, primary_key=True)
    browser_hash: Mapped[bytes] = mapped_column(sa.LargeBinary)
    nonce: Mapped[str] = mapped_column(sa.String(43))
    code_verifier: Mapped[str] = mapped_column(sa.String(43))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class AuthSession(Base):
    """The selected company and revision are snapshots, never grants."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name="ck_auth_session_hash"
        ),
        sa.CheckConstraint(
            "created_at <= last_seen_at AND last_seen_at <= expires_at "
            "AND created_at < expires_at",
            name="ck_auth_session_times",
        ),
        sa.CheckConstraint(
            "(selected_company_id IS NULL) = (selected_revision IS NULL)",
            name="ck_session_selection",
        ),
        sa.Index("ix_auth_session_user", "user_id"),
        sa.Index("ix_auth_session_expiry", "expires_at"),
    )

    token_hash: Mapped[bytes] = mapped_column(sa.LargeBinary, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="RESTRICT")
    )
    user_revision: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    context_id: Mapped[UUID] = mapped_column(
        server_default=sa.text("gen_random_uuid()")
    )
    selected_company_id: Mapped[UUID | None]
    selected_revision: Mapped[UUID | None]
