"""手機/平板巡堂 model(v1.9.22)。

組長回報:想讓主任拿著手機逐班點,存在系統裡供日後查閱,要紙本再列印。

- 學校開放才有這個功能(預設關閉,設定在 `services.settings`)。
- 一筆 = 一個人在某天某節巡了某一班(或社團這類大型跑班的某一組)。同一個人同一節再點
  同一班是修改原來那一筆;不同人各自一筆。
- 科目、老師、教室、備註(代課等)存**當時的文字**:課表重排、老師改名後,舊紀錄不變。
- 授課情形、學生學習可以複選,一行一項;選項由各校自訂,紀錄存的是文字不是代碼。
"""

from datetime import date as date_type
from datetime import datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class PatrolUser(Base):
    """教學組長指定的巡堂人員。組長、教務主任、管理員本來就能巡堂,不在這裡。"""

    __tablename__ = "patrol_users"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class PatrolRecord(Base):
    __tablename__ = "patrol_records"
    __table_args__ = (
        UniqueConstraint("semester_id", "date", "period_no", "target", "user_id",
                         name="uq_patrol_record"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    semester_id: Mapped[int] = mapped_column(ForeignKey("semesters.id", ondelete="CASCADE"))
    date: Mapped[date_type] = mapped_column(Date, index=True)
    period_no: Mapped[int] = mapped_column(Integer)
    period_name: Mapped[str] = mapped_column(String(32), default="")
    # 巡的對象:「c12」= 班級 12;「a34」= 大型跑班裡配課 34 那一組
    target: Mapped[str] = mapped_column(String(24))
    target_name: Mapped[str] = mapped_column(String(64), default="")
    subject: Mapped[str] = mapped_column(Text, default="")
    teacher: Mapped[str] = mapped_column(Text, default="")
    room: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")
    teaching: Mapped[str] = mapped_column(Text, default="")
    learning: Mapped[str] = mapped_column(Text, default="")
    remark: Mapped[str] = mapped_column(String(200), default="")
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    patroller_name: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
