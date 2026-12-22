"""Restricted transaction-local tenant context, not an authentication service."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from backend.app.db.connection import database_url
from backend.app.db.memberships import active_membership_revision

TENANT_TABLES = (
    "users",
    "memberships",
    "companies",
    "sites",
    "role_assignments",
    "roles",
    "role_permissions",
    "archive_documents",
    "archive_versions",
)
READ_TABLES = (*TENANT_TABLES, "permissions")
PRIVATE_AUTH_TABLES = ("auth_login_attempts", "auth_sessions")
PRIVATE_TABLES = (*PRIVATE_AUTH_TABLES, "audit_events", "auth_events")
AUDIT_FUNCTIONS = (
    "audit_recent(bytea, uuid)",
    "audit_business_event(bytea, uuid, text, boolean)",
    "audit_archive_event(bytea, uuid, text, boolean, uuid, uuid, uuid)",
)
AUTH_FUNCTIONS = (
    "resolve_verified_user(text, text)",
    "auth_store_attempt(bytea, bytea, text, text)",
    "auth_consume_attempt(bytea, bytea)",
    "auth_issue_session(bytea, text, text)",
    "auth_touch_session(bytea)",
    "auth_revoke_session(bytea)",
    "auth_purge_expired()",
    "auth_log_denial()",
    "auth_company_options(bytea)",
    "auth_select_company(bytea, uuid, uuid)",
)
ARCHIVE_FUNCTIONS = (
    "archive_reserve_upload(bytea, uuid, uuid, uuid, text, text, date, text, text, bigint, bytea)",
    "archive_confirm_upload(bytea, uuid, uuid, uuid, uuid, bigint, bytea)",
)


def runtime_engine(variable: str = "EPOREDIA_RUNTIME_DATABASE_URL") -> Engine:
    """Never fall back to the migration/owner credential."""
    return sa.create_engine(
        database_url(variable), pool_pre_ping=True, hide_parameters=True
    )


def grant_runtime_reads(connection: Connection, *, schema: str, role: str) -> None:
    """Owner-only provisioning for an existing dedicated development role.

    Identifiers are quoted. Runtime login creation and credential handling
    are separate. Grant metadata reads and narrow auth/archive/audit functions;
    no direct table writes, secret table reads or role membership is granted.
    """
    attrs = connection.execute(
        sa.text("""
            SELECT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
               AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
               AND NOT rolinherit
               AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = rol.oid)
            FROM pg_roles AS rol WHERE rolname = :role
        """),
        {"role": role},
    ).scalar()
    if attrs is not True:
        raise RuntimeError("Runtime needs a dedicated unprivileged login role.")
    quote = connection.dialect.identifier_preparer.quote_identifier
    schema_sql = quote(schema)
    role_sql = quote(role)
    tables_sql = ", ".join(f"{schema_sql}.{quote(name)}" for name in READ_TABLES)
    connection.exec_driver_sql(f"REVOKE ALL ON SCHEMA {schema_sql} FROM {role_sql}")
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema_sql} TO {role_sql}")
    connection.exec_driver_sql(f"REVOKE ALL ON TABLE {tables_sql} FROM {role_sql}")
    connection.exec_driver_sql(f"GRANT SELECT ON TABLE {tables_sql} TO {role_sql}")
    for table in PRIVATE_TABLES:
        qualified = f"{schema_sql}.{quote(table)}"
        connection.exec_driver_sql(f"REVOKE ALL ON TABLE {qualified} FROM {role_sql}")
    for signature in (*AUTH_FUNCTIONS, *ARCHIVE_FUNCTIONS, *AUDIT_FUNCTIONS):
        name, arguments = signature.split("(", 1)
        function = f"{schema_sql}.{quote(name)}({arguments}"
        connection.exec_driver_sql(f"REVOKE ALL ON FUNCTION {function} FROM {role_sql}")
        connection.exec_driver_sql(
            f"GRANT EXECUTE ON FUNCTION {function} TO {role_sql}"
        )


def verify_runtime(session: Session) -> None:
    """Fail closed on accidental owner, superuser or overprivileged connections."""
    safe = session.scalar(sa.text("""
            SELECT current_user = session_user
               AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
               AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
               AND NOT rolinherit
               AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = rol.oid)
               AND NOT has_schema_privilege(current_schema(), 'CREATE')
               AND NOT has_database_privilege(current_database(), 'CREATE,TEMPORARY')
            FROM pg_roles AS rol WHERE rolname = current_user
        """))
    if safe is not True:
        raise RuntimeError("Unsafe database runtime role.")
    for table in READ_TABLES:
        rights = session.execute(
            sa.text("""
                SELECT has_table_privilege(:table, 'SELECT') AS readable,
                    has_table_privilege(
                        :table, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
                    ) OR has_any_column_privilege(
                        :table, 'INSERT,UPDATE,REFERENCES'
                    ) AS writable,
                    row_security_active(CAST(:table AS regclass)) AS isolated
            """),
            {"table": table},
        ).one()
        if not rights.readable or rights.writable:
            raise RuntimeError("Runtime access must be read only.")
        if table in TENANT_TABLES and not rights.isolated:
            raise RuntimeError("Tenant row security is not active.")
    for table in PRIVATE_TABLES:
        permitted = session.scalar(
            sa.text("""
                SELECT has_table_privilege(
                    :table, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
                ) OR has_any_column_privilege(
                    :table, 'SELECT,INSERT,UPDATE,REFERENCES'
                )
            """),
            {"table": table},
        )
        if permitted is not False:
            raise RuntimeError(
                "Runtime must not access private authentication tables or audit history."
            )


@contextmanager
def tenant_session(
    engine: Engine, *, user_id: UUID, company_id: UUID
) -> Iterator[Session]:
    """Bind verified IDs to one transaction and require an eligible membership.

    The caller must authenticate the user independently. Browser-supplied user
    IDs and unrestricted SQL must never be accepted. A PostgreSQL login can set
    custom context values itself, so this protects against missing filters,
    not against a compromised runtime credential.
    """
    if not isinstance(user_id, UUID) or not isinstance(company_id, UUID):
        raise TypeError("Verified UUID context is required.")
    with Session(engine) as session, session.begin():
        verify_runtime(session)
        bind_tenant(session, user_id=user_id, company_id=company_id)
        yield session


def bind_tenant(session: Session, *, user_id: UUID, company_id: UUID) -> None:
    """Bind once inside an existing verified runtime transaction."""
    if (
        not session.in_transaction()
        or not isinstance(user_id, UUID)
        or not isinstance(company_id, UUID)
    ):
        raise TypeError("An active transaction and verified UUIDs are required.")
    previous = session.execute(sa.text("""
            SELECT NULLIF(current_setting('eporedia.user_id', true), ''),
                   NULLIF(current_setting('eporedia.company_id', true), '')
        """)).one()
    if any(value is not None for value in previous):
        session.invalidate()
        raise RuntimeError("Unexpected existing tenant context.")
    session.execute(
        sa.text("""
            SELECT set_config('eporedia.user_id', :user_id, true),
                   set_config('eporedia.company_id', :company_id, true)
        """),
        {"user_id": str(user_id), "company_id": str(company_id)},
    )
    if (
        active_membership_revision(session, user_id=user_id, company_id=company_id)
        is None
    ):
        raise PermissionError("No active company membership.")
