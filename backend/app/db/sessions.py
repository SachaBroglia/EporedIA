"""Internal authentication persistence, not HTTP routes or business authorization."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from backend.app.auth.oidc import LoginChallenge, VerifiedIdentity, new_login_challenge
from backend.app.auth.sessions import (
    PendingLogin,
    SessionCredential,
    new_secret,
    secret_digest,
)
from backend.app.db.runtime import verify_runtime


def begin_login(engine: Engine) -> PendingLogin:
    """Commit a fresh attempt and return its independent browser binding."""
    challenge = new_login_challenge()
    binding = new_secret()
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        saved = session.scalar(
            sa.text("SELECT auth_store_attempt(:state, :browser, :nonce, :verifier)"),
            {
                "state": secret_digest(challenge.state),
                "browser": secret_digest(binding),
                "nonce": challenge.nonce,
                "verifier": challenge.code_verifier,
            },
        )
        if saved is not True:
            raise RuntimeError("Login attempt could not be stored.")
    return PendingLogin(challenge, binding)


def consume_login(
    engine: Engine, *, state: object, browser_binding: object
) -> LoginChallenge | None:
    """Consume only a matching unexpired attempt, committing before token exchange.

    The caller must take the browser binding from its dedicated secure
    cookie and the state from the callback. A failed exchange must start
    a new login; never restore a consumed attempt.
    """
    state_hash, browser_hash = secret_digest(state), secret_digest(browser_binding)
    if state_hash is None or browser_hash is None:
        return None
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        row = session.execute(
            sa.text("SELECT * FROM auth_consume_attempt(:state, :browser)"),
            {"state": state_hash, "browser": browser_hash},
        ).one_or_none()
    if row is None:
        return None
    # state is necessarily a string after successful secret_digest.
    return LoginChallenge(str(state), row.nonce, row.code_verifier)


def issue_session(
    engine: Engine, identity: VerifiedIdentity
) -> SessionCredential | None:
    """Issue a fresh secret only after trusted callback verification.

    Exact active identity resolution and insertion share a statement.
    The Python type alone is not proof of verification. Never expose
    this function via an arbitrary identity/token or user UUID parameter.
    """
    if not isinstance(identity, VerifiedIdentity):
        raise TypeError("A verified identity is required.")
    token = new_secret()
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        user_id = session.scalar(
            sa.text("SELECT auth_issue_session(:token, :issuer, :subject)"),
            {
                "token": secret_digest(token),
                "issuer": identity.issuer,
                "subject": identity.subject,
            },
        )
    return None if user_id is None else SessionCredential(token)


def authenticate_session(engine: Engine, token: object) -> UUID | None:
    """Revalidate identity and refresh idle expiry; not a company permission."""
    digest = secret_digest(token)
    if digest is None:
        return None
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        return session.scalar(
            sa.text("SELECT auth_touch_session(:token)"), {"token": digest}
        )


def revoke_session(engine: Engine, token: object) -> bool:
    """Invalidate the supplied session on the server, including idle sessions."""
    digest = secret_digest(token)
    if digest is None:
        return False
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        return (
            session.scalar(
                sa.text("SELECT auth_revoke_session(:token)"), {"token": digest}
            )
            is True
        )
