"""Introduce a separate, ungranted permission to query archive originals."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.bulk_insert(
        sa.table("permissions", sa.column("code", sa.String(80))),
        [{"code": "archive.ask"}],
    )


def downgrade() -> None:
    # FK RESTRICT prevents silently removing assigned permissions.
    op.execute("DELETE FROM permissions WHERE code = 'archive.ask'")
