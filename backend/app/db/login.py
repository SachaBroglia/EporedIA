"""Orchestrate the internal OIDC login flow, using the restricted runtime."""

from dataclasses import dataclass

from sqlalchemy.engine import Engine

from backend.app.auth.oidc import IdentityVerificationError
from backend.app.auth.provider import (
    LoginError,
    ProviderConfig,
    ProviderError,
    authorization_url,
    exchange_and_verify,
    parse_callback,
)
from backend.app.auth.sessions import SessionCredential
from backend.app.db.sessions import begin_login, consume_login, issue_session


@dataclass(frozen=True, slots=True, repr=False)
class LoginStart:
    authorization_url: str
    browser_binding: str


def start_login(engine: Engine, config: ProviderConfig) -> LoginStart:
    """Commit a fresh attempt and return its authorization URL and cookie value."""
    attempt = begin_login(engine)
    return LoginStart(
        authorization_url(config, attempt.challenge), attempt.browser_binding
    )


def complete_login(
    engine: Engine,
    config: ProviderConfig,
    *,
    raw_query: object,
    browser_binding: object,
) -> SessionCredential:
    """Only a successful consumed callback and verified identity issue a session.

    The browser binding must come from the dedicated secure cookie, not
    the query or a form. No browser route or cookie handling exists yet.
    Provider failures consume the attempt; restart instead of retrying.
    """
    callback = parse_callback(raw_query)
    challenge = consume_login(
        engine, state=callback.state, browser_binding=browser_binding
    )
    if challenge is None or callback.code is None or callback.issuer != config.issuer:
        raise LoginError("Login failed.")
    try:
        identity = exchange_and_verify(config, code=callback.code, challenge=challenge)
    except (ProviderError, IdentityVerificationError):
        raise LoginError("Login failed.") from None
    credential = issue_session(engine, identity)
    if credential is None:
        raise LoginError("Login failed.")
    return credential
