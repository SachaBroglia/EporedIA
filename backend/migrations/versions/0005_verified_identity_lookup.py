"""Allow a minimal active identity lookup without an owner HTTP connection."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQL-standard function body binds the qualified relation at creation.
    # Pin search_path and revoke PUBLIC execution in the same migration.
    # Only the trusted application runtime will receive EXECUTE separately.
    op.execute("""
        DO $migration$
        DECLARE
            target_schema name := current_schema();
        BEGIN
            EXECUTE format($definition$
                CREATE FUNCTION %I.resolve_verified_user(p_issuer text, p_subject text)
                RETURNS uuid
                LANGUAGE sql STABLE SECURITY DEFINER
                SET search_path = pg_catalog, pg_temp
                BEGIN ATOMIC
                    SELECT u.id FROM %I.users AS u
                    WHERE u.issuer = p_issuer AND u.subject = p_subject AND u.active;
                END
            $definition$, target_schema, target_schema);
            EXECUTE format(
                'REVOKE ALL ON FUNCTION %I.resolve_verified_user(text, text) FROM PUBLIC',
                target_schema
            );
        END;
        $migration$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION resolve_verified_user(text, text)")
