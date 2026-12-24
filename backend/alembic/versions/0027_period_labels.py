"""v1.9.11:不排課的格子可以自己填名稱(如「教學研究」)。

periods 加一個欄位,既有資料一律空白,不影響原本的顯示。

Revision ID: 0027_period_labels
Revises: 0026_overtime_slot_locks
"""

import sqlalchemy as sa

from alembic import op

revision = "0027_period_labels"
down_revision = "0026_overtime_slot_locks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "periods",
        sa.Column("label", sa.String(32), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("periods", "label")
