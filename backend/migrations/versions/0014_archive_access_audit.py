"""Restrict archive access events to the caller's live company selection."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

PREVIOUS = """
    (action = 'company.select' AND outcome = 'success' AND site_id IS NULL
     AND resource_id = company_id) OR
    (action = 'archive.ready' AND outcome = 'success') OR
    (action = 'audit.read' AND outcome IN ('success','denied')
     AND site_id IS NULL AND resource_id = company_id)
"""
EXTENDED = PREVIOUS + """
    OR (action = 'archive.list' AND outcome = 'success' AND resource_id = company_id)
    OR (action IN ('archive.download','archive.ask') AND outcome = 'success')
    OR (action IN ('archive.list','archive.download','archive.ask','archive.upload',
                   'archive.read_check','archive.upload_check')
        AND outcome = 'denied' AND resource_id = company_id AND site_id IS NULL)
"""
SIGNATURE = "audit_archive_event(bytea, uuid, text, boolean, uuid, uuid, uuid)"

# Keep the identity, company and actual file location server-derived.
EVENT = """
    CREATE FUNCTION %1$I.audit_archive_event(
        p_token bytea, p_context uuid, p_action text, p_denied boolean,
        p_site uuid, p_document uuid, p_version uuid
    ) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
    AS $body$
    DECLARE
        v_company uuid;
        v_user uuid;
        v_site uuid;
        v_required text[] := ARRAY['archive.read'];
    BEGIN
        IF p_denied IS NULL OR p_action IS NULL OR p_action COLLATE "C" NOT IN (
            'archive.list','archive.download','archive.ask','archive.upload',
            'archive.read_check','archive.upload_check'
        ) THEN
            RETURN false;
        END IF;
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

        IF p_denied THEN
            -- Do not resolve or persist untrusted resource identifiers.
            IF p_site IS NOT NULL OR p_document IS NOT NULL OR p_version IS NOT NULL THEN
                RETURN false;
            END IF;
        ELSE
            IF p_site IS NOT NULL THEN
                PERFORM 1 FROM %1$I.sites
                WHERE company_id = v_company AND id = p_site AND active FOR SHARE;
                IF NOT FOUND THEN
                    RETURN false;
                END IF;
            END IF;
            IF p_action = 'archive.list' THEN
                IF p_document IS NOT NULL OR p_version IS NOT NULL THEN
                    RETURN false;
                END IF;
                v_site := p_site;
            ELSIF p_action IN ('archive.download','archive.ask') THEN
                v_required := array_append(v_required, 'archive.download');
                IF p_action = 'archive.ask' THEN
                    v_required := v_required || ARRAY['archive.ask','documents.ask'];
                END IF;
            ELSE
                RETURN false;
            END IF;
            IF (SELECT count(DISTINCT rp.permission_code)
                FROM %1$I.role_assignments ra
                JOIN %1$I.role_permissions rp
                  ON rp.company_id = ra.company_id AND rp.role_id = ra.role_id
                WHERE ra.company_id = v_company AND ra.user_id = v_user
                  AND rp.permission_code = ANY(v_required)
                  AND (ra.scope = 'company'
                       OR (ra.scope = 'site' AND ra.site_id = p_site))
            ) <> cardinality(v_required) THEN
                RETURN false;
            END IF;
            IF p_action <> 'archive.list' THEN
                SELECT d.site_id INTO v_site
                FROM %1$I.archive_documents d
                JOIN %1$I.archive_versions v ON v.company_id = d.company_id
                  AND v.document_id = d.id
                WHERE d.company_id = v_company AND d.id = p_document
                  AND v.id = p_version AND v.storage_state = 'ready'
                  AND (p_site IS NULL OR d.site_id = p_site)
                FOR SHARE OF d, v;
                IF NOT FOUND THEN
                    RETURN false;
                END IF;
            END IF;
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
            (company_id, site_id, user_id, action, outcome, resource_id)
        VALUES (v_company, v_site, v_user, p_action,
                CASE WHEN p_denied THEN 'denied' ELSE 'success' END,
                coalesce(p_version, v_company));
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
    # Validate the narrower constraint before dropping anything. Incompatible
    # history or concurrent writes must prevent a lossy rollback.
    op.create_check_constraint("ck_audit_before_archive", "audit_events", PREVIOUS)
    op.drop_constraint("ck_audit_event_shape", "audit_events", type_="check")
    op.execute("""
        ALTER TABLE audit_events RENAME CONSTRAINT ck_audit_before_archive
        TO ck_audit_event_shape
    """)
    op.execute(f"DROP FUNCTION {SIGNATURE}")
