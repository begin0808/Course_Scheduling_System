"""v1.9.8:鎖定超鐘點節次。

新增一張表,不改既有資料表與資料。

Revision ID: 0026_overtime_slot_locks
Revises: 0025_overtime_slots
"""

import sqlalchemy as sa

from alembic import op

revision = "0026_overtime_slot_locks"
down_revision = "0025_overtime_slots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "overtime_slot_locks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("semester_id", sa.Integer(),
                  sa.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("locked_by", sa.String(64), nullable=False, server_default=""),
        sa.Column("locked_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("semester_id", name="uq_overtime_slot_locks_semester_id"),
    )


def downgrade() -> None:
    op.drop_table("overtime_slot_locks")
