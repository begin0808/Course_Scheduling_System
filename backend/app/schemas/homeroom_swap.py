"""國小導師調整課表(v1.9.0)的輸入/輸出。"""

from datetime import datetime

from pydantic import BaseModel

from app.schemas.semester import PeriodTableOut
from app.schemas.timetable import ScheduleEntryOut


class WindowIn(BaseModel):
    timetable_id: int
    # 前端送「2026-12-20T23:59」這種沒有時區的時間,一律當作學校時區
    opens_at: datetime
    closes_at: datetime


class WindowOut(BaseModel):
    timetable_id: int
    timetable_name: str
    opens_at: datetime
    closes_at: datetime
    # upcoming 還沒開始 / open 開放中 / closed 已截止 / published 草稿已發布或封存
    state: str
    updated_by_name: str = ""


class RosterRow(BaseModel):
    """國小班一班一列:導師是誰、能不能登入。"""

    class_id: int
    class_name: str
    grade: int
    teacher_id: int | None = None
    teacher_name: str | None = None
    # no_teacher 沒設導師 / teacher_inactive 教師資料不在職 / no_account 沒有帳號 /
    # disabled 帳號停用 / must_change 還沒改過初始密碼(登入後要先改) / ok 可以使用
    status: str
    username: str | None = None
    swap_count: int = 0  # 這份草稿裡,這班還沒退回的互換筆數


class HomeroomAdminOut(BaseModel):
    window: WindowOut | None = None
    roster: list[RosterRow] = []


class SwapOut(BaseModel):
    id: int
    class_id: int
    class_name: str
    teacher_name: str
    text: str
    a_weekday: int
    a_period_no: int
    b_weekday: int
    b_period_no: int
    a_subject: str
    b_subject: str
    span: int
    created_at: datetime
    reverted_at: datetime | None = None
    reverted_by_name: str | None = None


class RevertClassIn(BaseModel):
    class_id: int


class RevertResult(BaseModel):
    reverted: int


class MyClass(BaseModel):
    id: int
    name: str


class MyHomeroomOut(BaseModel):
    """導師登入後:我是哪幾班的國小導師、現在能不能調整。"""

    semester_id: int | None = None
    semester_name: str = ""
    classes: list[MyClass] = []
    window: WindowOut | None = None


class HomeroomEntryOut(ScheduleEntryOut):
    movable: bool = False
    blocked_reason: str | None = None


class MyClassTimetableOut(BaseModel):
    class_id: int
    class_name: str
    window: WindowOut
    period_table: PeriodTableOut
    entries: list[HomeroomEntryOut] = []
    swaps: list[SwapOut] = []


class SwapIn(BaseModel):
    entry_a_id: int
    entry_b_id: int


class SwapOptionOut(BaseModel):
    entry_id: int
    ok: bool
    reason: str | None = None
    conflicts: list[str] = []
