"""v1.9.13:科目加「人資網對應」(匯出國教署人資網配課表用)。

subjects 加四個選填欄位(類別、領域、科目、子科目),既有資料一律空白,
空白時匯出會依科目名稱自動猜,不影響排課。

Revision ID: 0028_subject_hr_mapping
Revises: 0027_period_labels
"""

import sqlalchemy as sa

from alembic import op

revision = "0028_subject_hr_mapping"
down_revision = "0027_period_labels"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("hr_category", 32),
    ("hr_domain", 64),
    ("hr_subject", 64),
    ("hr_sub_subject", 64),
)


def upgrade() -> None:
    for name, length in _COLUMNS:
        op.add_column("subjects", sa.Column(name, sa.String(length), nullable=True))


def downgrade() -> None:
    for name, _length in reversed(_COLUMNS):
        op.drop_column("subjects", name)
