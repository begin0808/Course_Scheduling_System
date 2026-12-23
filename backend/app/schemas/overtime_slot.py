"""課表上指定的超鐘點節次(v1.9.7)。"""

from datetime import datetime

from pydantic import BaseModel, Field


class SlotIn(BaseModel):
    weekday: int = Field(ge=1, le=7)
    period_no: int = Field(ge=0, le=50)


class SlotOut(BaseModel):
    weekday: int
    period_no: int


class OvertimeSlotsIn(BaseModel):
    slots: list[SlotIn] = Field(default_factory=list, max_length=100)


class TeacherSlotsOut(BaseModel):
    teacher_id: int
    name: str
    # 教師角色看不到別人的超鐘點節數(只需要知道哪幾格標了「超」),這兩個欄位回 None
    overtime: float | None = None
    marked: float | None = None
    slots: list[SlotOut] = []
    stale: list[SlotOut] = []
    # v1.9.8:最後一次修改標記的時間與修改人(從沒標過為 None)
    updated_at: datetime | None = None
    updated_by: str | None = None


class OvertimeLockIn(BaseModel):
    locked: bool


class OvertimeLockOut(BaseModel):
    """v1.9.8:整個學期的超鐘點節次是否鎖定。"""

    locked: bool
    locked_at: datetime | None = None
    locked_by: str | None = None
