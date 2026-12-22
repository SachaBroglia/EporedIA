"""Record committed company selections, ready versions and audit decisions."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# Only the trusted writers of the source rows can fire these invoker triggers.
FUNCTIONS = {
    "log_company_selection()": """
        CREATE FUNCTION %1$I.log_company_selection()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        BEGIN
            INSERT INTO %1$I.audit_events
                (company_id, user_id, action, outcome, resource_id)
            VALUES (NEW.selected_company_id, NEW.user_id, 'company.select',
                    'success', NEW.selected_company_id);
            RETURN NULL;
        END;
        $body$
    """,
    "log_ready_version()": """
        CREATE FUNCTION %1$I.log_ready_version()
        RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        DECLARE
            v_site uuid;
        BEGIN
            IF TG_OP = 'UPDATE' AND OLD.storage_state = 'ready' THEN
                RETURN NULL;
            END IF;
            SELECT d.site_id INTO STRICT v_site
            FROM %1$I.archive_documents d
            WHERE d.id = NEW.document_id AND d.company_id = NEW.company_id;
            INSERT INTO %1$I.audit_events
                (company_id, site_id, user_id, action, outcome, resource_id)
            VALUES (NEW.company_id, v_site, NEW.created_by, 'archive.ready',
                    'success', NEW.id);
            RETURN NULL;
        END;
        $body$
    """,
    "audit_recent(bytea, uuid)": """
        CREATE FUNCTION %1$I.audit_recent(p_token bytea, p_context uuid)
        RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
        DECLARE
            v_company uuid;
            v_user uuid;
            v_result jsonb;
        BEGIN
            SELECT c.id, u.id INTO v_company, v_user
            FROM %1$I.auth_sessions s
            JOIN %1$I.users u ON u.id = s.user_id
            JOIN %1$I.companies c ON c.id = s.selected_company_id
            JOIN %1$I.memberships m ON m.company_id = c.id AND m.user_id = u.id
            WHERE s.token_hash = p_token AND s.context_id = p_context
              AND s.revoked_at IS NULL AND s.user_revision = u.auth_revision
              AND u.active AND c.active AND m.status = 'active'
              AND m.access_revision = s.selected_revision
              AND s.expires_at > clock_timestamp()
              AND s.last_seen_at + interval '30 minutes' > clock_timestamp()
            FOR UPDATE OF s FOR SHARE OF u, m, c;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            IF EXISTS (
                SELECT 1 FROM %1$I.role_assignments ra
                JOIN %1$I.role_permissions rp
                  ON rp.company_id = ra.company_id AND rp.role_id = ra.role_id
                WHERE ra.company_id = v_company AND ra.user_id = v_user
                  AND ra.scope = 'company' AND rp.permission_code = 'audit.read'
            ) THEN
                SELECT coalesce(jsonb_agg(to_jsonb(e) ORDER BY e.occurred_at DESC,
                    e.id DESC), '[]'::jsonb) INTO v_result
                FROM (
                    SELECT id, occurred_at, company_id, site_id, user_id,
                           action, outcome, resource_id
                    FROM %1$I.audit_events WHERE company_id = v_company
                    ORDER BY occurred_at DESC, id DESC LIMIT 50
                ) e;
            END IF;
            -- Do not release a result after a lock wait outlives the session.
            IF NOT EXISTS (
                SELECT 1 FROM %1$I.auth_sessions s
                WHERE s.token_hash = p_token AND s.context_id = p_context
                  AND s.expires_at > clock_timestamp()
                  AND s.last_seen_at + interval '30 minutes' > clock_timestamp()
            ) THEN
                RETURN NULL;
            END IF;
            INSERT INTO %1$I.audit_events
                (company_id, user_id, action, outcome, resource_id)
            VALUES (v_company, v_user, 'audit.read',
                    CASE WHEN v_result IS NULL THEN 'denied' ELSE 'success' END,
                    v_company);
            RETURN v_result;
        END;
        $body$
    """,
}


def upgrade() -> None:
    op.bulk_insert(
        sa.table("permissions", sa.column("code", sa.String(80))),
        [{"code": "audit.read"}, {"code": "audit.export"}],
    )
    op.create_table(
        "audit_events",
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
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid()),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid()),
        sa.Column("delegation_id", sa.Uuid()),
        sa.Column("draft_id", sa.Uuid()),
        sa.Column("approval_id", sa.Uuid()),
        sa.CheckConstraint(
            "(action = 'company.select' AND outcome = 'success' AND site_id IS NULL "
            "AND resource_id = company_id) OR "
            "(action = 'archive.ready' AND outcome = 'success') OR "
            "(action = 'audit.read' AND outcome IN ('success','denied') "
            "AND site_id IS NULL AND resource_id = company_id)",
            name="ck_audit_event_shape",
        ),
    )
    op.create_index(
        "ix_audit_company_time", "audit_events", ["company_id", "occurred_at", "id"]
    )
    op.execute("REVOKE ALL ON audit_events FROM PUBLIC")
    op.execute("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY")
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
        CREATE TRIGGER audit_selection AFTER UPDATE OF selected_company_id
        ON auth_sessions FOR EACH ROW
        WHEN (NEW.selected_company_id IS NOT NULL AND NEW.context_id <> OLD.context_id)
        EXECUTE FUNCTION log_company_selection()
    """)
    op.execute("""
        CREATE TRIGGER audit_ready AFTER INSERT OR UPDATE OF storage_state
        ON archive_versions FOR EACH ROW WHEN (NEW.storage_state = 'ready')
        EXECUTE FUNCTION log_ready_version()
    """)


def downgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE;
            IF EXISTS (SELECT 1 FROM audit_events) THEN
                RAISE EXCEPTION 'Audit history exists. Refusing downgrade.';
            END IF;
        END;
        $migration$
    """)
    op.execute("DELETE FROM permissions WHERE code IN ('audit.read','audit.export')")
    op.execute("DROP TRIGGER audit_selection ON auth_sessions")
    op.execute("DROP TRIGGER audit_ready ON archive_versions")
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    op.drop_table("audit_events")
