"""Authenticated private upload boundary. No access through the prototype API."""

import asyncio
import re
from uuid import UUID

import sqlalchemy as sa
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from backend.app.archive.ask import MAX_ASK_BODY, MAX_REPLY, ask_archive, parse_question
from backend.app.archive.catalog import (
    MAX_CATALOG_BODY,
    CatalogQuery,
    authorize_archive_read,
    list_documents,
)
from backend.app.archive.download import download_document
from backend.app.archive.ingress import (
    MAX_ENVELOPE_BYTES,
    UploadInputError,
    decode_envelope,
    inspect_content,
)
from backend.app.archive.storage import ArchiveStore
from backend.app.archive.workflow import store_new_document
from backend.app.db.audit import record_archive_access
from backend.app.db.authorization import authorized_action_revision
from backend.app.db.business_access import verified_session
from backend.app.db.runtime import bind_tenant


def authorize_archive_upload(
    engine: Engine, token: str, context: UUID, site: UUID | None
) -> None:
    """Early read-only grant check; the workflow rechecks before every write."""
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
        for permission in ("archive.read", "archive.upload"):
            revision = authorized_action_revision(
                session,
                user_id=user,
                company_id=row.company_id,
                permission=permission,
                scope="company" if site is None else "site",
                site_id=site,
            )
            if revision != row.selected_revision:
                raise PermissionError


async def read_envelope(
    request: Request, *, limit: int | None = None, timeout: int = 30
) -> bytearray:
    max_size = MAX_ENVELOPE_BYTES if limit is None else limit
    types = request.headers.getlist("content-type")
    if len(types) != 1 or types[0].lower() not in (
        "application/json",
        "application/json; charset=utf-8",
    ):
        raise UploadInputError(415)
    encodings = request.headers.getlist("content-encoding")
    if encodings and encodings != ["identity"]:
        raise UploadInputError(415)
    lengths = request.headers.getlist("content-length")
    length = None
    if lengths:
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            raise UploadInputError(400)
        length = int(lengths[0])
        if length > max_size:
            raise UploadInputError(413)
    body = bytearray()
    try:
        async with asyncio.timeout(timeout):
            async for chunk in request.stream():
                if len(body) + len(chunk) > max_size:
                    raise UploadInputError(413)
                body.extend(chunk)
    except TimeoutError:
        raise UploadInputError(408) from None
    except ClientDisconnect:
        raise UploadInputError(400) from None
    if length is not None and len(body) != length:
        raise UploadInputError(400)
    return body


def _optional_uuid(request: Request, name: str, *, required: bool = False):
    values = request.headers.getlist(name)
    if not values and not required:
        return None
    if len(values) != 1:
        raise UploadInputError(400)
    try:
        value = UUID(values[0])
        if str(value) != values[0]:
            raise ValueError
    except ValueError:
        raise UploadInputError(400) from None
    return value


def _save(engine, store, token, context, request_id, site, raw):
    metadata, content = decode_envelope(raw, site)
    inspect_content(metadata.content_type, content)
    return store_new_document(
        engine,
        store,
        token=token,
        context=context,
        request_id=request_id,
        metadata=metadata,
        content=content,
    )


async def archive_check(
    request: Request,
    engine: Engine,
    token: str,
    context: UUID,
) -> Response:
    """Check the original context and site without reading a request body."""
    try:
        site = _optional_uuid(request, "x-eporedia-site")
        await run_in_threadpool(authorize_archive_upload, engine, token, context, site)
    except UploadInputError as exc:
        return JSONResponse({"error": "Archive input refused."}, status_code=exc.status)
    return Response(status_code=204)


async def archive_upload(
    request: Request,
    engine: Engine,
    store: ArchiveStore,
    token: str,
    context: UUID,
) -> JSONResponse:
    try:
        site = _optional_uuid(request, "x-eporedia-site")
        request_id = _optional_uuid(request, "x-eporedia-request", required=True)
        await run_in_threadpool(authorize_archive_upload, engine, token, context, site)
        raw = await read_envelope(request)
        receipt = await run_in_threadpool(
            _save, engine, store, token, context, request_id, site, raw
        )
    except UploadInputError as exc:
        return JSONResponse({"error": "Archive input refused."}, status_code=exc.status)
    return JSONResponse(
        {
            "document_id": str(receipt.document_id),
            "version_id": str(receipt.version_id),
            "company_id": str(receipt.company_id),
            "request_id": str(receipt.request_id),
            "byte_size": receipt.content.byte_size,
            "state": "ready",
        }
    )


async def archive_read_check(
    request: Request, engine: Engine, token: str, context: UUID
) -> Response:
    try:
        site = _optional_uuid(request, "x-eporedia-site")
        await run_in_threadpool(authorize_archive_read, engine, token, context, site)
    except UploadInputError as exc:
        return JSONResponse({"error": "Archive input refused."}, status_code=exc.status)
    return Response(status_code=204)


async def archive_list(
    request: Request, engine: Engine, token: str, context: UUID
) -> Response:
    try:
        site = _optional_uuid(request, "x-eporedia-site")
        await run_in_threadpool(authorize_archive_read, engine, token, context, site)
        raw = await read_envelope(request, limit=MAX_CATALOG_BODY, timeout=10)
        try:
            query = CatalogQuery.from_json(raw)
        except (ValueError, TypeError, RecursionError):
            raise UploadInputError(400) from None
        result = await run_in_threadpool(
            list_documents, engine, token, context, site, query
        )
    except UploadInputError as exc:
        return JSONResponse({"error": "Archive input refused."}, status_code=exc.status)
    response = JSONResponse(result)
    await run_in_threadpool(
        record_archive_access, engine, token, context, "archive.list", site=site
    )
    return response


async def archive_download(
    request: Request, engine: Engine, store: ArchiveStore, token: str, context: UUID
) -> Response:
    """Bodyless POST, exact version, no partial or inline content."""
    try:
        lengths = request.headers.getlist("content-length")
        if (lengths and lengths != ["0"]) or any(
            key in request.headers
            for key in ("transfer-encoding", "content-encoding", "range", "if-range")
        ):
            raise UploadInputError(400)
        site = _optional_uuid(request, "x-eporedia-site")
        document = _optional_uuid(request, "x-eporedia-document", required=True)
        version = _optional_uuid(request, "x-eporedia-version", required=True)
        decision, data = await run_in_threadpool(
            download_document, engine, store, token, context, site, document, version
        )
    except UploadInputError as exc:
        return JSONResponse({"error": "Archive input refused."}, status_code=exc.status)
    response = Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{decision.filename}"',
            "X-Eporedia-Company": str(decision.company),
            "X-Eporedia-Document": str(decision.document),
            "X-Eporedia-Version": str(decision.version),
        },
    )
    await run_in_threadpool(
        record_archive_access,
        engine,
        token,
        context,
        "archive.download",
        site=site,
        versions=((decision.document, decision.version),),
    )
    return response


async def archive_ask(
    request: Request,
    engine: Engine,
    store: ArchiveStore,
    token: str,
    context: UUID,
    *,
    cache=None,
) -> Response:
    try:
        site = _optional_uuid(request, "x-eporedia-site")
        await run_in_threadpool(authorize_archive_read, engine, token, context, site)
        raw = await read_envelope(request, limit=MAX_ASK_BODY, timeout=10)
        question = parse_question(raw)
        answer = await run_in_threadpool(
            ask_archive, engine, store, token, context, site, question, cache=cache
        )
        response = JSONResponse(answer)
        if len(response.body) > MAX_REPLY:
            raise UploadInputError(503)
        await run_in_threadpool(
            record_archive_access,
            engine,
            token,
            context,
            "archive.ask",
            site=site,
            versions=question.versions,
        )
        return response
    except UploadInputError as exc:
        return JSONResponse(
            {"error": "Archive request refused."}, status_code=exc.status
        )
