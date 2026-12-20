"""Generate opaque authentication secrets and derive non-reversible lookup keys."""

import re
import secrets
from dataclasses import dataclass
from hashlib import sha256

from backend.app.auth.oidc import LoginChallenge

_SECRET = re.compile(r"[A-Za-z0-9_-]{43}")


def new_secret() -> str:
    """Generate an independent 256-bit URL-safe secret."""
    return secrets.token_urlsafe(32)


def secret_digest(value: object) -> bytes | None:
    """Reject malformed input before hashing; never log the secret."""
    if not isinstance(value, str) or _SECRET.fullmatch(value) is None:
        return None
    return sha256(value.encode("ascii")).digest()


@dataclass(frozen=True, slots=True, repr=False)
class PendingLogin:
    """Challenge plus independent browser binding; neither belongs in logs."""

    challenge: LoginChallenge
    browser_binding: str


@dataclass(frozen=True, slots=True, repr=False)
class LoginStart:
    """Trusted authorization URL and separate private browser binding."""

    authorization_url: str
    browser_binding: str


@dataclass(frozen=True, slots=True, repr=False)
class SessionCredential:
    """One opaque server-issued credential, intended for a secure cookie."""

    token: str
