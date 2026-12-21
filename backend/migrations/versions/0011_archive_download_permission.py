"""Introduce a separate, ungranted permission to retrieve archive originals."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.bulk_insert(
        sa.table("permissions", sa.column("code", sa.String(80))),
        [{"code": "archive.download"}],
    )


def downgrade() -> None:
    # FK RESTRICT prevents silently removing assigned permissions.
    op.execute("DELETE FROM permissions WHERE code = 'archive.download'")
