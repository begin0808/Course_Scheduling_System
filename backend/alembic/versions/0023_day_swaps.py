"""v1.7.10:上課日對調(兩天整天或半天對調課表;全校或指定班級)。

新增兩張表,不改既有資料表與資料。之後新設的對調,設定時會列出那兩天已經登記的
請假與調課(照原本的課表列出的),由組長自行處理。

Revision ID: 0023_day_swaps
Revises: 0022_triangle_swaps
"""

import sqlalchemy as sa

from alembic import op

revision = "0023_day_swaps"
down_revision = "0022_triangle_swaps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "day_swaps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("semester_id", sa.Integer(),
                  sa.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date_a", sa.Date(), nullable=False),
        sa.Column("date_b", sa.Date(), nullable=False),
        sa.Column("part", sa.String(length=16), nullable=False),
        sa.Column("whole_school", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("created_by_name", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    for col in ("semester_id", "date_a", "date_b"):
        op.create_index(f"ix_day_swaps_{col}", "day_swaps", [col])
    op.create_table(
        "day_swap_classes",
        sa.Column("day_swap_id", sa.Integer(),
                  sa.ForeignKey("day_swaps.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("class_unit_id", sa.Integer(),
                  sa.ForeignKey("class_units.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_day_swap_classes_class_unit_id", "day_swap_classes", ["class_unit_id"])


def downgrade() -> None:
    op.drop_table("day_swap_classes")
    op.drop_table("day_swaps")
