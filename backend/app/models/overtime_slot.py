"""課表上指定的超鐘點節次(v1.9.7)。

有些學校的慣例:課表排定後,由超鐘點的老師自己指定週課表的哪幾節(星期幾第幾節)
是固定的超鐘點,課表上標「(超)」,核銷時照這幾節對。v1.7.7 的超鐘點明細只依配課
標「哪個班的課」,看不出是哪一節,所以另外讓組長在課表上逐格標記。

一列 = 一位老師的一個格子(星期、節次號)。**跟著學期與老師存,不跟著課表的格子**:
學期中重新發布課表時,老師同一個時段還有課,標記就自動留著;那個時段已經沒有他的課,
標記仍保留但不算數、不印出(畫面提醒組長重新標)。只負責「標在哪幾節」,不算錢、
不扣請假——各校核銷算法不同,系統不代為判斷。

服務在 `app.services.overtime_slots`。
"""

from sqlalchemy import ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class OvertimeSlot(Base):
    __tablename__ = "overtime_slots"
    __table_args__ = (
        UniqueConstraint(
            "semester_id", "teacher_id", "weekday", "period_no",
            name="uq_overtime_slots_teacher_slot",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    semester_id: Mapped[int] = mapped_column(
        ForeignKey("semesters.id", ondelete="CASCADE"), index=True
    )
    teacher_id: Mapped[int] = mapped_column(
        ForeignKey("teachers.id", ondelete="CASCADE"), index=True
    )
    weekday: Mapped[int] = mapped_column(Integer)
    period_no: Mapped[int] = mapped_column(Integer)
