"""Restrict tenant metadata reads under a non-owner runtime role."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Missing or reset transaction-local context is NULL/empty. Invalid UUIDs
# fail the query rather than selecting any tenant.
USER_ID = "NULLIF(pg_catalog.current_setting('eporedia.user_id', true), '')::uuid"
COMPANY_ID = "NULLIF(pg_catalog.current_setting('eporedia.company_id', true), '')::uuid"

# Keep policy dependencies acyclic: users -> memberships -> companies ->
# tenant tables. Role metadata is visible only for this user's assignments.
POLICIES = {
    "users": f"id = {USER_ID} AND active AND {COMPANY_ID} IS NOT NULL",
    "memberships": f"""
        company_id = {COMPANY_ID} AND user_id = {USER_ID} AND status = 'active'
        AND EXISTS (SELECT 1 FROM users WHERE users.id = memberships.user_id)
    """,
    "companies": f"""
        id = {COMPANY_ID} AND active
        AND EXISTS (
            SELECT 1 FROM memberships WHERE memberships.company_id = companies.id
        )
    """,
    "sites": f"""
        company_id = {COMPANY_ID}
        AND EXISTS (SELECT 1 FROM companies WHERE companies.id = sites.company_id)
    """,
    "role_assignments": f"""
        company_id = {COMPANY_ID} AND user_id = {USER_ID}
        AND EXISTS (
            SELECT 1 FROM companies WHERE companies.id = role_assignments.company_id
        )
    """,
    "roles": f"""
        company_id = {COMPANY_ID}
        AND EXISTS (
            SELECT 1 FROM role_assignments
            WHERE role_assignments.company_id = roles.company_id
              AND role_assignments.role_id = roles.id
        )
    """,
    "role_permissions": f"""
        company_id = {COMPANY_ID}
        AND EXISTS (
            SELECT 1 FROM role_assignments
            WHERE role_assignments.company_id = role_permissions.company_id
              AND role_assignments.role_id = role_permissions.role_id
        )
    """,
}


def upgrade() -> None:
    for table, predicate in POLICIES.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # No write policies: runtime reads only. Owner bypass is intentional
        # for migrations and development fixtures, never HTTP requests.
        op.execute(f"""
            CREATE POLICY tenant_read ON {table}
            FOR SELECT USING ({predicate})
        """)


def downgrade() -> None:
    # Removing RLS while table or column grants remain could silently expose
    # every tenant. Require the operator to revoke non-owner ACLs first.
    for table in POLICIES:
        op.execute(f"""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM pg_class c
                    CROSS JOIN LATERAL aclexplode(c.relacl) acl
                    WHERE c.oid = '{table}'::regclass
                      AND acl.grantee <> c.relowner
                ) OR EXISTS (
                    SELECT 1 FROM pg_class c
                    JOIN pg_attribute a ON a.attrelid = c.oid
                    CROSS JOIN LATERAL aclexplode(a.attacl) acl
                    WHERE c.oid = '{table}'::regclass
                      AND acl.grantee <> c.relowner
                ) THEN
                    RAISE EXCEPTION 'Revoke non-owner grants before removing tenant policies';
                END IF;
            END;
            $$
        """)
    for table in reversed(POLICIES):
        op.execute(f"DROP POLICY tenant_read ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
