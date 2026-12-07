"""v1.9.0:國小導師調整課表(開放期間內,導師在自己班互換自己的課)。

新增兩張表,不改既有資料表與資料。

Revision ID: 0024_homeroom_swaps
Revises: 0023_day_swaps
"""

import sqlalchemy as sa

from alembic import op

revision = "0024_homeroom_swaps"
down_revision = "0023_day_swaps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "homeroom_windows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("semester_id", sa.Integer(),
                  sa.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("timetable_id", sa.Integer(),
                  sa.ForeignKey("timetables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("opens_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closes_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_name", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("semester_id", name="uq_homeroom_windows_semester"),
    )
    op.create_index("ix_homeroom_windows_semester_id", "homeroom_windows", ["semester_id"])
    op.create_index("ix_homeroom_windows_timetable_id", "homeroom_windows", ["timetable_id"])
    op.create_table(
        "homeroom_swaps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("timetable_id", sa.Integer(),
                  sa.ForeignKey("timetables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("class_unit_id", sa.Integer(),
                  sa.ForeignKey("class_units.id", ondelete="CASCADE"), nullable=False),
        sa.Column("teacher_name", sa.String(length=32), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("entry_a_id", sa.Integer(), nullable=False),
        sa.Column("entry_b_id", sa.Integer(), nullable=False),
        sa.Column("a_weekday", sa.Integer(), nullable=False),
        sa.Column("a_period_no", sa.Integer(), nullable=False),
        sa.Column("b_weekday", sa.Integer(), nullable=False),
        sa.Column("b_period_no", sa.Integer(), nullable=False),
        sa.Column("a_label", sa.String(length=32), nullable=False),
        sa.Column("b_label", sa.String(length=32), nullable=False),
        sa.Column("a_subject", sa.String(length=64), nullable=False),
        sa.Column("b_subject", sa.String(length=64), nullable=False),
        sa.Column("span", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("reverted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reverted_by_name", sa.String(length=64), nullable=True),
    )
    op.create_index("ix_homeroom_swaps_timetable_id", "homeroom_swaps", ["timetable_id"])
    op.create_index("ix_homeroom_swaps_class_unit_id", "homeroom_swaps", ["class_unit_id"])


def downgrade() -> None:
    op.drop_table("homeroom_swaps")
    op.drop_table("homeroom_windows")
