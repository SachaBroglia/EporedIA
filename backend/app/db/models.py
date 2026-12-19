"""Organizations and locations. These tables do not grant user access."""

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
