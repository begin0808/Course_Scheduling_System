"""v1.9.7:課表上指定超鐘點節次。

新增一張表,不改既有資料表與資料。

Revision ID: 0025_overtime_slots
Revises: 0024_homeroom_swaps
"""

import sqlalchemy as sa

from alembic import op

revision = "0025_overtime_slots"
down_revision = "0024_homeroom_swaps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "overtime_slots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("semester_id", sa.Integer(),
                  sa.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("teacher_id", sa.Integer(),
                  sa.ForeignKey("teachers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("period_no", sa.Integer(), nullable=False),
        sa.UniqueConstraint("semester_id", "teacher_id", "weekday", "period_no",
                            name="uq_overtime_slots_teacher_slot"),
    )
    op.create_index("ix_overtime_slots_semester_id", "overtime_slots", ["semester_id"])
    op.create_index("ix_overtime_slots_teacher_id", "overtime_slots", ["teacher_id"])


def downgrade() -> None:
    op.drop_table("overtime_slots")
