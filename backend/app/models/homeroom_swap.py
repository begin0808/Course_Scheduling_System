"""國小導師調整課表(v1.9.0)。

組長選一份草稿、設定開放期間(到幾點幾分截止),期間內國小班的導師可以在自己班裡,
把兩節「只有自己上」的課互換(今天的數學換明天的國語)。不能排進空堂,也不能動科任、
分組、鎖定的課;最後由組長確認、發布。

- HomeroomWindow:每學期至多一筆(換一份草稿就改這一筆);提早關閉 = 把截止時間改成現在。
- HomeroomSwap:導師每換一次留一筆,組長據此看異動、退回。格位編號不設外鍵:
  組長之後刪掉、重排那幾格,紀錄仍要留著(退回時再判斷還接不接得上)。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.timetable import Timetable


class HomeroomWindow(Base):
    __tablename__ = "homeroom_windows"
    __table_args__ = (UniqueConstraint("semester_id", name="uq_homeroom_windows_semester"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    semester_id: Mapped[int] = mapped_column(
        ForeignKey("semesters.id", ondelete="CASCADE"), index=True
    )
    timetable_id: Mapped[int] = mapped_column(
        ForeignKey("timetables.id", ondelete="CASCADE"), index=True
    )
    opens_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by_name: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    timetable: Mapped[Timetable] = relationship(lazy="selectin")


class HomeroomSwap(Base):
    __tablename__ = "homeroom_swaps"

    id: Mapped[int] = mapped_column(primary_key=True)
    timetable_id: Mapped[int] = mapped_column(
        ForeignKey("timetables.id", ondelete="CASCADE"), index=True
    )
    class_unit_id: Mapped[int] = mapped_column(
        ForeignKey("class_units.id", ondelete="CASCADE"), index=True
    )
    teacher_name: Mapped[str] = mapped_column(String(32))
    username: Mapped[str] = mapped_column(String(64))
    # 換之前:a 那一格在 (a_weekday, a_period_no),b 在 (b_weekday, b_period_no);換完兩格對調
    entry_a_id: Mapped[int] = mapped_column(Integer)
    entry_b_id: Mapped[int] = mapped_column(Integer)
    a_weekday: Mapped[int] = mapped_column(Integer)
    a_period_no: Mapped[int] = mapped_column(Integer)
    b_weekday: Mapped[int] = mapped_column(Integer)
    b_period_no: Mapped[int] = mapped_column(Integer)
    # 畫面上的節次名稱(「星期一第一節」;節次編號不一定等於第幾節,國小早自習也佔一個編號)
    a_label: Mapped[str] = mapped_column(String(32))
    b_label: Mapped[str] = mapped_column(String(32))
    a_subject: Mapped[str] = mapped_column(String(64))
    b_subject: Mapped[str] = mapped_column(String(64))
    span: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reverted_by_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
