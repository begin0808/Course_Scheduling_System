"""停課空出來的老師(v1.7.9)。

組長:「如果有年級活動,遺留下來的課務,可以計算出來,排監考的時候或是需要督課的時候使用嗎?」
一筆停課(例如九年級第 5~7 節校外教學)讓哪些老師的哪幾節課不用上——每一節有誰空出來、
每位老師共幾節。依已發布的課表;單雙週的課只算有上的那一週;合班、跑班還有一班要上就不算。

只列出來,不自動指派:老師可能要隨隊(導師另外標出)、當天也可能請假(標出,不能用)。
"""

import io
from dataclasses import dataclass, field
from datetime import date, time, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.assignment import AssignmentTeacher, CourseAssignment, SchedulingUnit
from app.models.basedata import ClassUnit, Teacher
from app.models.suspension import ClassSuspension
from app.models.timetable import ScheduleEntry
from app.services import suspensions as suspension_service
from app.services.availability import Availability, published_timetable

WEEKDAY_CN = "一二三四五六日"


@dataclass(slots=True)
class FreedLesson:
    date: date
    period_name: str        # 依那一班自己的節次表(國中小兩部作息不同也對得上)
    start_time: time | None
    end_time: time | None
    teacher_id: int
    teacher_name: str
    class_names: str
    subject_name: str
    homeroom: bool          # 是停課班級的導師(可能要隨隊)
    on_leave: bool          # 當天這個時段請假,不能用


@dataclass(slots=True)
class FreedTeacher:
    teacher_id: int
    teacher_name: str
    periods: int            # 空出來幾節(不含請假的節次)
    homeroom: bool
    lessons: list[FreedLesson] = field(default_factory=list)


@dataclass(slots=True)
class FreedReport:
    published: bool         # 沒有已發布的課表就算不出來
    lessons: list[FreedLesson]
    teachers: list[FreedTeacher]


def _sort_time(x: FreedLesson) -> tuple:
    return (x.date, x.start_time or time.min, x.period_name, x.teacher_name)


def freed(db: Session, s: ClassSuspension) -> FreedReport:
    tt = published_timetable(db, s.semester_id)
    if tt is None:
        return FreedReport(published=False, lessons=[], teachers=[])
    cal = suspension_service.Calendar(db, s.semester_id, s.start_date, s.end_date, rows=[s])
    av = Availability(db, s.semester_id, tt)

    entries = list(db.scalars(
        select(ScheduleEntry).where(ScheduleEntry.timetable_id == tt.id)
        .options(
            selectinload(ScheduleEntry.assignment)
            .selectinload(CourseAssignment.scheduling_unit)
            .selectinload(SchedulingUnit.members),
        )
    ))
    teachers_of: dict[int, list[int]] = {}
    for aid, tid in db.execute(
        select(AssignmentTeacher.course_assignment_id, AssignmentTeacher.teacher_id)
        .join(CourseAssignment, CourseAssignment.id == AssignmentTeacher.course_assignment_id)
        .where(CourseAssignment.semester_id == s.semester_id)
    ):
        teachers_of.setdefault(aid, []).append(tid)
    names = {t.id: t.name for t in db.scalars(
        select(Teacher).where(Teacher.semester_id == s.semester_id))}
    classes = {c.id: c for c in db.scalars(
        select(ClassUnit).where(ClassUnit.semester_id == s.semester_id))}

    lessons: list[FreedLesson] = []
    seen: set[tuple[int, date, int, int]] = set()
    day = s.start_date
    while day <= s.end_date:
        for e in entries:
            if e.weekday not in av.swaps().weekdays(day):
                continue
            a = e.assignment
            members = [classes[m.class_unit_id] for m in a.scheduling_unit.members
                       if m.class_unit_id in classes]
            for k in range(e.span):
                pno = e.period_no + k
                if not av.entry_runs_on(e, day, pno) or cal.for_entry(e, day, pno) is None:
                    continue
                period = av.entry_period(e, pno, day)
                slot = av.entry_slot(e, pno, day)
                for tid in teachers_of.get(a.id, []):
                    key = (tid, day, pno, a.id)
                    if key in seen:
                        continue
                    seen.add(key)
                    lessons.append(FreedLesson(
                        date=day,
                        period_name=period.name if period else f"第 {pno} 節",
                        start_time=period.start_time if period else None,
                        end_time=period.end_time if period else None,
                        teacher_id=tid, teacher_name=names.get(tid, ""),
                        class_names="、".join(c.name for c in members),
                        subject_name=a.subject.name if a.subject else "",
                        homeroom=any(c.homeroom_teacher_id == tid for c in members),
                        on_leave=av.is_on_leave(tid, day, slot),
                    ))
        day += timedelta(days=1)

    lessons.sort(key=_sort_time)
    by_teacher: dict[int, FreedTeacher] = {}
    for x in lessons:
        t = by_teacher.setdefault(x.teacher_id, FreedTeacher(
            teacher_id=x.teacher_id, teacher_name=x.teacher_name, periods=0, homeroom=False))
        t.lessons.append(x)
        t.homeroom = t.homeroom or x.homeroom
        if not x.on_leave:
            t.periods += 1
    teachers = sorted(by_teacher.values(), key=lambda t: (-t.periods, t.teacher_name))
    return FreedReport(published=True, lessons=lessons, teachers=teachers)


def _when(x: FreedLesson) -> str:
    return f"{x.date.month}/{x.date.day}({WEEKDAY_CN[x.date.weekday()]})"


def _clock(x: FreedLesson) -> str:
    if x.start_time and x.end_time:
        return f"{x.start_time:%H:%M}~{x.end_time:%H:%M}"
    return ""


def note(x: FreedLesson) -> str:
    parts = []
    if x.homeroom:
        parts.append("導師")
    if x.on_leave:
        parts.append("當天請假")
    return "、".join(parts)


def build_workbook(report: FreedReport, title: str) -> bytes:
    """兩張表:依節次(排監考、督課用)+ 依老師(每人空出幾節)。"""
    wb = Workbook()
    ws_slot = wb.active
    ws_slot.title = "依節次"
    ws_slot.append(["日期", "節次", "時間", "老師", "原本的課", "備註"])
    for x in report.lessons:
        ws_slot.append([_when(x), x.period_name, _clock(x), x.teacher_name,
                        f"{x.class_names} {x.subject_name}".strip(), note(x)])

    ws_t = wb.create_sheet("依老師")
    ws_t.append(["老師", "空出節數", "明細", "備註"])
    for t in report.teachers:
        detail = "、".join(
            f"{_when(x)} {x.period_name} {x.class_names} {x.subject_name}"
            + ("(請假)" if x.on_leave else "")
            for x in t.lessons)
        ws_t.append([t.teacher_name, t.periods, detail, "導師" if t.homeroom else ""])

    for ws in (ws_slot, ws_t):
        ws.append([])
        ws.append([title])
        ws.append(["導師:停課班級的導師,可能要隨隊;當天請假的節次不算在空出節數裡"])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 14
    ws_slot.column_dimensions["E"].width = 22
    ws_t.column_dimensions["C"].width = 60

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
