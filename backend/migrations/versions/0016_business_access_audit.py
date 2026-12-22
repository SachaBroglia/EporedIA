"""Record protected JSON operations and scoped permission refusals."""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

ORIGINAL = """
    (action = 'company.select' AND outcome = 'success' AND site_id IS NULL
     AND resource_id = company_id) OR
    (action = 'archive.ready' AND outcome = 'success') OR
    (action = 'audit.read' AND outcome IN ('success','denied')
     AND site_id IS NULL AND resource_id = company_id)
"""
PREVIOUS = ORIGINAL + """
    OR (action = 'archive.list' AND outcome = 'success' AND resource_id = company_id)
    OR (action IN ('archive.download','archive.ask') AND outcome = 'success')
    OR (action IN ('archive.list','archive.download','archive.ask','archive.upload',
                   'archive.read_check','archive.upload_check')
        AND outcome = 'denied' AND resource_id = company_id AND site_id IS NULL)
"""

EXTENDED = PREVIOUS + """
    OR (action IN ('assistant.generate','documents.upload','documents.ask')
        AND outcome IN ('success','denied') AND resource_id = company_id AND site_id IS NULL)
    OR (action IN ('assistant.check','documents.upload_check','documents.ask_check','company.select')
        AND outcome = 'denied' AND resource_id = company_id AND site_id IS NULL)
"""
SIGNATURE = "audit_business_event(bytea, uuid, text, boolean)"

EVENT = """
    CREATE FUNCTION %1$I.audit_business_event(
        p_token bytea, p_context uuid, p_action text, p_denied boolean
    ) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS $body$
    DECLARE
        v_company uuid;
        v_user uuid;
        v_required text[];
    BEGIN
        IF p_denied IS NULL OR p_action IS NULL OR p_action NOT IN (
            'assistant.generate','documents.upload','documents.ask',
            'assistant.check','documents.upload_check','documents.ask_check','company.select'
        ) THEN
            RETURN false;
        END IF;
        IF NOT p_denied THEN
            CASE p_action
                WHEN 'assistant.generate' THEN v_required := ARRAY['assistant.generate'];
                WHEN 'documents.upload' THEN v_required := ARRAY['documents.upload','documents.read'];
                WHEN 'documents.ask' THEN v_required := ARRAY['documents.upload','documents.read','documents.ask'];
                ELSE RETURN false;
            END CASE;
        END IF;

        -- The supplied context can identify only an existing live selection.
        -- Lock the same authority rows as the archive release recorder.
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
            RETURN false;
        END IF;
        IF NOT p_denied AND (
            SELECT count(DISTINCT rp.permission_code)
            FROM %1$I.role_assignments ra
            JOIN %1$I.role_permissions rp
              ON rp.company_id = ra.company_id AND rp.role_id = ra.role_id
            WHERE ra.company_id = v_company AND ra.user_id = v_user
              AND ra.scope = 'company' AND rp.permission_code = ANY(v_required)
        ) <> cardinality(v_required) THEN
            RETURN false;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM %1$I.auth_sessions
            WHERE token_hash = p_token AND context_id = p_context
              AND expires_at > clock_timestamp()
              AND last_seen_at + interval '30 minutes' > clock_timestamp()
        ) THEN
            RETURN false;
        END IF;
        INSERT INTO %1$I.audit_events
            (company_id, user_id, action, outcome, resource_id)
        VALUES (v_company, v_user, p_action,
                CASE WHEN p_denied THEN 'denied' ELSE 'success' END, v_company);
        RETURN true;
    END;
    $body$
"""


def upgrade() -> None:
    op.drop_constraint("ck_audit_event_shape", "audit_events", type_="check")
    op.create_check_constraint("ck_audit_event_shape", "audit_events", EXTENDED)
    op.execute(f"""
        DO $migration$
        BEGIN
            EXECUTE format($definition$ {EVENT} $definition$, current_schema());
        END;
        $migration$
    """)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")


def downgrade() -> None:
    op.create_check_constraint("ck_audit_before_business", "audit_events", PREVIOUS)
    op.drop_constraint("ck_audit_event_shape", "audit_events", type_="check")
    op.execute("""
        ALTER TABLE audit_events RENAME CONSTRAINT ck_audit_before_business
        TO ck_audit_event_shape
    """)
    op.execute(f"DROP FUNCTION {SIGNATURE}")
