"""Release a stored version only after authorization and full verification."""

from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from backend.app.archive.catalog import _require_read, _selected
from backend.app.archive.storage import (
    ArchiveIntegrityError,
    ArchiveObject,
    ArchiveStore,
    ContentInfo,
)
from backend.app.db.authorization import authorized_action_revision
from backend.app.db.business_access import verified_session
from backend.app.db.models import ArchiveDocument, ArchiveVersion
from backend.app.db.runtime import bind_tenant

EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


@dataclass(frozen=True, slots=True)
class DownloadDecision:
    user: UUID
    company: UUID
    revision: UUID
    document: UUID
    version: UUID
    site: UUID | None
    content_type: str
    content: ContentInfo

    @property
    def filename(self):
        return f"document-{self.version}.{EXTENSIONS[self.content_type]}"


def _require_download(session, user, selected, site, *, for_question):
    _require_read(session, user, selected, site)
    permissions = ["archive.download"]
    if for_question:
        permissions.extend(("archive.ask", "documents.ask"))
    for permission in permissions:
        revision = authorized_action_revision(
            session,
            user_id=user,
            company_id=selected.company_id,
            permission=permission,
            scope="company" if site is None else "site",
            site_id=site,
        )
        if revision != selected.selected_revision:
            raise PermissionError


def version_decision(
    engine, token, context, site, document, version, *, for_question=False
):
    with verified_session(engine, token) as (session, digest, user):
        session.execute(sa.text("SELECT set_config('statement_timeout', '5000', true)"))
        selected = _selected(session, digest, context)
        bind_tenant(session, user_id=user, company_id=selected.company_id)
        _require_download(session, user, selected, site, for_question=for_question)
        d, v = ArchiveDocument, ArchiveVersion
        statement = (
            sa.select(d.site_id, v.content_type, v.byte_size, v.sha256_digest)
            .select_from(d)
            .join(v, sa.and_(v.document_id == d.id, v.company_id == d.company_id))
            .where(
                d.company_id == selected.company_id,
                d.id == document,
                v.id == version,
                v.storage_state == "ready",
            )
        )
        if site is not None:
            statement = statement.where(d.site_id == site)
        row = session.execute(statement).one_or_none()
        if row is None or row.content_type not in EXTENSIONS:
            raise PermissionError
        if _selected(session, digest, context) != selected:
            raise PermissionError
        _require_download(session, user, selected, site, for_question=for_question)
        return DownloadDecision(
            user,
            selected.company_id,
            selected.selected_revision,
            document,
            version,
            row.site_id,
            row.content_type,
            ContentInfo(row.byte_size, bytes(row.sha256_digest)),
        )


def download_document(
    engine: Engine,
    store: ArchiveStore,
    token: str,
    context: UUID,
    site: UUID | None,
    document: UUID,
    version: UUID,
) -> tuple[DownloadDecision, bytes]:
    """No connection is held across encrypted storage I/O."""
    decision = version_decision(engine, token, context, site, document, version)
    data = verified_bytes(store, decision)
    if version_decision(engine, token, context, site, document, version) != decision:
        raise PermissionError
    return decision, data


def verified_bytes(store: ArchiveStore, decision: DownloadDecision) -> bytes:
    data = store.read(
        ArchiveObject(decision.company, decision.version), decision.content
    )
    if (
        not isinstance(data, bytes)
        or len(data) != decision.content.byte_size
        or sha256(data).digest() != decision.content.sha256_digest
    ):
        raise ArchiveIntegrityError
    return data
