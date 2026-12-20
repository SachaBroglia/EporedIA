"""Bounded removal of expired/terminal authentication records."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQL-standard body binds schema-qualified tables at creation. The
    # procedure accepts no caller-supplied table names, timestamps or limits.
    op.execute("""
        DO $migration$
        DECLARE target_schema name := current_schema();
        BEGIN
            EXECUTE format($definition$
                CREATE FUNCTION %1$I.auth_purge_expired()
                RETURNS TABLE(attempts_deleted bigint, sessions_deleted bigint)
                LANGUAGE sql VOLATILE SECURITY DEFINER
                SET search_path = pg_catalog, pg_temp
                BEGIN ATOMIC
                    WITH expired_attempts AS (
                        SELECT a.state_hash
                        FROM %1$I.auth_login_attempts AS a
                        WHERE a.expires_at <= statement_timestamp()
                        ORDER BY a.expires_at, a.state_hash
                        LIMIT 200
                        FOR UPDATE OF a SKIP LOCKED
                    ), removed_attempts AS (
                        DELETE FROM %1$I.auth_login_attempts AS a
                        USING expired_attempts AS expired
                        WHERE a.state_hash = expired.state_hash
                        RETURNING 1
                    ), terminal_sessions AS (
                        SELECT s.token_hash
                        FROM %1$I.auth_sessions AS s
                        JOIN %1$I.users AS u ON u.id = s.user_id
                        WHERE s.revoked_at IS NOT NULL
                            OR s.expires_at <= statement_timestamp()
                            OR s.last_seen_at + interval '30 minutes'
                                <= statement_timestamp()
                            OR NOT u.active
                            OR s.user_revision <> u.auth_revision
                        ORDER BY s.expires_at, s.token_hash
                        LIMIT 200
                        FOR UPDATE OF s SKIP LOCKED
                    ), removed_sessions AS (
                        DELETE FROM %1$I.auth_sessions AS s
                        USING terminal_sessions AS terminal
                        WHERE s.token_hash = terminal.token_hash
                        RETURNING 1
                    )
                    SELECT (SELECT count(*) FROM removed_attempts),
                           (SELECT count(*) FROM removed_sessions);
                END
            $definition$, target_schema);
            EXECUTE format(
                'REVOKE ALL ON FUNCTION %I.auth_purge_expired() FROM PUBLIC',
                target_schema
            );
        END;
        $migration$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION auth_purge_expired()")
