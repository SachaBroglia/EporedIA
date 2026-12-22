"""Record authentication transitions outside any company scope."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

FUNCTIONS = {
    "log_login_start()": """
        CREATE FUNCTION %1$I.log_login_start()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            INSERT INTO %1$I.auth_events (action) VALUES ('login.started');
            RETURN NULL;
        END;
        $body$
    """,
    "log_session_issue()": """
        CREATE FUNCTION %1$I.log_session_issue()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            INSERT INTO %1$I.auth_events (action, user_id)
            VALUES ('session.issued', NEW.user_id);
            RETURN NULL;
        END;
        $body$
    """,
    "log_session_revocation()": """
        CREATE FUNCTION %1$I.log_session_revocation()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        SET lock_timeout = '500ms'
        AS $body$
        BEGIN
            INSERT INTO %1$I.auth_events (action, user_id)
            VALUES ('session.revoked', NEW.user_id);
            RETURN NULL;
        EXCEPTION WHEN OTHERS THEN
            -- Do not undo a revocation on a local audit write error.
            RAISE WARNING 'Session revocation audit unavailable';
            RETURN NULL;
        END;
        $body$
    """,
    "auth_log_denial()": """
        CREATE FUNCTION %1$I.auth_log_denial()
        RETURNS void LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
            INSERT INTO %1$I.auth_events (action) VALUES ('callback.failed');
        $body$
    """,
}


def upgrade() -> None:
    op.create_table(
        "auth_events",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("user_id", sa.Uuid()),
        sa.CheckConstraint(
            "(action IN ('login.started','callback.failed') AND user_id IS NULL) OR "
            "(action IN ('session.issued','session.revoked') AND user_id IS NOT NULL)",
            name="ck_auth_event_shape",
        ),
    )
    op.create_index("ix_auth_events_time", "auth_events", ["occurred_at", "id"])
    op.execute("REVOKE ALL ON auth_events FROM PUBLIC")
    op.execute("ALTER TABLE auth_events ENABLE ROW LEVEL SECURITY")
    for signature, body in FUNCTIONS.items():
        op.execute(f"""
            DO $migration$
            BEGIN
                EXECUTE format($definition$ {body} $definition$, current_schema());
            END;
            $migration$
        """)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER auth_started AFTER INSERT ON auth_login_attempts
        FOR EACH ROW EXECUTE FUNCTION log_login_start()
    """)
    op.execute("""
        CREATE TRIGGER auth_issued AFTER INSERT ON auth_sessions
        FOR EACH ROW EXECUTE FUNCTION log_session_issue()
    """)
    op.execute("""
        CREATE TRIGGER auth_revoked AFTER UPDATE OF revoked_at ON auth_sessions
        FOR EACH ROW WHEN (OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL)
        EXECUTE FUNCTION log_session_revocation()
    """)


def downgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            LOCK TABLE auth_events IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT 1 FROM auth_events) THEN
                RAISE EXCEPTION 'Authentication history exists. Refusing downgrade.';
            END IF;
        END;
        $migration$
    """)
    op.execute("DROP TRIGGER auth_started ON auth_login_attempts")
    op.execute("DROP TRIGGER auth_issued ON auth_sessions")
    op.execute("DROP TRIGGER auth_revoked ON auth_sessions")
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.drop_table("auth_events")
