"""今日看板與調代課日誌 schema(M4-4)。"""

from datetime import date, time

from pydantic import BaseModel

from app.schemas.homeroom_cover import CoverLogOut

# 欄位名 date/start_time 會遮蔽同名型別,故以別名標註型別
_Date = date
_Time = time


class LogEntryOut(BaseModel):
    affected_period_id: int
    date: _Date
    weekday: int
    period_no: int
    period_name: str
    start_time: _Time | None = None
    end_time: _Time | None = None
    class_names: str
    subject_name: str
    room_name: str
    absent_teacher_id: int
    absent_teacher_name: str
    leave_type: str
    leave_type_label: str
    status: str
    status_label: str
    disposed: bool
    sub_type: str | None = None
    sub_type_label: str | None = None
    handler_teacher_id: int | None = None
    handler_name: str | None = None
    counts_toward_hours: bool | None = None
    swap_date: _Date | None = None
    swap_period_name: str = ""
    swap_class_names: str = ""
    swap_subject_name: str = ""
    note: str = ""
    row_kind: str = "leave"  # leave / swap_makeup(調課補課日被換來的那一節)
    # 三角調課(v1.4.20):請假那一列另記丙與乙原本那一節
    is_triangle: bool = False
    tri_teacher_name: str = ""
    tri_date: _Date | None = None
    tri_period_name: str = ""


class PatrolCellOut(BaseModel):
    subject: str
    teacher: str
    room: str
    note: str


class PatrolRowOut(BaseModel):
    ordinal: int
    name: str
    cells: list[PatrolCellOut]


class PatrolPageOut(BaseModel):
    date: _Date
    table_name: str
    first_ordinal: int
    last_ordinal: int
    classes: list[str]
    rows: list[PatrolRowOut]
    note: str = ""          # 上課日對調(v1.7.10):「上午對調:上 12/11(五) 的課」


class PatrolGroupItemOut(BaseModel):
    no: int
    subject: str
    teacher: str
    room: str
    note: str


class PatrolGroupListOut(BaseModel):
    date: _Date
    group_name: str
    period_name: str
    items: list[PatrolGroupItemOut]


class PatrolSheetsOut(BaseModel):
    """巡堂表列印資料:巡堂紀錄(班級為欄)+ 分組巡堂單(社團等大型跑班群組)。"""

    title: str
    legend: str
    pages: list[PatrolPageOut]
    group_lists: list[PatrolGroupListOut]


class TeacherWeekItemOut(BaseModel):
    text: str
    kind: str        # normal / off / pending / cover / swap
    note: str


class TeacherWeekColOut(BaseModel):
    id: int
    name: str
    role: str


class TeacherWeekRowOut(BaseModel):
    date: _Date
    ordinal: int
    period_name: str
    cells: list[list[TeacherWeekItemOut]]


class TeacherWeekOut(BaseModel):
    monday: _Date
    rows: list[TeacherWeekRowOut]


class TeacherWeekSheetsOut(BaseModel):
    """全校教師週總表:老師為欄、日期 × 節次為列,已套用調代課(v1.4.14)。"""

    title: str
    legend: str
    teachers: list[TeacherWeekColOut]
    weeks: list[TeacherWeekOut]


class DailyBoardOut(BaseModel):
    """今日看板:表頭(校名/日期/學期)供列印通知單直接使用。"""

    date: _Date
    weekday: int
    school_name: str
    semester_label: str
    entries: list[LogEntryOut] = []
    homeroom_covers: list[CoverLogOut] = []  # 當天的代導(v1.4.0)


class LiveCellOut(BaseModel):
    class_name: str
    subject: str
    teacher: str
    room: str
    note: str


class LiveSectionOut(BaseModel):
    table_name: str
    state: str
    message: str
    now_label: str
    period_name: str
    start: str
    end: str
    cells: list[LiveCellOut]


class LiveOverviewOut(BaseModel):
    """儀表板即時概況(v1.3.3):現在這一節(或下課時的下一節)各班實際的課。"""

    date: _Date
    weekday: int
    time: str
    message: str
    sections: list[LiveSectionOut]


class FreeTeacherOut(BaseModel):
    teacher_id: int
    name: str
    subjects: list[str]
    is_external: bool
    at_school: bool
    note: str


class BusyTeacherOut(BaseModel):
    teacher_id: int
    name: str
    reason: str


class FreePeriodOut(BaseModel):
    period_no: int
    name: str
    start: _Time | None
    end: _Time | None
    free: list[FreeTeacherOut]
    busy: list[BusyTeacherOut]


class FreeSectionOut(BaseModel):
    table_name: str
    periods: list[FreePeriodOut]


class FreeReportOut(BaseModel):
    """空堂查詢(v1.9.21):某一天每一節有空的老師,沒空的附原因。"""

    date: _Date
    message: str
    sections: list[FreeSectionOut]
