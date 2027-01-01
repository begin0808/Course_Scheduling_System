"""v1.9.22:手機/平板巡堂。

- patrol_records:巡堂時點一班存一筆。科目、老師、教室存當時的文字,課表之後改了紀錄不跟著變。
- patrol_users:教學組長指定的巡堂人員(校長、各處室主任等;組長、教務主任、管理員不必指定)。

學校開放後才會用到(預設關閉)。

Revision ID: 0031_patrol_records
Revises: 0030_leave_proposed_substitute
"""

import sqlalchemy as sa

from alembic import op

revision = "0031_patrol_records"
down_revision = "0030_leave_proposed_substitute"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patrol_users",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  primary_key=True),
    )
    op.create_table(
        "patrol_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("semester_id", sa.Integer(),
                  sa.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("period_no", sa.Integer(), nullable=False),
        sa.Column("period_name", sa.String(32), nullable=False, server_default=""),
        sa.Column("target", sa.String(24), nullable=False),
        sa.Column("target_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("subject", sa.Text(), nullable=False, server_default=""),
        sa.Column("teacher", sa.Text(), nullable=False, server_default=""),
        sa.Column("room", sa.Text(), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("teaching", sa.Text(), nullable=False, server_default=""),
        sa.Column("learning", sa.Text(), nullable=False, server_default=""),
        sa.Column("remark", sa.String(200), nullable=False, server_default=""),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("patroller_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(),
                  nullable=False),
        sa.UniqueConstraint("semester_id", "date", "period_no", "target", "user_id",
                            name="uq_patrol_record"),
    )
    op.create_index("ix_patrol_records_date", "patrol_records", ["date"])
    op.create_index("ix_patrol_records_user_id", "patrol_records", ["user_id"])


def downgrade() -> None:
    op.drop_table("patrol_records")
    op.drop_table("patrol_users")
