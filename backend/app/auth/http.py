"""Private, authentication-only HTTP surface for the future same-origin proxy."""

import logging
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from backend.app.auth.admission import AuthAdmission, AuthOperation, RateLimited
from backend.app.auth.provider import MAX_QUERY_LENGTH, LoginError, ProviderConfig
from backend.app.auth.sessions import LoginStart, SessionCredential, secret_digest

logger = logging.getLogger(__name__)

LOGIN_COOKIE = "__Host-eporedia-login"
SESSION_COOKIE = "__Host-eporedia-session"
LOGIN_MAX_AGE = 5 * 60
SESSION_MAX_AGE = 8 * 60 * 60
MAX_COOKIE_HEADER = 8192
_COOKIE_OPTIONS = {
    "path": "/",
    "secure": True,
    "httponly": True,
    "samesite": "lax",
}


class AuthUnavailable(Exception):
    """The service failed closed; do not disclose backend details."""


class InvalidCookie(Exception):
    """Ambiguous or malformed credential cookie."""


class AuthService(Protocol):
    """Trusted service contract; never accept an identity asserted by the browser."""

    def start(self) -> LoginStart: ...
    def complete(self, raw_query: str, browser_binding: str) -> SessionCredential: ...
    def identify(self, token: str) -> UUID | None: ...
    def revoke(self, token: str) -> bool: ...


def _public_routes(config: ProviderConfig) -> tuple[str, str]:
    """The trusted redirect URI defines the public origin and route prefix."""
    parts = urlsplit(config.redirect_uri)
    if parts.path not in ("/auth/callback", "/api/auth/callback"):
        raise ValueError("Configure the exact EporedIA authentication callback path.")
    origin = f"https://{parts.hostname}"
    if parts.port is not None and parts.port != 443:
        origin += f":{parts.port}"
    return origin, origin + parts.path.removesuffix("/callback")


def _same_origin(request: Request, origin: str) -> bool:
    # Only the trusted public origin is compared, not Host or Forwarded.
    # Require Origin even if the request has a matching Referer.
    fetch_site = request.headers.getlist("sec-fetch-site")
    return request.headers.getlist("origin") == [origin] and fetch_site in (
        [],
        ["same-origin"],
    )


def _read_cookie(request: Request, name: str) -> str | None:
    """Reject duplicate target cookies instead of choosing one arbitrarily."""
    headers = request.headers.getlist("cookie")
    if sum(map(len, headers)) > MAX_COOKIE_HEADER:
        raise InvalidCookie("Invalid authentication cookie.")
    values = []
    for header in headers:
        for field in header.split(";"):
            key, separator, value = field.strip().partition("=")
            if key.strip() == name:
                if not separator or secret_digest(value) is None:
                    raise InvalidCookie("Invalid authentication cookie.")
                values.append(value)
    if len(values) > 1:
        raise InvalidCookie("Invalid authentication cookie.")
    return values[0] if values else None


def _set_cookie(response: Response, name: str, token: str, max_age: int) -> None:
    if secret_digest(token) is None:
        raise AuthUnavailable("Authentication unavailable.")
    response.set_cookie(name, token, max_age=max_age, **_COOKIE_OPTIONS)


def _clear_cookie(response: Response, name: str) -> None:
    response.delete_cookie(name, **_COOKIE_OPTIONS)


def _unavailable() -> JSONResponse:
    return JSONResponse({"error": "Authentication unavailable."}, status_code=503)


def _throttled(retry_after: int) -> JSONResponse:
    return JSONResponse(
        {"error": "Too many authentication requests."},
        status_code=429,
        headers={"Retry-After": str(retry_after)},
    )


def _bad_request() -> JSONResponse:
    return JSONResponse({"error": "Invalid authentication request."}, status_code=400)


def _unauthenticated() -> JSONResponse:
    return JSONResponse({"authenticated": False}, status_code=401)


def create_auth_http_app(
    config: ProviderConfig,
    service: AuthService,
    *,
    lifespan=None,
    admission: AuthAdmission | None = None,
) -> FastAPI:
    """Only auth routes; no business or AI routes are included in this app.

    Designed to sit behind a private, trusted same-origin HTTPS proxy.
    Do not publish it directly until deployment protections are in place.
    """
    public_origin, public_auth_base = _public_routes(config)
    success_target = public_auth_base + "/session"
    failure_target = public_auth_base + "/failed"
    unavailable_target = public_auth_base + "/unavailable"
    throttled_target = public_auth_base + "/throttled"
    limiter = AuthAdmission() if admission is None else admission
    app = FastAPI(
        title="EporedIA Authentication",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def authentication_headers(request: Request, call_next):
        try:
            response = await call_next(request)
        except RateLimited as exc:
            if request.method == "GET" and request.scope["path"] == "/auth/callback":
                # Never leave a rejected callback code in a rendered error
                # page. The next attempt must use a fresh browser binding.
                response = RedirectResponse(throttled_target, status_code=303)
                _clear_cookie(response, LOGIN_COOKIE)
                response.headers["Retry-After"] = str(exc.retry_after)
            else:
                response = _throttled(exc.retry_after)
        except Exception:  # noqa: BLE001 - final HTTP error boundary
            # The auth surface must not emit exception details or request
            # secrets. Retain only a generic operational event.
            logger.error("Unexpected authentication service error.")
            response = (
                callback_unavailable()
                if request.method == "GET" and request.scope["path"] == "/auth/callback"
                else _unavailable()
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    def callback_failed() -> RedirectResponse:
        response = RedirectResponse(failure_target, status_code=303)
        _clear_cookie(response, LOGIN_COOKIE)
        return response

    def callback_unavailable() -> RedirectResponse:
        response = RedirectResponse(unavailable_target, status_code=303)
        _clear_cookie(response, LOGIN_COOKIE)
        return response

    @app.post("/auth/login")
    def begin(request: Request):
        if not _same_origin(request, public_origin):
            return JSONResponse({"error": "Forbidden origin."}, status_code=403)
        if request.scope["query_string"]:
            return _bad_request()
        try:
            # Even a new login must not accept ambiguous credential cookies.
            _read_cookie(request, LOGIN_COOKIE)
            _read_cookie(request, SESSION_COOKIE)
            with limiter.reserve(AuthOperation.LOGIN):
                started = service.start()
            base, separator, query = started.authorization_url.partition("?")
            if (
                base != config.authorization_endpoint
                or not separator
                or not query
                or not all(33 <= ord(char) <= 126 for char in started.authorization_url)
            ):
                raise AuthUnavailable("Authentication unavailable.")
            response = RedirectResponse(started.authorization_url, status_code=303)
            _set_cookie(response, LOGIN_COOKIE, started.browser_binding, LOGIN_MAX_AGE)
        except InvalidCookie:
            return _bad_request()
        except AuthUnavailable:
            return _unavailable()
        return response

    @app.get("/auth/callback")
    def callback(request: Request):
        try:
            binding = _read_cookie(request, LOGIN_COOKIE)
            previous = _read_cookie(request, SESSION_COOKIE)
            query = request.scope["query_string"]
            if len(query) > MAX_QUERY_LENGTH:
                return callback_failed()
            raw_query = query.decode("ascii")
        except (InvalidCookie, UnicodeDecodeError):
            return callback_failed()
        if binding is None:
            return callback_failed()
        with limiter.reserve(AuthOperation.CALLBACK):
            try:
                credential = service.complete(raw_query, binding)
            except LoginError:
                return callback_failed()
            except AuthUnavailable:
                return callback_unavailable()

            try:
                if (
                    secret_digest(credential.token) is None
                    or credential.token == previous
                ):
                    raise AuthUnavailable("Authentication unavailable.")
                # A successful re-login rotates the browser credential. Do not
                # deliver the new token if invalidating the old one fails.
                if previous is not None:
                    service.revoke(previous)
                response = RedirectResponse(success_target, status_code=303)
                _clear_cookie(response, LOGIN_COOKIE)
                _set_cookie(response, SESSION_COOKIE, credential.token, SESSION_MAX_AGE)
            except AuthUnavailable:
                # No new browser token is delivered. Best-effort revoke an
                # undisclosed valid new token; absolute/idle expiry is the fallback.
                if (
                    secret_digest(credential.token) is not None
                    and credential.token != previous
                ):
                    try:
                        service.revoke(credential.token)
                    except AuthUnavailable:
                        pass
                return callback_unavailable()
            return response

    @app.get("/auth/session")
    def identity(request: Request):
        if request.scope["query_string"]:
            return _bad_request()
        try:
            token = _read_cookie(request, SESSION_COOKIE)
        except InvalidCookie:
            response = _unauthenticated()
            _clear_cookie(response, SESSION_COOKIE)
            return response
        if token is None:
            return _unauthenticated()
        try:
            with limiter.reserve(AuthOperation.SESSION):
                user_id = service.identify(token)
        except AuthUnavailable:
            return _unavailable()
        if user_id is None:
            response = _unauthenticated()
            _clear_cookie(response, SESSION_COOKIE)
            return response
        return JSONResponse({"authenticated": True, "user_id": str(user_id)})

    @app.post("/auth/logout")
    def logout(request: Request):
        if not _same_origin(request, public_origin):
            return JSONResponse({"error": "Forbidden origin."}, status_code=403)
        if request.scope["query_string"]:
            return _bad_request()
        try:
            token = _read_cookie(request, SESSION_COOKIE)
            if token is not None:
                with limiter.reserve(AuthOperation.LOGOUT):
                    service.revoke(token)
        except InvalidCookie:
            return _bad_request()
        except AuthUnavailable:
            # Do not pretend the user logged out; leave the cookie so a
            # retry can actually perform server-side revocation.
            return _unavailable()
        response = Response(status_code=204)
        _clear_cookie(response, SESSION_COOKIE)
        _clear_cookie(response, LOGIN_COOKIE)
        return response

    @app.get("/auth/failed")
    def failed():
        return JSONResponse(
            {"authenticated": False, "error": "Login failed."}, status_code=401
        )

    @app.get("/auth/unavailable")
    def unavailable():
        return _unavailable()

    @app.get("/auth/throttled")
    def throttled():
        return _throttled(2)

    return app
