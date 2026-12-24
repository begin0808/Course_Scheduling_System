"""課表(timetable / schedule_entry)與衝突檢查 schema。"""

from datetime import date as _WeekDate
from datetime import time

from pydantic import BaseModel, ConfigDict, Field


class TimetableCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class ScheduleEntryOut(BaseModel):
    id: int
    course_assignment_id: int
    weekday: int
    period_no: int
    span: int
    locked: bool
    subject: str
    teachers: list[str] = []
    classes: list[str] = []
    unit_type: str
    unit_name: str
    room: str | None = None
    # id 供前端三視角精確篩選(姓名/班名可能重複,不可當鍵)
    teacher_ids: list[int] = []
    class_ids: list[int] = []
    room_id: int | None = None
    # 單雙週(v1.3.0):None = 每週;odd / even = 只上單週 / 雙週
    week_parity: str | None = None


class TimetableBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    semester_id: int
    name: str
    status: str
    entry_count: int = 0
    locked_count: int = 0  # 其中鎖定的格數(v1.7.8:自動排課頁提醒沒鎖的課可能被移走)


class TimetableOut(BaseModel):
    id: int
    semester_id: int
    name: str
    status: str
    entries: list[ScheduleEntryOut] = []
    # 發布後回填:今日之後、依舊課表展開的受影響節次數(>0 提醒組長重新檢視調代課)
    stale_affected: int = 0
    # 發布後回填:今日之後的調課裡,補課那一節在新課表找不到同一堂課的筆數(v1.4.18)
    swap_unlinked: int = 0


class ConflictOut(BaseModel):
    code: str
    message: str


class CheckRequest(BaseModel):
    course_assignment_id: int
    weekday: int = Field(ge=1, le=7)
    period_no: int = Field(ge=1)
    span: int = Field(default=1, ge=1, le=8)
    ignore_entry_id: int | None = None  # 移動既有格位時,忽略自身
    room_id: int | None = None  # 本格位使用的場地(空=沿用配課場地)


class CheckResponse(BaseModel):
    ok: bool
    conflicts: list[ConflictOut] = []


class PlaceRequest(BaseModel):
    course_assignment_id: int
    weekday: int = Field(ge=1, le=7)
    period_no: int = Field(ge=1)
    span: int = Field(default=1, ge=1, le=8)
    room_id: int | None = None  # 本格位使用的場地(空=沿用配課場地)


class MoveRequest(BaseModel):
    weekday: int = Field(ge=1, le=7)
    period_no: int = Field(ge=1)


class LockEntriesRequest(BaseModel):
    """一次鎖定/解鎖多格(v1.7.8)。entry_ids 不給 = 整份草稿已排的課。"""

    locked: bool = True
    entry_ids: list[int] | None = None


# ── 版本管理與發布 ────────────────────
class TimetableRename(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class UnplacedItem(BaseModel):
    course_assignment_id: int
    subject: str
    classes: list[str] = []
    teachers: list[str] = []
    required: int
    placed: int
    remaining: int
    # 自動排課當時 solver 說的「為什麼排不下」(手動未排完則為空,M6-3)
    reason: str = ""


class CompletenessOut(BaseModel):
    required: int
    placed: int
    remaining: int
    complete: bool
    unplaced: list[UnplacedItem] = []


class CheckIssueOut(BaseModel):
    code: str     # H1..H10 / room_type
    label: str    # 「教師衝堂」等分組標題
    message: str


class TimetableCheckOut(BaseModel):
    """課表檢查:硬約束違規 + 完整性(未排完)。兩者都沒有才算 ok。"""

    ok: bool
    issues: list[CheckIssueOut] = []
    completeness: CompletenessOut


class UnavailableHitOut(BaseModel):
    timetable_id: int
    timetable_name: str
    timetable_status: str
    weekday: int
    period_no: int
    period_name: str
    subject: str
    classes: str
    text: str


# ── 全員唯讀課表查詢 ──────────────────
class PublicSemester(BaseModel):
    id: int
    label: str
    # v1.4.22:前端預設選「今天落在起訖日期內」的學期
    start_date: _WeekDate | None = None
    end_date: _WeekDate | None = None


class NamedBrief(BaseModel):
    id: int
    name: str


class PublicClass(BaseModel):
    id: int
    name: str
    grade: int
    period_table_id: int | None = None


class PublicPeriod(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    weekday: int
    period_no: int
    name: str
    start_time: time | None = None
    end_time: time | None = None
    type: str
    label: str = ""  # 不排課格子自己的名稱(v1.9.11)


class PublicPeriodTable(BaseModel):
    id: int
    name: str
    num_weekdays: int
    is_default: bool
    periods: list[PublicPeriod] = []


class PublishedTimetableOut(BaseModel):
    """已發布課表 + 查詢頁所需的全部選項,一次回傳(教師端只打這一支)。"""

    id: int
    semester_id: int
    semester_label: str
    name: str
    status: str
    entries: list[ScheduleEntryOut] = []
    classes: list[PublicClass] = []
    teachers: list[NamedBrief] = []
    rooms: list[NamedBrief] = []
    period_tables: list[PublicPeriodTable] = []


class WeekCellOut(BaseModel):
    """某一週實際課表的一格(v1.4.15)。kind:normal/off/pending/cover/swap。"""

    date: _WeekDate
    weekday: int
    ordinal: int
    period_no: int | None
    subject: str
    teacher: str
    room: str
    kind: str
    note: str


class WeekDayNoteOut(BaseModel):
    """某一天的說明(v1.7.10 上課日對調:「上午對調:上 12/11(五) 的課」)。"""

    date: _WeekDate
    text: str


class TimetableWeekOut(BaseModel):
    monday: _WeekDate
    dates: list[_WeekDate]
    cells: list[WeekCellOut]
    notes: list[WeekDayNoteOut] = []
