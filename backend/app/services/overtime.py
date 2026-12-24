"""超鐘點明細與畢業試算(v1.7.7)。

各校認定「哪幾節算超鐘點」的方式不同(2026-12 組長問卷)。這裡先做最常見的一種:
**年級由高到低、同一班先標滿**——例如超 6 節,先標 901 的 4 節,再標 902;
沒有 902 的課才往 801 標。同一套規則也涵蓋「把超鐘點壓在畢業班」與
「畢業後用總節數減應授重算」兩種學校:超鐘點先落在畢業班,畢業後少掉的
節數正好是畢業班上被標成超鐘點的那幾節。

「年級由高到低」比的是**離畢業還有幾年**,不是年級數字:同一學期裡,
每個學制最高的年級就是畢業年級(國中 9、高中 3 或 12、國小 6),
完全中學的國三與高三都算最先標。

只依配課算,不看課表格子(重排、調課不會讓結果跑掉),也不算金額。
"""

import io
import re
from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.week_parity import weekly_load
from app.models.assignment import AssignmentTeacher, CourseAssignment
from app.models.basedata import ClassUnit
from app.models.semester import Semester
from app.services import assignments as assignment_service

TRACK_CN = {
    "elementary": "國小", "junior_high": "國中", "senior_high": "普通型高中",
    "comprehensive": "綜合型高中", "vocational": "技術型高中",
}
_TRACK_ORDER = list(TRACK_CN)


def grade_key(track: str, grade: int) -> str:
    return f"{track}-{grade}"


def grade_label(track: str, grade: int) -> str:
    return f"{TRACK_CN.get(track, track)} {grade} 年級"


def _natural(name: str) -> list:
    """班名自然排序:901 < 902 < 910;「1年7班」< 「1年12班」。"""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


@dataclass
class OvertimeItem:
    assignment_id: int
    class_label: str       # 班級(跑班群組寫群組名與成員班級)
    subject_name: str
    periods: float         # 這筆配課每週算給這位老師的節數(單雙週算一半)
    overtime_periods: float  # 其中標為超鐘點的節數
    graduating: bool       # 是否為這次試算畢業的班級


@dataclass
class TeacherOvertime:
    teacher_id: int
    name: str
    target: int
    assigned: float
    overtime: float
    after_graduation: float
    items: list[OvertimeItem] = field(default_factory=list)
    # 課表上指定的超鐘點節次(v1.9.7):已標幾節、標在哪(「週一第三節」)
    marked: float = 0.0
    marked_slots: list[str] = field(default_factory=list)

    @property
    def graduation_loss(self) -> float:
        return self.overtime - self.after_graduation


@dataclass
class GradeOption:
    key: str
    label: str
    graduating_default: bool


@dataclass
class OvertimeReport:
    tutoring: bool
    grades: list[GradeOption]
    graduating: list[str]
    teachers: list[TeacherOvertime]
    # v1.9.9:這個學期有沒有人在課表上標過超鐘點節次;沒有就不列「課表已標」等欄位
    marks_in_use: bool = False


@dataclass
class _Unit:
    label: str
    rank: int          # 離畢業還有幾年(0 = 畢業班);跑班取成員裡最小的
    sort_name: list
    member_keys: set[str]


def _units(db: Session, semester_id: int) -> tuple[dict[int, _Unit], list[GradeOption]]:
    classes = list(db.scalars(select(ClassUnit).where(ClassUnit.semester_id == semester_id)))
    top: dict[str, int] = {}
    for c in classes:
        top[c.track] = max(top.get(c.track, c.grade), c.grade)
    present = sorted(
        {(c.track, c.grade) for c in classes},
        key=lambda tg: (
            _TRACK_ORDER.index(tg[0]) if tg[0] in _TRACK_ORDER else 99, -tg[1],
        ),
    )
    grades = [
        GradeOption(grade_key(t, g), grade_label(t, g), graduating_default=(g == top[t]))
        for t, g in present
    ]

    units: dict[int, _Unit] = {}
    assignments = db.scalars(
        select(CourseAssignment).where(CourseAssignment.semester_id == semester_id)
    )
    for a in assignments:
        u = a.scheduling_unit
        if u.id in units:
            continue
        members = [m.class_unit for m in u.members]
        if not members:
            continue
        names = "、".join(c.name for c in sorted(members, key=lambda c: _natural(c.name)))
        label = names if len(members) == 1 else f"{u.name}({names})"
        units[u.id] = _Unit(
            label=label,
            rank=min(top[c.track] - c.grade for c in members),
            sort_name=min(_natural(c.name) for c in members),
            member_keys={grade_key(c.track, c.grade) for c in members},
        )
    return units, grades


def overtime_report(
    db: Session, semester_id: int, graduating: list[str] | None = None
) -> OvertimeReport:
    """每位超鐘點老師:哪幾節標為超鐘點,以及選定年級畢業後每週還剩幾節。

    graduating=None 表示用預設(每個學制最高的年級)。
    """
    semester = db.get(Semester, semester_id)
    units, grades = _units(db, semester_id)
    if graduating is None:
        graduating = [g.key for g in grades if g.graduating_default]
    grad_set = set(graduating)
    if semester is not None and semester.is_tutoring:
        return OvertimeReport(tutoring=True, grades=grades, graduating=graduating, teachers=[])

    rows = db.execute(
        select(
            AssignmentTeacher.teacher_id,
            CourseAssignment.id,
            CourseAssignment.scheduling_unit_id,
            CourseAssignment.periods_per_week,
            CourseAssignment.week_parity,
        )
        .join(CourseAssignment, AssignmentTeacher.course_assignment_id == CourseAssignment.id)
        .where(CourseAssignment.semester_id == semester_id)
    ).all()
    subject_of = {
        a.id: a.subject.name
        for a in db.scalars(
            select(CourseAssignment).where(CourseAssignment.semester_id == semester_id)
        )
    }
    by_teacher: dict[int, list[tuple[int, int, float]]] = {}
    for tid, aid, uid, per_week, parity in rows:
        by_teacher.setdefault(tid, []).append((aid, uid, weekly_load(per_week, parity)))

    from app.services import overtime_slots
    marks = {t.teacher_id: t for t in overtime_slots.summary(db, semester_id)}
    label = overtime_slots.slot_labeler(db, semester_id)

    teachers: list[TeacherOvertime] = []
    for load in assignment_service.teacher_loads(db, semester_id):
        # 沒填基本鐘點的老師談不上超鐘點(與配課頁的判斷一致)
        if load["delta"] <= 0 or load["base_periods"] <= 0:
            continue
        mine = [
            (aid, units[uid], periods)
            for aid, uid, periods in by_teacher.get(load["teacher_id"], [])
            if uid in units
        ]
        mine.sort(key=lambda x: (x[1].rank, x[1].sort_name, subject_of[x[0]], x[0]))
        remaining = float(load["delta"])
        items: list[OvertimeItem] = []
        lost = 0.0
        for aid, unit, periods in mine:
            if remaining <= 0:
                break
            take = min(remaining, periods)
            remaining -= take
            # 跑班群組要全部成員都畢業,這堂課才不用上
            grad = bool(unit.member_keys) and unit.member_keys <= grad_set
            if grad:
                lost += take
            items.append(OvertimeItem(
                assignment_id=aid, class_label=unit.label, subject_name=subject_of[aid],
                periods=periods, overtime_periods=take, graduating=grad,
            ))
        teachers.append(TeacherOvertime(
            teacher_id=load["teacher_id"], name=load["name"], target=load["target"],
            assigned=load["assigned"], overtime=load["delta"],
            after_graduation=load["delta"] - lost, items=items,
            marked=marks[load["teacher_id"]].marked if load["teacher_id"] in marks else 0.0,
            marked_slots=[label(s) for s in marks[load["teacher_id"]].slots]
            if load["teacher_id"] in marks else [],
        ))
    return OvertimeReport(
        tutoring=False, grades=grades, graduating=graduating, teachers=teachers,
        marks_in_use=overtime_slots.in_use(db, semester_id),
    )


def _n(x: float) -> float | int:
    return int(x) if float(x).is_integer() else x


def build_workbook(report: OvertimeReport) -> bytes:
    """兩張表:彙總(每位老師超幾節、畢業後剩幾節)+ 明細(標在哪一班哪一科幾節)。"""
    labels = {g.key: g.label for g in report.grades}
    grad_text = "、".join(labels.get(k, k) for k in report.graduating) or "(未選)"

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "彙總"
    # 課表上指定的節次(v1.9.7):學期裡有人標過才列,沒這個慣例的學校看不到這兩欄
    marks = report.marks_in_use
    ws_sum.append([
        "教師", "應授", "已配", "超鐘點", "畢業後超鐘點", "畢業後少幾節",
        *(["課表已標", "課表標在"] if marks else []),
    ])
    for t in report.teachers:
        ws_sum.append([
            t.name, t.target, _n(t.assigned), _n(t.overtime),
            _n(t.after_graduation), _n(t.graduation_loss),
            *([_n(t.marked), "、".join(t.marked_slots)] if marks else []),
        ])
    ws_sum.append([])
    ws_sum.append([f"畢業年級:{grad_text}"])
    ws_sum.append(["超鐘點標法:年級由高到低,同一班先標滿;單雙週的課每週算一半;不含金額"])
    if marks:
        ws_sum.append(["課表已標:在「課表查詢」的教師課表上指定的超鐘點節次(只算已發布課表上還有課的格子)"])

    ws_detail = wb.create_sheet("明細")
    ws_detail.append(["教師", "班級", "科目", "每週節數", "標為超鐘點", "畢業班"])
    for t in report.teachers:
        for i in t.items:
            ws_detail.append([
                t.name, i.class_label, i.subject_name, _n(i.periods),
                _n(i.overtime_periods), "是" if i.graduating else "",
            ])

    for ws in (ws_sum, ws_detail):
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 14

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
