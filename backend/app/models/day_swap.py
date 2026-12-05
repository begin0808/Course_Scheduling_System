"""上課日對調 model(v1.7.10)。

組長:「學校課務有時候可能因為有活動,這禮拜三的課務和星期五的課務全天對調或是半天對調,
有辦法這樣調整嗎?」

一筆對調 = 兩個日期 × 範圍(整天/上午/下午)× 對象(全校,或指定班級)。
甲日改上乙日的課、乙日改上甲日的課;同一節次號對同一節次號(第五節上第五節的課)。
上午、下午以 12:00 為界(與巡堂表相同),各班依自己的節次表判斷。

只要一邊換的情況(例如週五的課移到週三上、週五放假),用對調再把週五設成停課即可,
不另外做一種設定。兩天都要是上課日(節次表有那個星期)。

判斷規則集中在 `app.services.day_swaps`。
"""

import enum
from datetime import date, datetime

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, String, Table, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.basedata import ClassUnit


class DayPart(enum.StrEnum):
    all_day = "all_day"
    morning = "morning"
    afternoon = "afternoon"


DAY_PART_CN = {
    DayPart.all_day.value: "整天",
    DayPart.morning.value: "上午",
    DayPart.afternoon.value: "下午",
}


day_swap_classes = Table(
    "day_swap_classes",
    Base.metadata,
    Column("day_swap_id", ForeignKey("day_swaps.id", ondelete="CASCADE"), primary_key=True),
    Column("class_unit_id", ForeignKey("class_units.id", ondelete="CASCADE"),
           primary_key=True, index=True),
)


class DaySwap(Base):
    __tablename__ = "day_swaps"

    id: Mapped[int] = mapped_column(primary_key=True)
    semester_id: Mapped[int] = mapped_column(
        ForeignKey("semesters.id", ondelete="CASCADE"), index=True
    )
    date_a: Mapped[date] = mapped_column(Date, index=True)
    date_b: Mapped[date] = mapped_column(Date, index=True)
    part: Mapped[str] = mapped_column(String(16), default=DayPart.all_day.value)
    whole_school: Mapped[bool] = mapped_column(Boolean, default=True)
    reason: Mapped[str] = mapped_column(String(64), default="")
    created_by_name: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    classes: Mapped[list[ClassUnit]] = relationship(
        secondary=day_swap_classes, lazy="selectin",
        order_by=[ClassUnit.grade, ClassUnit.name])

    def other(self, day: date) -> date | None:
        """day 是這筆對調的哪一天,就回另一天;都不是回 None。"""
        if day == self.date_a:
            return self.date_b
        if day == self.date_b:
            return self.date_a
        return None
