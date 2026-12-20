"""Add scoped role grants and rotate affected membership revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# These are action identifiers, not implemented business workflows.
# No role or grant is seeded; all memberships remain unprivileged by default.
PERMISSION_CODES = (
    "access.manage",
    "assistant.generate",
    "documents.upload",
    "documents.read",
    "documents.ask",
    "documents.export",
    "inventory.read",
    "inventory.move",
    "inventory.export",
    "sales.read",
    "sales.edit",
    "sales.export",
    "accounting.read",
    "accounting.draft",
    "accounting.approve",
    "accounting.export",
    "reports.inventory.read",
    "reports.sales.read",
    "reports.accounting.read",
    "reports.export",
)


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_roles_name"),
        sa.UniqueConstraint("company_id", "id", name="uq_roles_company_id"),
        sa.UniqueConstraint("company_id", "name", name="uq_roles_company_name"),
    )
    permissions = op.create_table(
        "permissions",
        sa.Column("code", sa.String(80, collation="C"), nullable=False),
        sa.PrimaryKeyConstraint("code"),
        sa.CheckConstraint(
            "code ~ '^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)+$'",
            name="ck_permissions_code",
        ),
    )
    op.bulk_insert(permissions, [{"code": code} for code in PERMISSION_CODES])
    op.create_table(
        "role_permissions",
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("permission_code", sa.String(80, collation="C"), nullable=False),
        sa.PrimaryKeyConstraint("company_id", "role_id", "permission_code"),
        sa.ForeignKeyConstraint(
            ["company_id", "role_id"],
            ["roles.company_id", "roles.id"],
            ondelete="RESTRICT",
            name="fk_role_permissions_role",
        ),
        sa.ForeignKeyConstraint(
            ["permission_code"], ["permissions.code"], ondelete="RESTRICT"
        ),
    )
    op.create_table(
        "role_assignments",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id", "role_id"],
            ["roles.company_id", "roles.id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_role",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "user_id"],
            ["memberships.company_id", "memberships.user_id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_membership",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_site",
        ),
        sa.CheckConstraint(
            "(scope = 'company' AND site_id IS NULL) OR "
            "(scope = 'site' AND site_id IS NOT NULL)",
            name="ck_role_assignments_scope",
        ),
    )
    op.create_index(
        "uq_role_assignments_company",
        "role_assignments",
        ["company_id", "user_id", "role_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'company'"),
    )
    op.create_index(
        "uq_role_assignments_site",
        "role_assignments",
        ["company_id", "user_id", "role_id", "site_id"],
        unique=True,
        postgresql_where=sa.text("scope = 'site'"),
    )
    op.create_index(
        "ix_role_assignments_role", "role_assignments", ["company_id", "role_id"]
    )

    # Use explicit revoke + grant instead of transferring an existing grant.
    op.execute("""
        CREATE FUNCTION protect_grant_keys() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Revoke and create the grant instead of updating it'
                USING ERRCODE = '23514';
        END;
        $$
    """)
    for table in ("role_permissions", "role_assignments"):
        op.execute(f"""
            CREATE TRIGGER {table}_before_update
            BEFORE UPDATE ON {table}
            FOR EACH ROW EXECUTE FUNCTION protect_grant_keys()
        """)

    # Touch memberships in the same transaction. The 0002 trigger creates
    # a new revision. Conservative company-wide invalidation for role changes
    # avoids missing concurrent assignments; authorization always queries live.
    op.execute("""
        CREATE FUNCTION invalidate_grant_revisions() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            affected_company uuid;
            affected_user uuid;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                affected_company := OLD.company_id;
            ELSE
                affected_company := NEW.company_id;
            END IF;
            IF TG_TABLE_NAME = 'role_assignments' THEN
                IF TG_OP = 'DELETE' THEN
                    affected_user := OLD.user_id;
                ELSE
                    affected_user := NEW.user_id;
                END IF;
                UPDATE memberships SET access_revision = gen_random_uuid()
                WHERE company_id = affected_company AND user_id = affected_user;
            ELSE
                UPDATE memberships SET access_revision = gen_random_uuid()
                WHERE company_id = affected_company;
            END IF;
            RETURN NULL;
        END;
        $$
    """)
    for table in ("role_permissions", "role_assignments"):
        op.execute(f"""
            CREATE TRIGGER {table}_after_change
            AFTER INSERT OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION invalidate_grant_revisions()
        """)
    # Company-wide grants also depend on whether a site is active.
    op.execute("""
        CREATE TRIGGER sites_after_active_change
        AFTER UPDATE OF active ON sites
        FOR EACH ROW WHEN (OLD.active IS DISTINCT FROM NEW.active)
        EXECUTE FUNCTION invalidate_grant_revisions()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER sites_after_active_change ON sites")
    op.drop_table("role_assignments")
    op.drop_table("role_permissions")
    op.execute("DROP FUNCTION invalidate_grant_revisions()")
    op.execute("DROP FUNCTION protect_grant_keys()")
    op.drop_table("permissions")
    op.drop_table("roles")
