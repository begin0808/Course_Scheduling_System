"""調代課處置與代課推薦 schema(M4-2)。"""

from datetime import date, time

from pydantic import BaseModel, Field

# 欄位名 date 會遮蔽同名型別,故以別名標註
_Date = date


class CandidateOut(BaseModel):
    teacher_id: int
    teacher_name: str
    same_subject: bool
    at_school_that_day: bool
    sub_periods_this_month: int
    reasons: list[str] = []


class BlockedTeacherOut(BaseModel):
    teacher_id: int
    teacher_name: str
    reason: str


class RecommendationOut(BaseModel):
    affected_period_id: int
    candidates: list[CandidateOut] = []
    # 這一節不能代課的老師與原因(v1.7.4:打名字找人時顯示,不能選)
    blocked: list[BlockedTeacherOut] = []
    no_candidate_hint: str = ""


class MergeOptionOut(BaseModel):
    teacher_id: int
    teacher_name: str
    class_names: str
    subject_name: str
    same_grade: bool
    same_subject: bool
    blocked_reason: str = ""  # 不能併過去的原因(v1.7.6);空 = 可以選


class MergeOptionsOut(BaseModel):
    """併班:這一節正在上自己班、可以把請假老師的班併過去的老師(v1.3.5)。"""

    options: list[MergeOptionOut] = []


class AssignRequest(BaseModel):
    """指派處置。type=substitute/swap/merge 需 handler_teacher_id;swap 另需 swap_*。"""

    type: str  # substitute / swap / merge / self_study / cancel
    handler_teacher_id: int | None = None
    counts_toward_hours: bool | None = None  # 空=依處置預設(代課計、其餘不計)
    funding_source: str = Field(default="", max_length=32)
    # 調課:乙的某節課(schedule_entry)與甲補課的日期
    swap_entry_id: int | None = None
    swap_date: date | None = None
    swap_period_no: int | None = None  # 連堂格位換其中哪一節;空 = 第一節
    # 三角調課(v1.4.20):丙來上乙的 tri 那一節;swap_* 改指丙那一節(甲回來上)
    tri_teacher_id: int | None = None
    tri_entry_id: int | None = None
    tri_date: date | None = None
    tri_period_no: int | None = None


class BatchAssignRequest(BaseModel):
    """整批指派代課:一張假單(或其中一天)還沒處理的節次,全部派給同一位老師。"""

    handler_teacher_id: int
    funding_source: str = Field(default="", max_length=32)
    counts_toward_hours: bool | None = None
    date: _Date | None = None  # 空 = 整張假單


class BillingUpdateIn(BaseModel):
    """修改代課的計費方式(v1.4.4):代課老師不變,只改「怎麼付錢」。已經過去的節次也可以改。"""

    funding_source: str = Field(min_length=1, max_length=32)
    counts_toward_hours: bool | None = None  # 空 = 不變


class BillingUpdateOut(BaseModel):
    updated: int  # 改了幾節代課


class BatchSkipOut(BaseModel):
    affected_period_id: int
    date: _Date
    period_name: str
    class_names: str
    subject_name: str
    reason: str


class BatchAssignOut(BaseModel):
    assigned: int
    skipped: list[BatchSkipOut] = []


class SubstitutionOut(BaseModel):
    id: int
    affected_period_id: int
    type: str
    type_label: str
    handler_teacher_id: int | None = None
    handler_name: str | None = None
    counts_toward_hours: bool
    funding_source: str
    swap_date: date | None = None
    swap_period_name: str = ""
    swap_class_names: str = ""
    swap_subject_name: str = ""
    tri_teacher_id: int | None = None
    tri_teacher_name: str = ""
    tri_date: date | None = None
    tri_period_name: str = ""
    tri_class_names: str = ""
    tri_subject_name: str = ""
    created_by_name: str


class SwapOptionOut(BaseModel):
    entry_id: int
    date: date
    weekday: int
    period_no: int
    period_name: str
    class_names: str
    subject_name: str
    same_class: bool
    in_block: bool = False
    blocked_reason: str = ""  # 只有 blocked 清單裡的才有:換不了的原因(v1.4.12)
    same_group: bool = False  # 同一批班級的跑班群組(v1.9.10)


class SwapPartnerOut(BaseModel):
    teacher_id: int
    teacher_name: str
    teaches_same_class: bool
    blocked_reason: str = ""
    options: list[SwapOptionOut] = []
    blocked: list[SwapOptionOut] = []  # 換不了的節次,各附原因(v1.4.12)


class SwapOptionsOut(BaseModel):
    """可對調節次:請假那週(或組長指定的那週)起數週內,乙能來、甲能補的每一個組合。

    換不了的節次另列在每位老師的 `blocked`,各附原因(已上過、不在學期內的不列)。
    """

    affected_period_id: int
    date_from: date
    date_to: date
    partners: list[SwapPartnerOut] = []
    affected_group: bool = False  # 請假那節是跑班群組的課(v1.9.10)



class TriangleLessonOut(BaseModel):
    entry_id: int
    date: date
    weekday: int
    period_no: int
    period_name: str
    class_names: str
    subject_name: str
    in_block: bool = False
    teacher_id: int
    teacher_name: str


class TriangleOptionOut(BaseModel):
    partner_id: int
    partner_name: str
    mid: TriangleLessonOut       # 乙原本的那一節,丙來上
    third_id: int
    third_name: str
    makeup: TriangleLessonOut    # 丙原本的那一節,甲回來上


class ClassTeacherOut(BaseModel):
    teacher_id: int
    teacher_name: str


class TeacherCheckOut(BaseModel):
    """指定老師(v1.4.21):能湊成幾組,其餘節次為什麼不行。"""

    teacher_id: int
    teacher_name: str
    found: int = 0
    note: str = ""
    as_partner: list[str] = []   # 當 ①:來上請假那一節
    as_third: list[str] = []     # 當 ②:來上別人讓出的一節,請假老師回來上他的課


class TriangleOptionsOut(BaseModel):
    """三角調課(v1.4.20):可行的三人組合。`unavailable` 非空 = 這一節不能三角調課。"""

    affected_period_id: int
    date_from: date
    date_to: date
    unavailable: str = ""
    total: int = 0
    options: list[TriangleOptionOut] = []
    teachers: list[ClassTeacherOut] = []
    check: TeacherCheckOut | None = None


class SlipRowOut(BaseModel):
    ordinal: int
    start_time: time | None = None
    end_time: time | None = None
    afternoon_starts: bool = False


class SlipCellOut(BaseModel):
    date: _Date
    weekday: int
    ordinal: int
    subject_name: str
    actor: str  # 第三行:調課單寫上課老師;代課單寫「班級[代]」或「老師[代]」
    code: str
    time_note: str = ""  # 跨節次表的格子:實際上課時間(與格線那一列不同時才有)


class SlipWeekOut(BaseModel):
    monday: _Date
    days: list[_Date] = []
    cells: list[SlipCellOut] = []


class SlipOut(BaseModel):
    kind: str  # teacher / class
    teacher_name: str = ""
    class_names: str
    date_from: _Date
    date_to: _Date
    absent_teacher_name: str = ""  # 代課單:請假教師
    leave_type_name: str = ""      # 代課單:假別
    funding_label: str = ""        # 代課單:計費方式
    rows: list[SlipRowOut] = []
    weeks: list[SlipWeekOut] = []


class SlipsOut(BaseModel):
    """通知單:先每位教師一張,再每個班一張。"""

    title: str
    kind: str = "swap"  # swap / substitute:決定紙本抬頭
    slips: list[SlipOut] = []
