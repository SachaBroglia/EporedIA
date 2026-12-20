"""OIDC code-flow ID-token verification for a trusted server-side callback.

Do not use ID tokens as API bearer tokens. The caller must implement an
authenticated token exchange and atomically consume a server-side login
attempt (state, nonce and PKCE verifier) before creating any session.
"""

import secrets
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

ALGORITHM = "RS256"
CLOCK_SKEW_SECONDS = 30
MAX_TOKEN_AGE_SECONDS = 300
MAX_TOKEN_LIFETIME_SECONDS = 600
MAX_TOKEN_LENGTH = 16_384


class IdentityVerificationError(Exception):
    """The ID token could not establish an identity."""


@dataclass(frozen=True, slots=True)
class VerifiedIdentity:
    issuer: str
    subject: str
    authenticated_at: int | None


@dataclass(frozen=True, slots=True, repr=False)
class LoginChallenge:
    """One-use login values; persist server-side in the future login flow."""

    state: str
    nonce: str
    code_verifier: str

    @property
    def code_challenge(self) -> str:
        return (
            urlsafe_b64encode(sha256(self.code_verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )


def new_login_challenge() -> LoginChallenge:
    """Generate independent high-entropy values, using PKCE S256."""
    return LoginChallenge(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(32),
    )


def _valid_issuer(issuer: str) -> bool:
    if (
        not isinstance(issuer, str)
        or not 1 <= len(issuer) <= 512
        or not issuer.isascii()
        or any(ord(char) <= 32 or ord(char) == 127 for char in issuer)
    ):
        return False
    try:
        parts = urlsplit(issuer)
        _ = parts.port
        return bool(
            parts.scheme == "https"
            and parts.hostname
            and parts.username is None
            and parts.password is None
            and not parts.query
            and not parts.fragment
            and "?" not in issuer
            and "#" not in issuer
        )
    except ValueError:
        return False


def _valid_subject(subject: object) -> bool:
    return (
        isinstance(subject, str)
        and 1 <= len(subject) <= 255
        and subject.isascii()
        and subject.isprintable()
        and bool(subject.strip())
    )


def _signing_key(header: dict, jwks: dict) -> RSAPublicKey:
    """Select exactly one trusted RSA signing key, never a token-supplied key."""
    kid = header.get("kid")
    if (
        header.get("alg") != ALGORITHM
        or header.get("typ", "JWT") != "JWT"
        or not isinstance(kid, str)
        or not 1 <= len(kid) <= 200
        or any(name in header for name in ("jku", "jwk", "x5u", "x5c", "crit", "b64"))
    ):
        raise IdentityVerificationError("Invalid ID token.")
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    if not isinstance(keys, list) or not 1 <= len(keys) <= 100:
        raise IdentityVerificationError("Invalid trusted key set.")
    matches = [key for key in keys if isinstance(key, dict) and key.get("kid") == kid]
    if len(matches) != 1:
        raise IdentityVerificationError("Invalid ID token.")
    key = matches[0]
    if (
        key.get("kty") != "RSA"
        or key.get("use", "sig") != "sig"
        or key.get("alg", ALGORITHM) != ALGORITHM
        or ("key_ops" in key and key["key_ops"] != ["verify"])
        or any(name in key for name in ("d", "p", "q", "dp", "dq", "qi", "oth"))
    ):
        raise IdentityVerificationError("Invalid trusted signing key.")
    try:
        public_key = jwt.PyJWK.from_dict(key, algorithm=ALGORITHM).key
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        raise IdentityVerificationError("Invalid trusted signing key.") from None
    if not isinstance(public_key, RSAPublicKey) or public_key.key_size < 2048:
        raise IdentityVerificationError("Invalid trusted signing key.")
    return public_key


def verify_id_token(
    token: str,
    *,
    issuer: str,
    client_id: str,
    expected_nonce: str,
    trusted_jwks: dict,
) -> VerifiedIdentity:
    """Verify an ID token obtained from the configured HTTPS token endpoint.

    Issuer, client ID and keys must come from trusted server configuration.
    The nonce must come from the pending server-side login attempt, never
    from the browser or from the token. This function does not fetch keys
    or consume login attempts, create a session or authorize an action.
    """
    if not _valid_issuer(issuer):
        raise ValueError("A trusted HTTPS issuer is required.")
    if not isinstance(client_id, str) or not 1 <= len(client_id) <= 255:
        raise ValueError("A configured client ID is required.")
    if (
        not isinstance(expected_nonce, str)
        or not 32 <= len(expected_nonce) <= 256
        or not expected_nonce.isascii()
    ):
        raise ValueError("A server-generated login nonce is required.")
    if not isinstance(token, str) or not 1 <= len(token) <= MAX_TOKEN_LENGTH:
        raise IdentityVerificationError("Invalid ID token.")
    try:
        key = _signing_key(jwt.get_unverified_header(token), trusted_jwks)
        claims = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            issuer=issuer,
            audience=client_id,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
        )
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
        raise IdentityVerificationError("Invalid ID token.") from None

    # Restrict this client to a single trusted audience. Never accept
    # claims about company membership/roles from the identity provider.
    aud = claims["aud"]
    if aud != client_id and aud != [client_id]:
        raise IdentityVerificationError("Invalid ID token.")
    if "azp" in claims and claims["azp"] != client_id:
        raise IdentityVerificationError("Invalid ID token.")
    subject = claims["sub"]
    nonce = claims["nonce"]
    if (
        not _valid_subject(subject)
        or not isinstance(nonce, str)
        or not nonce.isascii()
        or not secrets.compare_digest(nonce, expected_nonce)
    ):
        raise IdentityVerificationError("Invalid ID token.")

    issued = claims["iat"]
    expiry = claims["exp"]
    now = datetime.now(UTC).timestamp()
    if (
        type(issued) is not int
        or type(expiry) is not int
        or not 0 < expiry - issued <= MAX_TOKEN_LIFETIME_SECONDS
        or now - issued > MAX_TOKEN_AGE_SECONDS + CLOCK_SKEW_SECONDS
        or ("nbf" in claims and type(claims["nbf"]) is not int)
    ):
        raise IdentityVerificationError("Invalid ID token.")
    auth_time = claims.get("auth_time")
    if "auth_time" in claims and (
        type(auth_time) is not int
        or auth_time < 0
        or auth_time > issued + CLOCK_SKEW_SECONDS
        or auth_time > now + CLOCK_SKEW_SECONDS
    ):
        raise IdentityVerificationError("Invalid ID token.")

    return VerifiedIdentity(issuer=issuer, subject=subject, authenticated_at=auth_time)
