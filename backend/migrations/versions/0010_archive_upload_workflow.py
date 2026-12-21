"""Add narrow session-bound reservation and finalization of archive uploads."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

LIVE = """
    s.token_hash = p_token AND s.context_id = p_context
    AND s.revoked_at IS NULL AND s.user_revision = u.auth_revision
    AND u.active AND c.active AND m.status = 'active'
    AND m.access_revision = s.selected_revision
    AND s.expires_at > clock_timestamp()
    AND s.last_seen_at + interval '30 minutes' > clock_timestamp()
"""
# The helper is private. Both exposed functions use it under the owner
# identity, with only schema-qualified relations and a pinned search_path.
FUNCTIONS = {
    "archive_upload_context(bytea, uuid, uuid)": f"""
        CREATE FUNCTION %1$I.archive_upload_context(
            p_token bytea, p_context uuid, p_site uuid
        ) RETURNS TABLE(out_company_id uuid, out_user_id uuid)
        LANGUAGE plpgsql
        SET search_path = pg_catalog, pg_temp
        AS $body$
        DECLARE
            v_company uuid;
            v_user uuid;
        BEGIN
            SELECT c.id, u.id INTO v_company, v_user
            FROM %1$I.auth_sessions s
            JOIN %1$I.users u ON u.id = s.user_id
            JOIN %1$I.companies c ON c.id = s.selected_company_id
            JOIN %1$I.memberships m ON m.company_id = c.id AND m.user_id = u.id
            WHERE {LIVE}
            -- Serialize with session switches, user/membership revocation
            -- and retries from another session belonging to the same user.
            FOR UPDATE OF s, u, m FOR SHARE OF c;
            IF NOT FOUND THEN
                RETURN;
            END IF;
            IF p_site IS NOT NULL THEN
                PERFORM 1 FROM %1$I.sites
                WHERE id = p_site AND company_id = v_company AND active
                FOR SHARE;
                IF NOT FOUND THEN
                    RETURN;
                END IF;
            END IF;
            -- Both actions must match a grant of the required scope.
            -- Company-wide grants for unrelated actions cannot expand
            -- a site-only archive grant.
            IF (
                SELECT count(DISTINCT rp.permission_code)
                FROM %1$I.role_assignments ra
                JOIN %1$I.role_permissions rp
                  ON rp.company_id = ra.company_id AND rp.role_id = ra.role_id
                WHERE ra.company_id = v_company AND ra.user_id = v_user
                  AND rp.permission_code IN ('archive.read', 'archive.upload')
                  AND (
                    ra.scope = 'company'
                    OR (ra.scope = 'site' AND p_site IS NOT NULL AND ra.site_id = p_site)
                  )
            ) <> 2 THEN
                RETURN;
            END IF;
            -- Recheck after all locks and scope checks, including the clock.
            PERFORM 1 FROM %1$I.auth_sessions s
            JOIN %1$I.users u ON u.id = s.user_id
            JOIN %1$I.companies c ON c.id = s.selected_company_id
            JOIN %1$I.memberships m ON m.company_id = c.id AND m.user_id = u.id
            WHERE {LIVE};
            IF NOT FOUND THEN
                RETURN;
            END IF;
            RETURN QUERY SELECT v_company, v_user;
        END;
        $body$
    """,
    "archive_reserve_upload(bytea, uuid, uuid, uuid, text, text, date, text, text, bigint, bytea)": """
        CREATE FUNCTION %1$I.archive_reserve_upload(
            p_token bytea, p_context uuid, p_request uuid, p_site uuid,
            p_title text, p_category text, p_date date,
            p_filename text, p_content_type text, p_size bigint, p_digest bytea
        ) RETURNS TABLE(out_company_id uuid, out_document_id uuid,
                        out_version_id uuid, out_state text)
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
        DECLARE
            v_company uuid;
            v_user uuid;
            v_document uuid;
            v_version uuid;
            v_existing record;
        BEGIN
            IF p_request IS NULL OR p_size IS NULL OR p_size NOT BETWEEN 1 AND 10485760
                OR p_digest IS NULL OR octet_length(p_digest) <> 32
                OR p_title IS NULL OR p_category IS NULL OR p_filename IS NULL
                OR p_content_type IS NULL
                OR p_content_type NOT IN ('application/pdf', 'image/jpeg', 'image/png') THEN
                RETURN;
            END IF;
            SELECT a.out_company_id, a.out_user_id INTO v_company, v_user
            FROM %1$I.archive_upload_context(p_token, p_context, p_site) a;
            IF NOT FOUND THEN
                RETURN;
            END IF;
            -- The user-wide request key cannot accidentally be re-used
            -- after switching to a different company. The user lock above
            -- serializes short reservations even across multiple sessions.
            SELECT d.id AS document_id, d.company_id, d.site_id,
                   d.title, d.category, d.document_date, v.id AS version_id,
                   v.original_filename, v.content_type, v.byte_size,
                   v.sha256_digest, v.storage_state
            INTO v_existing
            FROM %1$I.archive_versions v
            JOIN %1$I.archive_documents d
              ON d.company_id = v.company_id AND d.id = v.document_id
            WHERE v.created_by = v_user AND v.upload_request_id = p_request;
            IF FOUND THEN
                IF v_existing.company_id <> v_company
                    OR v_existing.site_id IS DISTINCT FROM p_site
                    OR v_existing.title IS DISTINCT FROM p_title
                    OR v_existing.category IS DISTINCT FROM p_category
                    OR v_existing.document_date IS DISTINCT FROM p_date
                    OR v_existing.original_filename IS DISTINCT FROM p_filename
                    OR v_existing.content_type IS DISTINCT FROM p_content_type
                    OR v_existing.byte_size IS DISTINCT FROM p_size
                    OR v_existing.sha256_digest IS DISTINCT FROM p_digest
                    OR v_existing.storage_state NOT IN ('pending', 'ready') THEN
                    RETURN;
                END IF;
                RETURN QUERY SELECT v_company, v_existing.document_id,
                    v_existing.version_id, v_existing.storage_state::text;
                RETURN;
            END IF;
            INSERT INTO %1$I.archive_documents
                (company_id, site_id, created_by, title, category, document_date)
            VALUES (v_company, p_site, v_user, p_title, p_category, p_date)
            RETURNING id INTO v_document;
            INSERT INTO %1$I.archive_versions
                (company_id, document_id, created_by, version_number,
                 upload_request_id, original_filename, content_type,
                 byte_size, sha256_digest)
            VALUES (v_company, v_document, v_user, 1, p_request,
                    p_filename, p_content_type, p_size, p_digest)
            RETURNING id INTO v_version;
            RETURN QUERY SELECT v_company, v_document, v_version, 'pending'::text;
        END;
        $body$
    """,
    "archive_confirm_upload(bytea, uuid, uuid, uuid, uuid, bigint, bytea)": """
        CREATE FUNCTION %1$I.archive_confirm_upload(
            p_token bytea, p_context uuid, p_request uuid, p_site uuid,
            p_version uuid, p_size bigint, p_digest bytea
        ) RETURNS boolean
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $body$
        DECLARE
            v_company uuid;
            v_user uuid;
            v_found uuid;
        BEGIN
            SELECT a.out_company_id, a.out_user_id INTO v_company, v_user
            FROM %1$I.archive_upload_context(p_token, p_context, p_site) a;
            IF NOT FOUND THEN
                RETURN false;
            END IF;
            -- Only the trusted service calls this after verified storage.
            -- PostgreSQL cannot independently inspect the storage provider.
            UPDATE %1$I.archive_versions v SET storage_state = 'ready'
            FROM %1$I.archive_documents d
            WHERE v.company_id = v_company AND v.created_by = v_user
                AND v.id = p_version AND v.upload_request_id = p_request
                AND v.byte_size = p_size AND v.sha256_digest = p_digest
                AND v.storage_state IN ('pending', 'ready')
                AND d.company_id = v.company_id AND d.id = v.document_id
                AND d.site_id IS NOT DISTINCT FROM p_site
            RETURNING v.id INTO v_found;
            RETURN FOUND;
        END;
        $body$
    """,
}


def upgrade() -> None:
    op.add_column("archive_versions", sa.Column("upload_request_id", sa.Uuid()))
    op.create_unique_constraint(
        "uq_archive_versions_upload_request",
        "archive_versions",
        ["created_by", "upload_request_id"],
    )
    op.bulk_insert(
        sa.table("permissions", sa.column("code", sa.String(80))),
        [{"code": "archive.upload"}],
    )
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
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM archive_versions WHERE upload_request_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Archive upload history exists; downgrade refused';
            END IF;
        END;
        $$
    """)
    for signature in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("DELETE FROM permissions WHERE code = 'archive.upload'")
    op.drop_constraint(
        "uq_archive_versions_upload_request", "archive_versions", type_="unique"
    )
    op.drop_column("archive_versions", "upload_request_id")
