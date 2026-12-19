"""Add users and memberships"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("issuer", sa.String(length=512, collation="C"), nullable=False),
        sa.Column("subject", sa.String(length=255, collation="C"), nullable=False),
        sa.Column("language", sa.String(length=2), server_default="it", nullable=False),
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("issuer ~ '[^[:space:]]'", name="ck_users_issuer"),
        sa.CheckConstraint("language IN ('it', 'en')", name="ck_users_language"),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name="ck_users_name"),
        sa.CheckConstraint("subject ~ '[^[:space:]]'", name="ck_users_subject"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("issuer", "subject", name="uq_users_identity"),
    )
    op.create_table(
        "memberships",
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column(
            "access_revision",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'suspended')", name="ck_memberships_status"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("company_id", "user_id"),
    )
    op.create_index("ix_memberships_user", "memberships", ["user_id"], unique=False)

    # Changing a linked identity would transfer all of its memberships.
    op.execute("""
        CREATE FUNCTION protect_user_identity() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.issuer IS DISTINCT FROM OLD.issuer
               OR NEW.subject IS DISTINCT FROM OLD.subject THEN
                RAISE EXCEPTION 'User identity cannot be reassigned'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER user_identity_before_update
        BEFORE UPDATE OF issuer, subject ON users
        FOR EACH ROW EXECUTE FUNCTION protect_user_identity()
    """)

    op.execute("""
        CREATE FUNCTION refresh_membership_revision() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.company_id IS DISTINCT FROM OLD.company_id
               OR NEW.user_id IS DISTINCT FROM OLD.user_id THEN
                RAISE EXCEPTION 'Membership keys cannot be reassigned'
                    USING ERRCODE = '23514';
            END IF;
            NEW.access_revision := gen_random_uuid();
            RETURN NEW;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER membership_revision_before_update
        BEFORE UPDATE ON memberships
        FOR EACH ROW EXECUTE FUNCTION refresh_membership_revision()
    """)


def downgrade() -> None:
    op.drop_index("ix_memberships_user", table_name="memberships")
    op.drop_table("memberships")
    op.execute("DROP FUNCTION refresh_membership_revision()")
    op.drop_table("users")
    op.execute("DROP FUNCTION protect_user_identity()")
