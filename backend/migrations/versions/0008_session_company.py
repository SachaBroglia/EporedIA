"""Bind one revocable company context to each identity session."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

LIVE = """
    s.token_hash = p_token AND s.user_id = u.id AND u.active
    AND s.user_revision = u.auth_revision AND s.revoked_at IS NULL
    AND s.expires_at > statement_timestamp()
    AND s.last_seen_at + interval '30 minutes' > statement_timestamp()
"""
FUNCTIONS = {
    "auth_company_options(bytea)": f"""
        CREATE FUNCTION %1$I.auth_company_options(p_token bytea)
        RETURNS TABLE(company_id uuid, company_name text, context_id uuid,
                      selected_revision uuid)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            SELECT c.id, c.name::text, s.context_id,
                CASE WHEN c.id = s.selected_company_id
                    AND m.access_revision = s.selected_revision
                    THEN m.access_revision END
            FROM %1$I.auth_sessions s
            JOIN %1$I.users u ON u.id = s.user_id
            JOIN %1$I.memberships m ON m.user_id = u.id AND m.status = 'active'
            JOIN %1$I.companies c ON c.id = m.company_id AND c.active
            WHERE {LIVE}
            ORDER BY c.name, c.id;
        END
    """,
    "auth_select_company(bytea, uuid, uuid)": f"""
        CREATE FUNCTION %1$I.auth_select_company(
            p_token bytea, p_expected uuid, p_company uuid
        ) RETURNS uuid
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            UPDATE %1$I.auth_sessions s
            SET selected_company_id = c.id, selected_revision = m.access_revision,
                context_id = gen_random_uuid()
            FROM %1$I.users u
            JOIN %1$I.memberships m ON m.user_id = u.id AND m.status = 'active'
            JOIN %1$I.companies c ON c.id = m.company_id AND c.active
            WHERE {LIVE} AND s.context_id = p_expected AND c.id = p_company
            RETURNING s.context_id;
        END
    """,
}


def upgrade() -> None:
    op.add_column(
        "auth_sessions",
        sa.Column(
            "context_id",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    for name in ("selected_company_id", "selected_revision"):
        op.add_column("auth_sessions", sa.Column(name, sa.Uuid()))
    op.create_check_constraint(
        "ck_session_selection",
        "auth_sessions",
        "(selected_company_id IS NULL) = (selected_revision IS NULL)",
    )
    # A deactivation followed by reactivation must not revive pending work.
    op.execute("""
        DO $migration$
        DECLARE target_schema name := current_schema();
        BEGIN
            EXECUTE format($definition$
                CREATE FUNCTION %1$I.invalidate_company_access()
                RETURNS trigger LANGUAGE plpgsql
                SET search_path = pg_catalog, pg_temp
                AS $body$
                BEGIN
                    UPDATE %1$I.memberships SET access_revision = gen_random_uuid()
                    WHERE company_id = NEW.id;
                    RETURN NULL;
                END;
                $body$
            $definition$, target_schema);
        END;
        $migration$
    """)
    op.execute("REVOKE ALL ON FUNCTION invalidate_company_access() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER companies_after_active_change
        AFTER UPDATE OF active ON companies FOR EACH ROW
        WHEN (OLD.active IS DISTINCT FROM NEW.active)
        EXECUTE FUNCTION invalidate_company_access()
    """)
    for signature, body in FUNCTIONS.items():
        op.execute(f"""
            DO $migration$
            BEGIN
                EXECUTE format($definition$ {body} $definition$, current_schema());
            END;
            $migration$
        """)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("DROP TRIGGER companies_after_active_change ON companies")
    op.execute("DROP FUNCTION invalidate_company_access()")
    op.drop_constraint("ck_session_selection", "auth_sessions", type_="check")
    for name in ("selected_revision", "selected_company_id", "context_id"):
        op.drop_column("auth_sessions", name)
