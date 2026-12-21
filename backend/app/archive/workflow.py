"""Internal, session-bound new-document workflow (no HTTP or parsing yet)."""

import hmac
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from backend.app.archive.storage import (
    MAX_ARCHIVE_BYTES,
    ArchiveAlreadyExists,
    ArchiveIntegrityError,
    ArchiveObject,
    ArchiveStore,
    ContentInfo,
)
from backend.app.db.business_access import verified_session

_ALLOWED_MEDIA = {"application/pdf", "image/jpeg", "image/png"}


def _display_text(value: str, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= limit
        and bool(value.strip())
        and not any(unicodedata.category(char) == "Cc" for char in value)
    )


@dataclass(frozen=True, slots=True)
class UploadMetadata:
    """The trusted upload boundary must separately validate actual file content."""

    title: str
    category: str
    original_filename: str
    content_type: str
    site_id: UUID | None = None
    document_date: date | None = None

    def __post_init__(self):
        if not _display_text(self.title, 200):
            raise ValueError("Invalid archive title.")
        if not isinstance(self.category, str) or not re.fullmatch(
            r"[a-z][a-z0-9_]{0,39}", self.category
        ):
            raise ValueError("Invalid archive category.")
        if (
            not _display_text(self.original_filename, 255)
            or self.original_filename in (".", "..")
            or "/" in self.original_filename
            or "\\" in self.original_filename
        ):
            raise ValueError("Invalid archive filename.")
        if (
            not isinstance(self.content_type, str)
            or self.content_type not in _ALLOWED_MEDIA
        ):
            raise ValueError("Unsupported archive media type.")
        if self.site_id is not None and not isinstance(self.site_id, UUID):
            raise ValueError("Invalid archive site.")
        if self.document_date is not None and type(self.document_date) is not date:
            raise ValueError("Invalid archive document date.")


@dataclass(frozen=True, slots=True)
class ArchiveReceipt:
    """A confirmed archive version; never contains a filesystem path or key."""

    company_id: UUID
    document_id: UUID
    version_id: UUID
    request_id: UUID
    content: ContentInfo


@dataclass(frozen=True, slots=True)
class _Reservation:
    receipt: ArchiveReceipt
    state: str


def _reserve(
    engine: Engine,
    token: str,
    context: UUID,
    request_id: UUID,
    metadata: UploadMetadata,
    info: ContentInfo,
) -> _Reservation:
    with verified_session(engine, token) as (session, digest, _):
        row = session.execute(
            sa.text("""
                SELECT * FROM archive_reserve_upload(
                    :token, :context, :request, :site, :title, :category,
                    :document_date, :filename, :content_type, :size, :digest
                )
            """),
            {
                "token": digest,
                "context": context,
                "request": request_id,
                "site": metadata.site_id,
                "title": metadata.title,
                "category": metadata.category,
                "document_date": metadata.document_date,
                "filename": metadata.original_filename,
                "content_type": metadata.content_type,
                "size": info.byte_size,
                "digest": info.sha256_digest,
            },
        ).one_or_none()
        if row is None:
            # Do not distinguish a request-key collision in a different
            # company from an ordinary denied operation.
            raise PermissionError("Archive reservation denied.")
        if row.out_state not in ("pending", "ready"):
            raise RuntimeError("Unexpected archive reservation state.")
        return _Reservation(
            ArchiveReceipt(
                row.out_company_id,
                row.out_document_id,
                row.out_version_id,
                request_id,
                info,
            ),
            row.out_state,
        )


def _confirm(
    engine: Engine,
    token: str,
    context: UUID,
    metadata: UploadMetadata,
    receipt: ArchiveReceipt,
) -> None:
    with verified_session(engine, token) as (session, digest, _):
        ready = session.scalar(
            sa.text("""
                SELECT archive_confirm_upload(
                    :token, :context, :request, :site, :version, :size, :digest
                )
            """),
            {
                "token": digest,
                "context": context,
                "request": receipt.request_id,
                "site": metadata.site_id,
                "version": receipt.version_id,
                "size": receipt.content.byte_size,
                "digest": receipt.content.sha256_digest,
            },
        )
        if ready is not True:
            raise PermissionError("Archive confirmation denied.")


def store_new_document(
    engine: Engine,
    store: ArchiveStore,
    *,
    token: str,
    context: UUID,
    request_id: UUID,
    metadata: UploadMetadata,
    content: bytes,
) -> ArchiveReceipt:
    """Reserve, publish, verify, then confirm one new document.

    The browser boundary is not implemented here. The caller must pass the
    original session context, validated content and the same request UUID
    when explicitly retrying the same upload. Never retry under a newer
    company's context automatically. No SQL transaction spans filesystem
    operations. A failure leaves a pending reservation for safe recovery.
    """
    if not isinstance(context, UUID) or not isinstance(request_id, UUID):
        raise TypeError("Archive context and request UUIDs are required.")
    if not isinstance(metadata, UploadMetadata) or not isinstance(content, bytes):
        raise TypeError("Validated archive metadata and bytes are required.")
    if not 1 <= len(content) <= MAX_ARCHIVE_BYTES:
        raise ValueError("Invalid archive byte size.")
    info = ContentInfo(len(content), sha256(content).digest())
    reservation = _reserve(engine, token, context, request_id, metadata, info)
    receipt = reservation.receipt
    ref = ArchiveObject(receipt.company_id, receipt.version_id)
    if reservation.state == "pending":
        try:
            stored = store.put(ref, content)
        except ArchiveAlreadyExists:
            # A previous attempt may have completed the write before an
            # error or interruption. Verify the *same* immutable object.
            pass
        else:
            if stored != info:
                raise ArchiveIntegrityError("Archive verification failed.")
    # Verify a ready retry too: never silently repair a missing/corrupt
    # historical object with data from a new request.
    verified = store.read(ref, info)
    if not isinstance(verified, bytes) or len(verified) != info.byte_size:
        raise ArchiveIntegrityError("Archive verification failed.")
    if not hmac.compare_digest(sha256(verified).digest(), info.sha256_digest):
        raise ArchiveIntegrityError("Archive verification failed.")
    _confirm(engine, token, context, metadata, receipt)
    return receipt
