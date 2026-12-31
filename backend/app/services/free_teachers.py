"""空堂查詢(v1.9.21):某一天每一節有哪些老師有空。

代課推薦(`substitution_recommender`)已經會列出能代課的老師,但要先有假單。組長想在登記之前
先問「下週三第三節誰有空」(協調代課、找人監考),就沒有地方查。這裡選一個日期就列出來。

有沒有空一律問 `Availability.conflict_for`,和代課推薦同一套規則:扣掉有課、當天請假、
已被安排代課或調課、時段規則設定不可排的老師;停課空出來的老師算有空,寫明原因。
本模組只讀,不寫資料庫。
"""

from dataclasses import dataclass, field
from datetime import date, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.models.basedata import Teacher
from app.models.period import PeriodType
from app.models.semester import Semester
from app.services import suspensions as suspension_service
from app.services.availability import Availability, Interval, published_timetable
from app.services.patrol_sheets import classes_by_period_table


@dataclass(frozen=True, slots=True)
class FreeTeacher:
    teacher_id: int
    name: str
    subjects: tuple[str, ...]
    is_external: bool
    at_school: bool   # 當天有課,人本來就在學校
    note: str = ""    # 停課空出來的:「原本的課停課(…)」


@dataclass(frozen=True, slots=True)
class BusyTeacher:
    teacher_id: int
    name: str
    reason: str


@dataclass
class FreePeriod:
    period_no: int
    name: str
    start: time | None
    end: time | None
    free: list[FreeTeacher] = field(default_factory=list)
    busy: list[BusyTeacher] = field(default_factory=list)


@dataclass
class FreeSection:
    """一套節次表;全校只有一套時 table_name 為空。"""

    table_name: str
    periods: list[FreePeriod] = field(default_factory=list)


@dataclass
class FreeReport:
    date: date
    message: str = ""   # 查不出來的原因(沒有已發布課表、不在學期期間、這天沒有上課節次)
    sections: list[FreeSection] = field(default_factory=list)


def build(db: Session, semester: Semester, day: date) -> FreeReport:
    report = FreeReport(date=day)
    if (semester.start_date and day < semester.start_date) or (
            semester.end_date and day > semester.end_date):
        report.message = "這一天不在這個學期的起訖日期內"
        return report
    timetable = published_timetable(db, semester.id)
    if timetable is None:
        report.message = "這個學期還沒有發布課表,無法判斷老師哪幾節有空"
        return report

    av = Availability(db, semester.id, timetable)
    weekday = day.isoweekday()
    teachers = db.scalars(
        select(Teacher).where(Teacher.semester_id == semester.id, Teacher.is_active.is_(True))
        .order_by(Teacher.sort_order, Teacher.name)
    ).all()
    at_school = {t.id: av.teaches_on(t.id, weekday, day) for t in teachers}

    by_table = classes_by_period_table(db, semester.id)
    for table, _ in by_table.values():
        regular = sorted(
            (p for p in table.periods
             if p.weekday == weekday and p.type == PeriodType.regular.value),
            key=lambda p: p.period_no)
        if not regular:
            continue
        section = FreeSection(table_name=table.name if len(by_table) > 1 else "")
        for p in regular:
            slot = Interval(weekday, p.period_no, p.start_time, p.end_time)
            row = FreePeriod(p.period_no, p.name, p.start_time, p.end_time)
            # 已經過去的節次不看「不可排」,與代課推薦的補登同一口徑
            time_rules = not clock.is_past_slot(day, p.end_time)
            for t in teachers:
                conflict = av.conflict_for(t.id, day, slot, time_rules=time_rules)
                if conflict is not None:
                    row.busy.append(BusyTeacher(t.id, t.name, conflict.detail))
                    continue
                freed = av.freed_lesson(t.id, slot, day)
                row.free.append(FreeTeacher(
                    t.id, t.name, tuple(s.name for s in t.subjects), t.is_external,
                    at_school[t.id],
                    f"原本的課{suspension_service.label(freed[1])}" if freed else "",
                ))
            section.periods.append(row)
        report.sections.append(section)
    if not report.sections:
        report.message = "這一天沒有上課節次"
    return report
