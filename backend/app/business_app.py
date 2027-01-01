"""Private company-aware HTTP boundary for the existing JSON business API."""

import asyncio
import os
from contextlib import asynccontextmanager, suppress
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.app.archive.config import load_archive_store
from backend.app.archive.http import (
    archive_ask,
    archive_check,
    archive_download,
    archive_list,
    archive_read_check,
    archive_upload,
)
from backend.app.archive.index_cache import ArchiveIndexCache
from backend.app.archive.storage import ArchiveStore
from backend.app.auth.admission import AuthAdmission, AuthOperation, RateLimited
from backend.app.auth.http import (
    SESSION_COOKIE,
    InvalidCookie,
    _read_cookie,
    _same_origin,
)
from backend.app.auth.provider import _https_origin
from backend.app.db.audit import (
    recent_activity,
    record_archive_access,
    record_business_access,
)
from backend.app.db.business_access import (
    REQUIRED,
    InvalidSession,
    authorize,
    company_options,
    select_company,
)
from backend.app.db.runtime import runtime_engine, verify_runtime

CONTEXT = "x-eporedia-context"
COMPANY = "x-eporedia-company"
BUSINESS_ACTION = {
    "/generate": ("assistant.generate", "assistant.check"),
    "/documents/upload": ("documents.upload", "documents.upload_check"),
    "/rag/ask": ("documents.ask", "documents.ask_check"),
}


def _uuid(request: Request, header: str) -> UUID:
    values = request.headers.getlist(header)
    if len(values) != 1:
        raise PermissionError
    try:
        value = UUID(values[0])
    except ValueError:
        raise PermissionError from None
    if str(value) != values[0]:
        raise PermissionError
    return value


def _error(status: int) -> JSONResponse:
    return JSONResponse({"error": "Business request refused."}, status_code=status)


def protect_business_api(
    api: FastAPI,
    engine: Engine,
    origin: str,
    *,
    archive_store: ArchiveStore | None = None,
) -> FastAPI:
    """Only serve the listed non-streaming operations through this listener."""
    host, port = _https_origin(origin)
    if origin != "https://" + host + ("" if port == 443 else f":{port}"):
        raise ValueError("An exact HTTPS origin is required.")
    admission = AuthAdmission()
    index_cache = ArchiveIndexCache()

    async def prune_indexes():
        while True:
            await asyncio.sleep(15)
            index_cache.prune()

    @asynccontextmanager
    async def lifespan(_app):
        cleanup = None
        try:
            with Session(engine) as session:
                verify_runtime(session)
            cleanup = asyncio.create_task(prune_indexes())
            yield
        finally:
            if cleanup is not None:
                cleanup.cancel()
                with suppress(asyncio.CancelledError):
                    await cleanup
            index_cache.clear()
            engine.dispose()

    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
    )

    @asynccontextmanager
    async def archive_operation(token, context, action, *, preflight=False):
        operation = AuthOperation.SESSION if preflight else AuthOperation.BUSINESS
        with admission.reserve(operation):
            try:
                yield
            except PermissionError:
                await run_in_threadpool(
                    record_archive_access, engine, token, context, action, denied=True
                )
                raise

    @asynccontextmanager
    async def business_operation(token, context, action, operation):
        with admission.reserve(operation):
            try:
                yield
            except PermissionError:
                await run_in_threadpool(
                    record_business_access, engine, token, context, action, denied=True
                )
                raise

    async def dispatch(request: Request, call_next):
        path = request.scope["path"]
        if request.scope.get("root_path") or request.scope["query_string"]:
            return _error(400)
        if path == "/health" and request.method == "GET":
            return await call_next(request)
        if request.method != "POST" or path not in (
            *REQUIRED,
            "/business/companies",
            "/business/select",
            "/business/check",
            "/audit/recent",
            "/archive/upload",
            "/archive/check",
            "/archive/read-check",
            "/archive/list",
            "/archive/download",
            "/archive/ask",
        ):
            return _error(404)
        if path.startswith("/archive/") and archive_store is None:
            return _error(404)
        if not _same_origin(request, origin):
            return _error(403)
        token = _read_cookie(request, SESSION_COOKIE)
        if token is None:
            return _error(401)
        if path == "/business/companies":
            with admission.reserve(AuthOperation.SESSION):
                choices = await run_in_threadpool(company_options, engine, token)
            return JSONResponse({"companies": choices})
        context = _uuid(request, CONTEXT)
        if path == "/business/select":
            company = _uuid(request, COMPANY)
            async with business_operation(
                token, context, "company.select", AuthOperation.SELECT_COMPANY
            ):
                new = await run_in_threadpool(
                    select_company, engine, token, context, company
                )
            return JSONResponse({"context": str(new)})
        if path == "/business/check":
            if COMPANY in request.headers:
                return _error(403)
            operations = request.headers.getlist("x-eporedia-operation")
            if len(operations) != 1 or operations[0] not in REQUIRED:
                return _error(403)
            async with business_operation(
                token, context, BUSINESS_ACTION[operations[0]][1], AuthOperation.SESSION
            ):
                await run_in_threadpool(
                    authorize, engine, token, context, operations[0]
                )
            return Response(status_code=204)
        if COMPANY in request.headers:
            return _error(403)
        if path == "/audit/recent":
            if (
                "x-eporedia-site" in request.headers
                or request.headers.get("content-length", "0") != "0"
                or "transfer-encoding" in request.headers
            ):
                return _error(400)
            with admission.reserve(AuthOperation.BUSINESS):
                events = await run_in_threadpool(
                    recent_activity, engine, token, context
                )
                return JSONResponse({"context": str(context), "events": events})
        if path == "/archive/read-check":
            async with archive_operation(
                token, context, "archive.read_check", preflight=True
            ):
                return await archive_read_check(request, engine, token, context)
        if path == "/archive/list":
            async with archive_operation(token, context, "archive.list"):
                return await archive_list(request, engine, token, context)
        if path == "/archive/ask":
            if os.getenv("EPOREDIA_ARCHIVE_AI_ENABLED") != "1":
                return _error(404)
            async with archive_operation(token, context, "archive.ask"):
                enabled = os.getenv("EPOREDIA_ARCHIVE_INDEX_CACHE") == "1"
                if not enabled:
                    index_cache.clear()
                return await archive_ask(
                    request,
                    engine,
                    archive_store,
                    token,
                    context,
                    cache=index_cache if enabled else None,
                )
        if path == "/archive/download":
            async with archive_operation(token, context, "archive.download"):
                return await archive_download(
                    request, engine, archive_store, token, context
                )
        if path == "/archive/check":
            async with archive_operation(
                token, context, "archive.upload_check", preflight=True
            ):
                return await archive_check(request, engine, token, context)
        if path == "/archive/upload":
            async with archive_operation(token, context, "archive.upload"):
                return await archive_upload(
                    request, engine, archive_store, token, context
                )
        # Admission runs before the inner app reads JSON or multipart input.
        action = BUSINESS_ACTION[path][0]
        async with business_operation(token, context, action, AuthOperation.BUSINESS):
            decision = await run_in_threadpool(authorize, engine, token, context, path)
            request.state.business = decision
            request.scope["headers"] = [
                (key, value)
                for key, value in request.scope["headers"]
                if key.lower() in (b"content-type", b"content-length", b"host")
            ]
            response = await call_next(request)
            # These endpoints produce complete JSON responses before the first
            # response header. No database connection is held across model work.
            current = await run_in_threadpool(authorize, engine, token, context, path)
            if current != decision:
                raise PermissionError
            if response.status_code >= 400:
                return _error(response.status_code)
            if (
                response.status_code != 200
                or response.headers.get("content-type") != "application/json"
            ):
                return _error(502)
            await run_in_threadpool(
                record_business_access, engine, token, context, action
            )
        return response

    @app.middleware("http")
    async def enforce(request: Request, call_next):
        try:
            response = await dispatch(request, call_next)
        except (InvalidSession, InvalidCookie):
            response = _error(401)
        except PermissionError:
            response = _error(403)
        except RateLimited as exc:
            response = _error(429)
            response.headers["Retry-After"] = str(exc.retry_after)
        except Exception:  # noqa: BLE001 - sanitize unexpected failures
            # Never include SQL, cookie contents, uploaded text or provider details.
            response = _error(503)
        response.headers["X-Eporedia-Protected"] = "1"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    app.mount("/", api)
    return app


def create_business_app() -> FastAPI:
    """Explicit deployment entry point with no unguarded fallback."""
    from backend.app.main import app

    return protect_business_api(
        app,
        runtime_engine(),
        os.getenv("EPOREDIA_AUTH_PUBLIC_ORIGIN", ""),
        archive_store=load_archive_store(os.environ),
    )
