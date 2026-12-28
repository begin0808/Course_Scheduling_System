"""v1.9.15:教師、科目、場地、班級加「排序」。

四張表各加 sort_order(小的在前)。既有資料依「自然順序」編號:班級先依年級,
再依班名——甲乙丙丁…、一二三…、1 2 3… 照常用的順序(先前照字碼排,
「甲、乙、丙」會變成「丙、乙、甲」);教師、科目、場地依名稱。各學期分開編。

natural_key 複製自 app.core.ordering:遷移要固定下來,之後程式改了也不影響這支。

Revision ID: 0029_sort_order
Revises: 0028_subject_hr_mapping
"""

import re

import sqlalchemy as sa

from alembic import op

revision = "0029_sort_order"
down_revision = "0028_subject_hr_mapping"
branch_labels = None
depends_on = None

_TABLES = ("subjects", "teachers", "rooms", "class_units")

_STEMS = "甲乙丙丁戊己庚辛壬癸"
_CN = {"〇": 0, "零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4,
       "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_TOKEN = re.compile(r"\d+|[〇零一二兩三四五六七八九十百]+|.", re.S)


def _cn_number(s: str) -> int:
    total, current = 0, 0
    for ch in s:
        if ch == "百":
            total += (current or 1) * 100
            current = 0
        elif ch == "十":
            total += (current or 1) * 10
            current = 0
        else:
            current = current * 10 + _CN[ch]
    return total + current


def _natural_key(name: str) -> tuple:
    out: list[tuple] = []
    for tok in _TOKEN.findall((name or "").strip()):
        if tok.isdigit():
            out.append((0, int(tok)))
        elif tok[0] in _CN or tok[0] in "十百":
            out.append((0, _cn_number(tok)))
        elif tok in _STEMS:
            out.append((1, _STEMS.index(tok)))
        else:
            out.append((2, tok))
    return tuple(out)


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table, sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"))

    # 用 SQLAlchemy 組查詢(不用字串拼 SQL):表名雖然是上面寫死的,這樣源碼檢測也不會誤判
    bind = op.get_bind()
    for table in _TABLES:
        cols = ["id", "semester_id", "name", "sort_order"]
        if table == "class_units":
            cols.append("grade")
        t = sa.table(table, *(sa.column(c) for c in cols))
        grade = t.c.grade if table == "class_units" else sa.literal(0)
        rows = bind.execute(
            sa.select(t.c.id, t.c.semester_id, grade.label("grade"), t.c.name)).all()
        by_semester: dict[int, list] = {}
        for r in rows:
            by_semester.setdefault(r.semester_id, []).append(r)
        stmt = (sa.update(t).where(t.c.id == sa.bindparam("row_id"))
                .values(sort_order=sa.bindparam("no")))
        for members in by_semester.values():
            members.sort(key=lambda r: (r.grade or 0, _natural_key(r.name), r.id))
            bind.execute(stmt, [{"no": no, "row_id": r.id}
                                for no, r in enumerate(members, start=1)])


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_column(table, "sort_order")
