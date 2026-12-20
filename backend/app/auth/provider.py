"""One explicitly configured, confidential OIDC client; no browser routes."""

import json
import os
import re
import ssl
from base64 import b64encode
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from backend.app.auth.oidc import (
    MAX_TOKEN_LENGTH,
    LoginChallenge,
    VerifiedIdentity,
    verify_id_token,
)
from backend.app.auth.sessions import secret_digest

MAX_RESPONSE_BYTES = 128 * 1024
MAX_QUERY_LENGTH = 16_384
MAX_CODE_LENGTH = 8192
SOCKET_TIMEOUT_SECONDS = 8.0


class ProviderError(Exception):
    """A provider exchange or key response failed; no remote detail is exposed."""


class LoginError(Exception):
    """The callback did not establish an application identity."""


def _visible_ascii(value: object, max_length: int, min_length: int = 1) -> bool:
    return (
        isinstance(value, str)
        and min_length <= len(value) <= max_length
        and all(33 <= ord(char) <= 126 for char in value)
    )


def _https_origin(value: str, max_length: int = 2048) -> tuple[str, int]:
    """Restrict deployment-controlled URLs to a simple exact HTTPS origin."""
    if not _visible_ascii(value, max_length) or not value.startswith("https://"):
        raise ValueError("OIDC URLs must use explicit HTTPS.")
    try:
        parts = urlsplit(value)
        if (
            not parts.hostname
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", parts.hostname)
            or parts.username is not None
            or parts.password is not None
            or "?" in value
            or "#" in value
            or "\\" in value
            or "%" in parts.netloc
            or parts.port == 0
        ):
            raise ValueError
        return parts.hostname, parts.port or 443
    except ValueError:
        raise ValueError("Invalid configured OIDC URL.") from None


@dataclass(frozen=True, slots=True, repr=False)
class ProviderConfig:
    """Static trusted settings, supplied only by the deployment operator."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    redirect_uri: str
    client_id: str
    client_secret: str

    def __post_init__(self):
        origin = _https_origin(self.issuer, 512)
        for endpoint in (
            self.authorization_endpoint,
            self.token_endpoint,
            self.jwks_uri,
        ):
            if _https_origin(endpoint) != origin:
                raise ValueError(
                    "OIDC endpoints must share the configured issuer origin."
                )
        _https_origin(self.redirect_uri)
        if len({self.authorization_endpoint, self.token_endpoint, self.jwks_uri}) != 3:
            raise ValueError("OIDC endpoints must be distinct.")
        if not _visible_ascii(self.client_id, 255) or not _visible_ascii(
            self.client_secret, 4096, 16
        ):
            raise ValueError("Invalid configured OIDC client credentials.")


_ENV_FIELDS = {
    "issuer": "EPOREDIA_OIDC_ISSUER",
    "authorization_endpoint": "EPOREDIA_OIDC_AUTHORIZATION_ENDPOINT",
    "token_endpoint": "EPOREDIA_OIDC_TOKEN_ENDPOINT",
    "jwks_uri": "EPOREDIA_OIDC_JWKS_URI",
    "redirect_uri": "EPOREDIA_OIDC_REDIRECT_URI",
    "client_id": "EPOREDIA_OIDC_CLIENT_ID",
    "client_secret": "EPOREDIA_OIDC_CLIENT_SECRET",
}


def load_provider_config() -> ProviderConfig | None:
    """No configuration means disabled; partial configuration fails closed."""
    values = {field: os.getenv(name) for field, name in _ENV_FIELDS.items()}
    if all(value is None for value in values.values()):
        return None
    if not all(values.values()):
        raise ValueError("Incomplete OIDC provider configuration.")
    return ProviderConfig(**values)


def authorization_url(config: ProviderConfig, challenge: LoginChallenge) -> str:
    """Build the exact authorization request; no arbitrary destination/return URL."""
    if not all(
        secret_digest(value) is not None
        for value in (challenge.state, challenge.nonce, challenge.code_verifier)
    ):
        raise ValueError("Invalid server login challenge.")
    return (
        config.authorization_endpoint
        + "?"
        + urlencode(
            {
                "response_type": "code",
                "response_mode": "query",
                "client_id": config.client_id,
                "redirect_uri": config.redirect_uri,
                "scope": "openid",
                "state": challenge.state,
                "nonce": challenge.nonce,
                "code_challenge": challenge.code_challenge,
                "code_challenge_method": "S256",
            }
        )
    )


@dataclass(frozen=True, slots=True, repr=False)
class Callback:
    state: str
    issuer: str | None
    code: str | None


def parse_callback(query: object) -> Callback:
    """Parse a bounded raw query, rejecting duplicates and ambiguous outcomes."""
    if (
        not isinstance(query, str)
        or not 1 <= len(query) <= MAX_QUERY_LENGTH
        or not query.isascii()
        or re.search(r"%(?![0-9A-Fa-f]{2})", query)
        or any(ord(char) <= 32 or ord(char) == 127 for char in query)
    ):
        raise LoginError("Login failed.")
    try:
        pairs = parse_qsl(
            query,
            keep_blank_values=True,
            strict_parsing=True,
            errors="strict",
            max_num_fields=16,
        )
    except (ValueError, UnicodeError):
        raise LoginError("Login failed.") from None
    data = dict(pairs)
    if len(data) != len(pairs) or secret_digest(data.get("state")) is None:
        raise LoginError("Login failed.")
    if ("code" in data) == ("error" in data):
        raise LoginError("Login failed.")
    if "error" in data:
        if not _visible_ascii(data["error"], 128):
            raise LoginError("Login failed.")
        return Callback(data["state"], data.get("iss"), None)
    if not _visible_ascii(data.get("code"), MAX_CODE_LENGTH) or not _visible_ascii(
        data.get("iss"), 512
    ):
        raise LoginError("Login failed.")
    return Callback(data["state"], data["iss"], data["code"])


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward a code, verifier or Basic credentials to another URL.
        return None


def _unique_json_object(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON member.")
    return obj


def _invalid_constant(_value):
    raise ValueError("Invalid JSON numeric constant.")


def _request_json(request: Request, *, media_types: tuple[str, ...]) -> dict:
    """Verified TLS, no redirects/proxies, bounded response, no remote error body."""
    try:
        opener = build_opener(
            ProxyHandler({}),
            _RejectRedirects(),
            HTTPSHandler(context=ssl.create_default_context()),
        )
        with opener.open(request, timeout=SOCKET_TIMEOUT_SECONDS) as response:
            if (
                response.getcode() != 200
                or len(response.headers.get_all("Content-Type", [])) != 1
                or response.headers.get_content_type() not in media_types
                or response.headers.get_all("Content-Encoding", [])
                not in ([], ["identity"])
            ):
                raise ValueError("Unexpected provider response.")
            body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError("Provider response is too large.")
        result = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_invalid_constant,
        )
        if not isinstance(result, dict):
            raise ProviderError("Identity provider request failed.")
        return result
    except HTTPError as exc:
        exc.close()
        raise ProviderError("Identity provider request failed.") from None
    except (URLError, OSError, HTTPException, ValueError, RecursionError):
        raise ProviderError("Identity provider request failed.") from None


def exchange_and_verify(
    config: ProviderConfig, *, code: str, challenge: LoginChallenge
) -> VerifiedIdentity:
    """Exchange the code from a consumed attempt, then verify the returned ID token.

    The caller must validate the exact callback issuer and atomically consume
    the browser-bound attempt before entering here. There are no retries or
    fallback issuers. Access/refresh tokens are not used or persisted.
    """
    if not _visible_ascii(code, MAX_CODE_LENGTH) or not all(
        secret_digest(value) is not None
        for value in (challenge.state, challenge.nonce, challenge.code_verifier)
    ):
        raise LoginError("Login failed.")
    credentials = f"{quote_plus(config.client_id)}:{quote_plus(config.client_secret)}"
    basic = b64encode(credentials.encode("ascii")).decode("ascii")
    common = {
        "Accept-Encoding": "identity",
        "Cache-Control": "no-store",
    }
    form = urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.redirect_uri,
            "code_verifier": challenge.code_verifier,
        }
    ).encode("ascii")
    token_response = _request_json(
        Request(
            config.token_endpoint,
            data=form,
            headers={
                **common,
                "Accept": "application/json",
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": "Basic " + basic,
            },
            method="POST",
        ),
        media_types=("application/json",),
    )
    id_token = token_response.get("id_token")
    if (
        "error" in token_response
        or not isinstance(id_token, str)
        or not 1 <= len(id_token) <= MAX_TOKEN_LENGTH
        or not isinstance(token_response.get("access_token"), str)
        or not token_response["access_token"]
        or not isinstance(token_response.get("token_type"), str)
        or token_response["token_type"].lower() != "bearer"
    ):
        raise ProviderError("Invalid identity provider token response.")
    # Retrieve only the explicitly configured key set. A fresh request also
    # supports provider key rotation without a stale/untrusted fallback key.
    trusted_jwks = _request_json(
        Request(
            config.jwks_uri,
            headers={**common, "Accept": "application/json, application/jwk-set+json"},
            method="GET",
        ),
        media_types=("application/json", "application/jwk-set+json"),
    )
    return verify_id_token(
        id_token,
        issuer=config.issuer,
        client_id=config.client_id,
        expected_nonce=challenge.nonce,
        trusted_jwks=trusted_jwks,
    )
