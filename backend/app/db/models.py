"""Company, site, user, membership and scoped role records."""

from datetime import date, datetime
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


class ArchiveDocument(Base):
    """Logical document; business content and file bytes are separate."""

    __tablename__ = "archive_documents"
    __table_args__ = (
        sa.UniqueConstraint("company_id", "id", name="uq_archive_documents_company_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_archive_documents_site",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "created_by"],
            ["memberships.company_id", "memberships.user_id"],
            name="fk_archive_documents_creator",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name="ck_archive_documents_title"),
        sa.CheckConstraint(
            "category ~ '^[a-z][a-z0-9_]*$'", name="ck_archive_documents_category"
        ),
        sa.Index("ix_archive_documents_date", "company_id", "document_date", "id"),
        sa.Index("ix_archive_documents_site", "company_id", "site_id"),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    company_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("companies.id", ondelete="RESTRICT")
    )
    site_id: Mapped[UUID | None]
    created_by: Mapped[UUID]
    title: Mapped[str] = mapped_column(sa.String(200))
    category: Mapped[str] = mapped_column(sa.String(40))
    document_date: Mapped[date | None] = mapped_column(sa.Date)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class ArchiveVersion(Base):
    """Version metadata and content identity; never a client-supplied path."""

    __tablename__ = "archive_versions"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["company_id", "document_id"],
            ["archive_documents.company_id", "archive_documents.id"],
            name="fk_archive_versions_document",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "created_by"],
            ["memberships.company_id", "memberships.user_id"],
            name="fk_archive_versions_creator",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id",
            "document_id",
            "version_number",
            name="uq_archive_versions_number",
        ),
        sa.UniqueConstraint(
            "created_by", "upload_request_id", name="uq_archive_versions_upload_request"
        ),
        sa.CheckConstraint("version_number > 0", name="ck_archive_versions_number"),
        sa.CheckConstraint(
            "original_filename ~ '[^[:space:]]' "
            "AND original_filename NOT IN ('.', '..') "
            "AND position('/' in original_filename) = 0 "
            "AND position(chr(92) in original_filename) = 0 "
            "AND original_filename !~ '[[:cntrl:]]'",
            name="ck_archive_versions_filename",
        ),
        sa.CheckConstraint(
            "content_type ~ '^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$'",
            name="ck_archive_versions_content_type",
        ),
        sa.CheckConstraint("byte_size > 0", name="ck_archive_versions_size"),
        sa.CheckConstraint(
            "octet_length(sha256_digest) = 32", name="ck_archive_versions_digest"
        ),
        sa.CheckConstraint(
            "storage_state IN ('pending', 'ready', 'failed')",
            name="ck_archive_versions_state",
        ),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    company_id: Mapped[UUID]
    document_id: Mapped[UUID]
    created_by: Mapped[UUID]
    version_number: Mapped[int]
    upload_request_id: Mapped[UUID | None]
    original_filename: Mapped[str] = mapped_column(sa.String(255))
    content_type: Mapped[str] = mapped_column(sa.String(127))
    byte_size: Mapped[int] = mapped_column(sa.BigInteger)
    sha256_digest: Mapped[bytes] = mapped_column(sa.LargeBinary)
    storage_state: Mapped[str] = mapped_column(sa.String(16), server_default="pending")
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class AuditEvent(Base):
    """Private history. Identifiers remain stable after source rows disappear."""

    __tablename__ = "audit_events"
    __table_args__ = (
        sa.CheckConstraint(
            "(action = 'company.select' AND outcome = 'success' AND site_id IS NULL "
            "AND resource_id = company_id) OR "
            "(action = 'archive.ready' AND outcome = 'success') OR "
            "(action = 'audit.read' AND outcome IN ('success','denied') "
            "AND site_id IS NULL AND resource_id = company_id) OR "
            "(action = 'archive.list' AND outcome = 'success' AND resource_id = company_id) OR "
            "(action IN ('archive.download','archive.ask') AND outcome = 'success') OR "
            "(action IN ('archive.list','archive.download','archive.ask','archive.upload',"
            "'archive.read_check','archive.upload_check') AND outcome = 'denied' "
            "AND resource_id = company_id AND site_id IS NULL) OR "
            "(action IN ('assistant.generate','documents.upload','documents.ask') "
            "AND outcome IN ('success','denied') AND resource_id = company_id AND site_id IS NULL) OR "
            "(action IN ('assistant.check','documents.upload_check','documents.ask_check','company.select') "
            "AND outcome = 'denied' AND resource_id = company_id AND site_id IS NULL)",
            name="ck_audit_event_shape",
        ),
        sa.Index("ix_audit_company_time", "company_id", "occurred_at", "id"),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()")
    )
    company_id: Mapped[UUID]
    site_id: Mapped[UUID | None]
    user_id: Mapped[UUID]
    action: Mapped[str] = mapped_column(sa.String(40))
    outcome: Mapped[str] = mapped_column(sa.String(12))
    resource_id: Mapped[UUID]
    agent_id: Mapped[UUID | None]
    delegation_id: Mapped[UUID | None]
    draft_id: Mapped[UUID | None]
    approval_id: Mapped[UUID | None]


class AuthenticationEvent(Base):
    """Private security history independent of tenant activity and session expiry."""

    __tablename__ = "auth_events"
    __table_args__ = (
        sa.CheckConstraint(
            "(action IN ('login.started','callback.failed') AND user_id IS NULL) OR "
            "(action IN ('session.issued','session.revoked') AND user_id IS NOT NULL)",
            name="ck_auth_event_shape",
        ),
        sa.Index("ix_auth_events_time", "occurred_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()")
    )
    action: Mapped[str] = mapped_column(sa.String(32))
    user_id: Mapped[UUID | None]
