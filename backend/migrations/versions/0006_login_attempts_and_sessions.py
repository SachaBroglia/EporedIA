"""Add private login attempts and opaque, revocable identity sessions."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# These fixed SQL bodies bind the actual tables at migration time. No
# identifier or SQL comes from a request. Only an explicit provisioning
# step grants the runtime permission to execute the narrow procedures.
FUNCTIONS = {
    "auth_store_attempt(bytea, bytea, text, text)": """
        CREATE FUNCTION %1$I.auth_store_attempt(
            p_state bytea, p_browser bytea, p_nonce text, p_verifier text
        )
        RETURNS boolean
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            INSERT INTO %1$I.auth_login_attempts
                (state_hash, browser_hash, nonce, code_verifier, created_at, expires_at)
            VALUES (p_state, p_browser, p_nonce, p_verifier,
                    statement_timestamp(), statement_timestamp() + interval '5 minutes')
            RETURNING true;
        END
    """,
    "auth_consume_attempt(bytea, bytea)": """
        CREATE FUNCTION %1$I.auth_consume_attempt(p_state bytea, p_browser bytea)
        RETURNS TABLE(nonce text, code_verifier text)
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            DELETE FROM %1$I.auth_login_attempts AS a
            WHERE a.state_hash = p_state AND a.browser_hash = p_browser
                AND a.expires_at > statement_timestamp()
            RETURNING a.nonce::text, a.code_verifier::text;
        END
    """,
    "auth_issue_session(bytea, text, text)": """
        CREATE FUNCTION %1$I.auth_issue_session(
            p_token bytea, p_issuer text, p_subject text
        )
        RETURNS uuid
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            INSERT INTO %1$I.auth_sessions
                (token_hash, user_id, user_revision, created_at, last_seen_at, expires_at)
            SELECT p_token, u.id, u.auth_revision, statement_timestamp(),
                   statement_timestamp(), statement_timestamp() + interval '8 hours'
            FROM %1$I.users AS u
            WHERE u.issuer = p_issuer AND u.subject = p_subject AND u.active
            RETURNING user_id;
        END
    """,
    "auth_touch_session(bytea)": """
        CREATE FUNCTION %1$I.auth_touch_session(p_token bytea)
        RETURNS uuid
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            UPDATE %1$I.auth_sessions AS s
            SET last_seen_at = greatest(s.last_seen_at, statement_timestamp())
            FROM %1$I.users AS u
            WHERE s.token_hash = p_token AND s.user_id = u.id AND u.active
                AND s.user_revision = u.auth_revision AND s.revoked_at IS NULL
                AND s.expires_at > statement_timestamp()
                AND s.last_seen_at + interval '30 minutes' > statement_timestamp()
            RETURNING s.user_id;
        END
    """,
    "auth_revoke_session(bytea)": """
        CREATE FUNCTION %1$I.auth_revoke_session(p_token bytea)
        RETURNS boolean
        LANGUAGE sql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        BEGIN ATOMIC
            UPDATE %1$I.auth_sessions
            SET revoked_at = statement_timestamp()
            WHERE token_hash = p_token AND revoked_at IS NULL
            RETURNING true;
        END
    """,
}


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "auth_revision",
            sa.Uuid(),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.execute("""
        CREATE FUNCTION rotate_user_auth_revision()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            IF OLD.active IS DISTINCT FROM NEW.active THEN
                NEW.auth_revision := gen_random_uuid();
            END IF;
            RETURN NEW;
        END
        $body$
    """)
    op.execute("REVOKE ALL ON FUNCTION rotate_user_auth_revision() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER rotate_user_auth_revision
        BEFORE UPDATE ON users FOR EACH ROW
        EXECUTE FUNCTION rotate_user_auth_revision()
    """)
    op.create_table(
        "auth_login_attempts",
        sa.Column("state_hash", sa.LargeBinary(), primary_key=True),
        sa.Column("browser_hash", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.String(43), nullable=False),
        sa.Column("code_verifier", sa.String(43), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "octet_length(state_hash) = 32 AND octet_length(browser_hash) = 32",
            name="ck_auth_login_hashes",
        ),
        sa.CheckConstraint(
            "nonce ~ '^[A-Za-z0-9_-]{43}$' AND code_verifier ~ '^[A-Za-z0-9_-]{43}$'",
            name="ck_auth_login_values",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_login_expiry"),
    )
    op.create_index("ix_auth_login_expiry", "auth_login_attempts", ["expires_at"])
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.LargeBinary(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("user_revision", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name="ck_auth_session_hash"
        ),
        sa.CheckConstraint(
            "created_at <= last_seen_at AND last_seen_at <= expires_at "
            "AND created_at < expires_at",
            name="ck_auth_session_times",
        ),
    )
    op.create_index("ix_auth_session_user", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_session_expiry", "auth_sessions", ["expires_at"])
    op.execute("REVOKE ALL ON TABLE auth_login_attempts, auth_sessions FROM PUBLIC")
    for signature, body in FUNCTIONS.items():
        name, arguments = signature.split("(", 1)
        op.execute(f"""
            DO $migration$
            DECLARE target_schema name := current_schema();
            BEGIN
                EXECUTE format($definition$ {body} $definition$, target_schema);
                EXECUTE format(
                    'REVOKE ALL ON FUNCTION %I.{name}({arguments} FROM PUBLIC',
                    target_schema
                );
            END;
            $migration$
        """)


def downgrade() -> None:
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION {signature}")
    op.drop_table("auth_sessions")
    op.drop_table("auth_login_attempts")
    op.execute("DROP TRIGGER rotate_user_auth_revision ON users")
    op.execute("DROP FUNCTION rotate_user_auth_revision()")
    op.drop_column("users", "auth_revision")
