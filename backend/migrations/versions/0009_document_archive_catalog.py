"""Add a tenant-scoped metadata catalog for long-lived documents."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

USER_ID = "NULLIF(pg_catalog.current_setting('eporedia.user_id', true), '')::uuid"
COMPANY_ID = "NULLIF(pg_catalog.current_setting('eporedia.company_id', true), '')::uuid"

DOCUMENT_READ = f"""
    company_id = {COMPANY_ID}
    AND EXISTS (SELECT 1 FROM companies WHERE companies.id = archive_documents.company_id)
    AND EXISTS (
        SELECT 1
        FROM role_assignments AS ra
        JOIN role_permissions AS rp
          ON rp.company_id = ra.company_id AND rp.role_id = ra.role_id
        WHERE ra.company_id = archive_documents.company_id
          AND ra.user_id = {USER_ID}
          AND rp.permission_code = 'archive.read'
          AND (
            ra.scope = 'company'
            OR (
                ra.scope = 'site' AND ra.site_id = archive_documents.site_id
                AND EXISTS (
                    SELECT 1 FROM sites
                    WHERE sites.company_id = archive_documents.company_id
                      AND sites.id = archive_documents.site_id AND sites.active
                )
            )
          )
    )
"""
VERSION_READ = f"""
    company_id = {COMPANY_ID}
    AND EXISTS (
        SELECT 1 FROM archive_documents
        WHERE archive_documents.company_id = archive_versions.company_id
          AND archive_documents.id = archive_versions.document_id
    )
"""


def upgrade() -> None:
    op.bulk_insert(
        sa.table("permissions", sa.column("code", sa.String(80))),
        [{"code": "archive.read"}],
    )
    op.create_table(
        "archive_documents",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "company_id",
            sa.Uuid(),
            sa.ForeignKey("companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("site_id", sa.Uuid()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("document_date", sa.Date()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("company_id", "id", name="uq_archive_documents_company_id"),
        sa.ForeignKeyConstraint(
            ["company_id", "site_id"],
            ["sites.company_id", "sites.id"],
            name="fk_archive_documents_site",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "created_by"],
            ["memberships.company_id", "memberships.user_id"],
            name="fk_archive_documents_creator",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("title ~ '[^[:space:]]'", name="ck_archive_documents_title"),
        sa.CheckConstraint(
            "category ~ '^[a-z][a-z0-9_]*$'", name="ck_archive_documents_category"
        ),
    )
    op.create_index(
        "ix_archive_documents_date",
        "archive_documents",
        ["company_id", "document_date", "id"],
    )
    op.create_index(
        "ix_archive_documents_site", "archive_documents", ["company_id", "site_id"]
    )
    op.create_table(
        "archive_versions",
        sa.Column(
            "id",
            sa.Uuid(),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(127), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("sha256_digest", sa.LargeBinary(), nullable=False),
        sa.Column(
            "storage_state", sa.String(16), nullable=False, server_default="pending"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "document_id"],
            ["archive_documents.company_id", "archive_documents.id"],
            name="fk_archive_versions_document",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["company_id", "created_by"],
            ["memberships.company_id", "memberships.user_id"],
            name="fk_archive_versions_creator",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id",
            "document_id",
            "version_number",
            name="uq_archive_versions_number",
        ),
        sa.CheckConstraint("version_number > 0", name="ck_archive_versions_number"),
        sa.CheckConstraint(
            "original_filename ~ '[^[:space:]]' "
            "AND original_filename NOT IN ('.', '..') "
            "AND position('/' in original_filename) = 0 "
            "AND position(chr(92) in original_filename) = 0 "
            "AND original_filename !~ '[[:cntrl:]]'",
            name="ck_archive_versions_filename",
        ),
        sa.CheckConstraint(
            "content_type ~ '^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$'",
            name="ck_archive_versions_content_type",
        ),
        sa.CheckConstraint("byte_size > 0", name="ck_archive_versions_size"),
        sa.CheckConstraint(
            "octet_length(sha256_digest) = 32", name="ck_archive_versions_digest"
        ),
        sa.CheckConstraint(
            "storage_state IN ('pending', 'ready', 'failed')",
            name="ck_archive_versions_state",
        ),
    )
    for table, predicate in (
        ("archive_documents", DOCUMENT_READ),
        ("archive_versions", VERSION_READ),
    ):
        op.execute(f"REVOKE ALL ON TABLE {table} FROM PUBLIC")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # No write policies: this milestone cannot create or change archive files.
        op.execute(
            f"CREATE POLICY tenant_read ON {table} FOR SELECT USING ({predicate})"
        )


def downgrade() -> None:
    # Do not silently discard a populated long-lived archive.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM archive_documents)
                OR EXISTS (SELECT 1 FROM archive_versions) THEN
                RAISE EXCEPTION 'Archive is not empty; downgrade refused';
            END IF;
        END;
        $$
    """)
    op.drop_table("archive_versions")
    op.drop_table("archive_documents")
    # FK RESTRICT also refuses downgrade if archive.read was granted.
    op.execute("DELETE FROM permissions WHERE code = 'archive.read'")
