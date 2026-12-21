"""Read-only, session-bound archive catalog with bounded keyset pagination."""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.archive.ingress import unique_object
from backend.app.db.authorization import authorized_action_revision
from backend.app.db.business_access import verified_session
from backend.app.db.models import ArchiveDocument, ArchiveVersion
from backend.app.db.runtime import bind_tenant

MAX_CATALOG_BODY = 4096
MAX_PAGE_SIZE = 50


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value
    ):
        raise ValueError
    return date.fromisoformat(value)


@dataclass(frozen=True, slots=True)
class Cursor:
    date: date | None
    id: UUID


@dataclass(frozen=True, slots=True)
class CatalogQuery:
    search: str = ""
    category: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    limit: int = 25
    before: Cursor | None = None

    @classmethod
    def from_json(cls, raw: bytes | bytearray):
        """Strict schema: no caller-claimed company, identity or SQL fragment."""
        if not 1 <= len(raw) <= MAX_CATALOG_BODY:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or set(data) - {
            "search",
            "category",
            "date_from",
            "date_to",
            "limit",
            "before",
        }:
            raise ValueError
        search = data.get("search", "")
        if (
            not isinstance(search, str)
            or len(search) > 120
            or any(unicodedata.category(char) in ("Cc", "Cs") for char in search)
        ):
            raise ValueError
        category = data.get("category")
        if category is not None and (
            not isinstance(category, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", category)
        ):
            raise ValueError
        start = _date(data["date_from"]) if data.get("date_from") is not None else None
        end = _date(data["date_to"]) if data.get("date_to") is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError
        limit = data.get("limit", 25)
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
            raise ValueError
        before = None
        if data.get("before") is not None:
            value = data["before"]
            if (
                not isinstance(value, dict)
                or set(value) != {"date", "id"}
                or not isinstance(value["id"], str)
            ):
                raise ValueError
            identifier = UUID(value["id"])
            if str(identifier) != value["id"]:
                raise ValueError
            before = Cursor(
                _date(value["date"]) if value["date"] is not None else None, identifier
            )
        return cls(search.strip(), category, start, end, limit, before)


def _selected(session: Session, digest: bytes, context: UUID):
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
    return row


def _require_read(session: Session, user: UUID, row, site: UUID | None) -> None:
    revision = authorized_action_revision(
        session,
        user_id=user,
        company_id=row.company_id,
        permission="archive.read",
        scope="company" if site is None else "site",
        site_id=site,
    )
    if revision != row.selected_revision:
        raise PermissionError


def authorize_archive_read(
    engine: Engine, token: str, context: UUID, site: UUID | None
):
    """Early bodyless decision; upload permission is deliberately unnecessary."""
    with verified_session(engine, token) as (session, digest, user):
        row = _selected(session, digest, context)
        bind_tenant(session, user_id=user, company_id=row.company_id)
        _require_read(session, user, row, site)


def _statement(company: UUID, site: UUID | None, query: CatalogQuery):
    d, v = ArchiveDocument, ArchiveVersion
    latest = (
        sa.select(
            v.id.label("version_id"),
            v.version_number,
            v.original_filename,
            v.content_type,
            v.byte_size,
        )
        .where(
            v.company_id == d.company_id,
            v.document_id == d.id,
            v.storage_state == "ready",
        )
        .order_by(v.version_number.desc())
        .limit(1)
        .correlate(d)
        .lateral("latest_ready")
    )
    statement = (
        sa.select(
            d.id.label("document_id"),
            d.title,
            d.category,
            d.document_date,
            d.site_id,
            latest.c.version_id,
            latest.c.version_number,
            latest.c.original_filename,
            latest.c.content_type,
            latest.c.byte_size,
        )
        .select_from(d)
        .join(latest, sa.true())
        .where(d.company_id == company)
    )
    if site is not None:
        statement = statement.where(d.site_id == site)
    if query.search:
        statement = statement.where(
            sa.or_(
                d.title.icontains(query.search, autoescape=True),
                latest.c.original_filename.icontains(query.search, autoescape=True),
            )
        )
    if query.category is not None:
        statement = statement.where(d.category == query.category)
    if query.date_from is not None:
        statement = statement.where(d.document_date >= query.date_from)
    if query.date_to is not None:
        statement = statement.where(d.document_date <= query.date_to)
    if query.before is not None:
        before = query.before
        if before.date is None:
            statement = statement.where(d.document_date.is_(None), d.id < before.id)
        else:
            statement = statement.where(
                sa.or_(
                    d.document_date < before.date,
                    sa.and_(d.document_date == before.date, d.id < before.id),
                    d.document_date.is_(None),
                )
            )
    return statement.order_by(d.document_date.desc().nulls_last(), d.id.desc()).limit(
        query.limit + 1
    )


def list_documents(
    engine: Engine, token: str, context: UUID, site: UUID | None, query: CatalogQuery
) -> dict:
    """Return one page of ready metadata under RLS; never read encrypted bytes."""
    with verified_session(engine, token) as (session, digest, user):
        session.execute(sa.text("SELECT set_config('statement_timeout', '5000', true)"))
        selected = _selected(session, digest, context)
        bind_tenant(session, user_id=user, company_id=selected.company_id)
        _require_read(session, user, selected, site)
        rows = session.execute(_statement(selected.company_id, site, query)).all()
        # Detect a changed membership, grant, active site, or selected context
        # while the query was running before returning any result.
        if _selected(session, digest, context) != selected:
            raise PermissionError
        _require_read(session, user, selected, site)
        page = rows[: query.limit]
        documents = [
            {
                "document_id": str(row.document_id),
                "title": row.title,
                "category": row.category,
                "document_date": (
                    row.document_date.isoformat() if row.document_date else None
                ),
                "site_id": str(row.site_id) if row.site_id is not None else None,
                "version_id": str(row.version_id),
                "version_number": row.version_number,
                "original_filename": row.original_filename,
                "content_type": row.content_type,
                "byte_size": row.byte_size,
            }
            for row in page
        ]
        cursor = None
        if len(rows) > query.limit:
            cursor = {
                "date": documents[-1]["document_date"],
                "id": documents[-1]["document_id"],
            }
        return {
            "company_id": str(selected.company_id),
            "documents": documents,
            "next_cursor": cursor,
        }
