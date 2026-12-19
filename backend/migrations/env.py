"""Run Alembic against the configured PostgreSQL database."""

from alembic import context
from sqlalchemy.engine import Connection

from backend.app.db.connection import migration_engine
from backend.app.db.models import Base


def migrate(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
elif (existing := context.config.attributes.get("connection")) is not None:
    migrate(existing)
else:
    with migration_engine().connect() as conn:
        migrate(conn)
