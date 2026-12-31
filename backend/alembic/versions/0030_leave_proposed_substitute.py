"""v1.9.21:假單加「老師自己找好的代課老師」。

學校開放後(預設關閉),老師登記請假時可以填自己找好的人選;只是建議,教學組指派後才算數。
- proposed_teacher_id:教師名單裡的人;不在名單的留空
- proposed_name:姓名(在名單的也存一份,教師被刪掉後仍看得到當時填誰)
- proposed_note:說明(例如聯絡方式、文件繳交情形、哪幾節由誰代)

Revision ID: 0030_leave_proposed_substitute
Revises: 0029_sort_order
"""

import sqlalchemy as sa

from alembic import op

revision = "0030_leave_proposed_substitute"
down_revision = "0029_sort_order"
branch_labels = None
depends_on = None

_FK = "fk_leave_requests_proposed_teacher"


def upgrade() -> None:
    op.add_column("leave_requests", sa.Column("proposed_teacher_id", sa.Integer(), nullable=True))
    op.add_column("leave_requests", sa.Column(
        "proposed_name", sa.String(64), nullable=False, server_default=""))
    op.add_column("leave_requests", sa.Column(
        "proposed_note", sa.String(200), nullable=False, server_default=""))
    op.create_foreign_key(
        _FK, "leave_requests", "teachers", ["proposed_teacher_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint(_FK, "leave_requests", type_="foreignkey")
    op.drop_column("leave_requests", "proposed_note")
    op.drop_column("leave_requests", "proposed_name")
    op.drop_column("leave_requests", "proposed_teacher_id")
