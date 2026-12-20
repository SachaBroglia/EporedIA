"""Opt-in authentication-only ASGI factory. Existing demo app stays separate."""

import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.auth.http import AuthUnavailable, create_auth_http_app
from backend.app.auth.maintenance import run_cleanup_loop
from backend.app.auth.provider import ProviderConfig, load_provider_config
from backend.app.auth.sessions import LoginStart, SessionCredential
from backend.app.db.auth_maintenance import purge_authentication
from backend.app.db.login import complete_login, start_login
from backend.app.db.runtime import AUTH_FUNCTIONS, runtime_engine, verify_runtime
from backend.app.db.sessions import authenticate_session, revoke_session


class DatabaseAuthService:
    """Trusted implementation; only use the dedicated restricted runtime engine."""

    def __init__(self, engine: Engine, config: ProviderConfig):
        self.engine = engine
        self.config = config

    @staticmethod
    def _invoke(operation, *args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except (SQLAlchemyError, RuntimeError):
            # Database errors can include sensitive values. Never expose them
            # in an HTTP response or forward their traceback to the browser.
            raise AuthUnavailable("Authentication unavailable.") from None

    def start(self) -> LoginStart:
        return self._invoke(start_login, self.engine, self.config)

    def complete(self, raw_query: str, browser_binding: str) -> SessionCredential:
        return self._invoke(
            complete_login,
            self.engine,
            self.config,
            raw_query=raw_query,
            browser_binding=browser_binding,
        )

    def identify(self, token: str) -> UUID | None:
        return self._invoke(authenticate_session, self.engine, token)

    def revoke(self, token: str) -> bool:
        return self._invoke(revoke_session, self.engine, token)


def create_auth_app():
    """An explicitly configured factory, not the public prototype API."""
    config = load_provider_config()
    if config is None:
        raise RuntimeError("The authentication-only service needs OIDC configuration.")
    try:
        engine = runtime_engine()
    except (SQLAlchemyError, RuntimeError, ValueError):
        raise RuntimeError("Authentication runtime configuration is invalid.") from None

    @asynccontextmanager
    async def lifespan(_app):
        stop = asyncio.Event()
        maintenance = None
        try:
            # Refuse unsafe credentials or schema before accepting requests.
            try:
                with Session(engine) as session:
                    verify_runtime(session)
                    for signature in AUTH_FUNCTIONS:
                        allowed = session.scalar(
                            sa.text(
                                "SELECT has_function_privilege(:function, 'EXECUTE')"
                            ),
                            {"function": signature},
                        )
                        if allowed is not True:
                            raise RuntimeError(
                                "Missing authentication procedure privilege."
                            )
                # Clean a first bounded batch before accepting requests.
                purge_authentication(engine)
            except (SQLAlchemyError, RuntimeError):
                raise RuntimeError(
                    "Authentication runtime database failed startup validation."
                ) from None
            maintenance = asyncio.create_task(
                run_cleanup_loop(lambda: purge_authentication(engine), stop)
            )
            yield
        finally:
            stop.set()
            try:
                if maintenance is not None:
                    await maintenance
            finally:
                engine.dispose()

    try:
        return create_auth_http_app(
            config, DatabaseAuthService(engine, config), lifespan=lifespan
        )
    except Exception:
        engine.dispose()
        raise
