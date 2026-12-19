"""PostgreSQL connection settings for migrations and development."""

import os

from sqlalchemy import URL, create_engine, make_url
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool


def database_url(variable: str = "EPOREDIA_DATABASE_URL") -> URL:
    value = os.getenv(variable, "").strip()
    if not value:
        raise RuntimeError(f"Set {variable} before connecting to PostgreSQL.")
    url = make_url(value)
    if url.drivername not in {"postgresql", "postgresql+psycopg"} or not url.database:
        raise ValueError(f"{variable} must specify a PostgreSQL database.")
    return url.set(drivername="postgresql+psycopg")


def migration_engine() -> Engine:
    """Use a short-lived schema owner connection, never an HTTP session."""
    return create_engine(database_url(), poolclass=NullPool, hide_parameters=True)
