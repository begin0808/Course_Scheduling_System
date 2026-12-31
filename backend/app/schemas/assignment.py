"""配課(scheduling_unit / course_assignment)schema。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.basedata import RoomType
from app.schemas.basedata import SubjectBrief


# ── 排課單位(跑班群組)──────────────────
class ClassBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    grade: int


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    class_ids: list[int] = Field(min_length=2)  # 群組至少含 2 班


class AlternateIn(BaseModel):
    """單雙週組(v1.3.0):一個班;名稱可省略(預設「701 單雙週」)。"""

    class_id: int
    name: str | None = Field(default=None, max_length=64)


class SchedulingUnitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    semester_id: int
    unit_type: str
    name: str
    classes: list[ClassBrief] = []


class ClearRoomTypeIn(BaseModel):
    """批次清除場地類型(v1.9.20)。"""

    assignment_ids: list[int] = Field(min_length=1, max_length=5000)


class ClearRoomTypeOut(BaseModel):
    cleared: int


# ── 配課教師 / 連堂 ───────────────────
class AssignmentTeacherIn(BaseModel):
    teacher_id: int
    is_lead: bool = True


class AssignmentTeacherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    teacher_id: int
    is_lead: bool
    name: str


class BlockRuleIn(BaseModel):
    block_size: int = Field(ge=2, le=4)
    count_per_week: int = Field(ge=1)


class BlockRuleOut(BlockRuleIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


# ── 配課 ──────────────────────────────
class AssignmentIn(BaseModel):
    # 單班配課給 class_id;跑班群組配課給 scheduling_unit_id(擇一)
    class_id: int | None = None
    scheduling_unit_id: int | None = None
    subject_id: int
    periods_per_week: int = Field(ge=1, le=40)
    teachers: list[AssignmentTeacherIn] = Field(min_length=1)
    block_rules: list[BlockRuleIn] = []
    required_room_type: RoomType | None = None
    room_id: int | None = None
    lock_room: bool = False
    # 單雙週組的配課:odd = 只上單週、even = 只上雙週;其他配課留空(每週都上)
    week_parity: Literal["odd", "even"] | None = None

    @model_validator(mode="after")
    def _check(self) -> "AssignmentIn":
        if (self.class_id is None) == (self.scheduling_unit_id is None):
            raise ValueError("請擇一提供 class_id(單班)或 scheduling_unit_id(跑班群組)")
        # 連堂總節數不可超過每週節數
        block_total = sum(b.block_size * b.count_per_week for b in self.block_rules)
        if block_total > self.periods_per_week:
            raise ValueError("連堂總節數超過每週節數")
        # 教師至多一位主教
        if sum(1 for t in self.teachers if t.is_lead) > 1:
            raise ValueError("至多一位主教教師")
        # 教師不可重複
        ids = [t.teacher_id for t in self.teachers]
        if len(ids) != len(set(ids)):
            raise ValueError("教師清單重複")
        return self


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    semester_id: int
    scheduling_unit: SchedulingUnitOut
    subject: SubjectBrief
    periods_per_week: int
    required_room_type: str | None
    room_id: int | None
    lock_room: bool
    week_parity: str | None = None
    teachers: list[AssignmentTeacherOut] = []
    block_rules: list[BlockRuleOut] = []


# ── 鐘點/負載統計 ─────────────────────
class TeacherLoad(BaseModel):
    teacher_id: int
    name: str
    base_periods: int
    admin_reduction: int
    target: int          # 應授節數 = base_periods - admin_reduction(不小於 0)
    assigned: float      # 已配課節數(單雙週的課算一半,故可能是 .5)
    delta: float         # assigned - target(正=超鐘點,負=不足)
    max_overtime: int    # 超鐘點上限(節);0 = 學校未設限
    over_limit: bool     # delta 已超過上限
    tutoring: bool = False  # 寒暑假輔導學期:不比應授、不算超鐘點(v1.4.22)


class ClassLoad(BaseModel):
    class_id: int
    name: str
    grade: int
    assigned: int        # 該班每週配課總節數
    capacity: int        # 可排節次數(regular slots)
    over_capacity: bool  # assigned > capacity


# ── 超鐘點明細與畢業試算(v1.7.7)──────────
class OvertimeItemOut(BaseModel):
    assignment_id: int
    class_label: str
    subject_name: str
    periods: float           # 這筆配課每週節數(單雙週算一半)
    overtime_periods: float  # 其中標為超鐘點的節數
    graduating: bool         # 是否為試算畢業的班級


class TeacherOvertimeOut(BaseModel):
    teacher_id: int
    name: str
    target: int
    assigned: float
    overtime: float
    after_graduation: float  # 選定年級畢業後,每週還剩幾節超鐘點
    items: list[OvertimeItemOut]
    marked: float = 0        # 課表上指定的超鐘點節數(v1.9.7)
    marked_slots: list[str] = []  # 「週一第三節」…


class GradeOptionOut(BaseModel):
    key: str                 # 「學制-年級」,例如 junior_high-9
    label: str
    graduating_default: bool  # 該學制最高的年級


class OvertimeReportOut(BaseModel):
    tutoring: bool
    grades: list[GradeOptionOut]
    graduating: list[str]
    teachers: list[TeacherOvertimeOut]
    marks_in_use: bool = False  # v1.9.9:學期裡有人在課表上標過超鐘點節次
