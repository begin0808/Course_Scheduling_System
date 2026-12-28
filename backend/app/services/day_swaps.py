"""上課日對調的判斷(v1.7.10)。資料表見 `app.models.day_swap`。

**某一天某一節,一個班上的是哪一天的課?** 對調範圍內的班,在對調的時段上另一天同一節次號的課;
其他照常。上午、下午以 12:00 為界,依各班自己的節次表那一天的節次判斷。

**一門課跟哪一天走?** 看它的每一個班:都換成同一天才跟著換。跑班、合班只有部分班級
在對調範圍內時不換(那幾班的老師就會同時要上兩堂,對調前的檢查會列出來)。

單雙週跟著原本那一天:週五的單週課換到週三上,看的是週五那一週是不是單週。

`Calendar.runs` 是「這門課的這一節,這一天有沒有上」的唯一判斷——請假展開、代課推薦、調課、
巡堂表、週課表、教師週總表、即時概況都問它。沒有任何對調時,和原本一樣只比星期與單雙週。

本模組只讀;寫入在 `app.api.day_swaps`。
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, time

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.week_parity import runs_in_week, week_parity
from app.models.assignment import AssignmentTeacher, CourseAssignment
from app.models.basedata import ClassUnit, Teacher, TeacherRuleType, TeacherTimeRule
from app.models.day_swap import DAY_PART_CN, DayPart, DaySwap
from app.models.leave import (
    LEAVE_TYPE_CN,
    AffectedPeriod,
    AffectedStatus,
    LeaveRequest,
    LeaveStatus,
)
from app.models.period import Period
from app.models.semester import Semester
from app.models.substitution import Substitution, SubstitutionType
from app.models.timetable import ScheduleEntry
from app.services import period_tables as pt_service
from app.services import suspensions as suspension_service
from app.services import swap_legs

_NOON = time(12, 0)
WEEKDAY_CN = "一二三四五六日"


def day_text(d: date) -> str:
    """「12/9(三)」。"""
    return f"{d.month}/{d.day}({WEEKDAY_CN[d.weekday()]})"


def part_text(s: DaySwap) -> str:
    return DAY_PART_CN.get(s.part, "整天")


def describe(s: DaySwap) -> str:
    """「12/9(三) 與 12/11(五) 整天對調」。"""
    return f"{day_text(s.date_a)} 與 {day_text(s.date_b)} {part_text(s)}對調"


def target_text(db: Session, s: DaySwap) -> str:
    """「全校」「七年級」「801、802」(與停課日同一套寫法)。"""
    all_classes = list(db.scalars(
        select(ClassUnit).where(ClassUnit.semester_id == s.semester_id)
        .order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)))
    return suspension_service.target_text(s, all_classes)


def label(s: DaySwap, day: date) -> str:
    """這一天的課表格子上寫的:「對調(上 12/11 週五的課)」。"""
    other = s.other(day)
    return f"對調(上 {day_text(other)} 的課)" if other else "對調"


def is_morning(p: Period | None) -> bool | None:
    """節次在上午嗎(開始時間早於 12:00;沒寫時間當上午);沒有這一節回 None。"""
    if p is None:
        return None
    return p.start_time is None or p.start_time < _NOON


class Calendar:
    """一段期間的對調設定;依班級、日期、節次查詢。只建構一次、重複查詢。"""

    def __init__(
        self, db: Session, semester_id: int, start: date, end: date,
        rows: list[DaySwap] | None = None,
    ) -> None:
        self.db = db
        self.rows = rows if rows is not None else list(db.scalars(
            select(DaySwap).where(
                DaySwap.semester_id == semester_id,
                or_(DaySwap.date_a.between(start, end), DaySwap.date_b.between(start, end)),
            ).order_by(DaySwap.id)
        ))
        semester = db.get(Semester, semester_id)
        self.semester_start = semester.start_date if semester else None
        self._class_ids = {s.id: {c.id for c in s.classes} for s in self.rows}
        self._by_day: dict[date, list[DaySwap]] = {}
        for s in self.rows:
            for d in (s.date_a, s.date_b):
                self._by_day.setdefault(d, []).append(s)
        self._table_of: dict[int, int | None] = {}
        self._periods: dict[int, dict[tuple[int, int], Period]] = {}

    def __bool__(self) -> bool:
        return bool(self.rows)

    def touches(self, day: date) -> bool:
        return day in self._by_day

    def on(self, day: date) -> list[DaySwap]:
        return self._by_day.get(day, [])

    def weekdays(self, day: date) -> set[int]:
        """這一天可能上到哪幾個星期的課(本來的星期,加上對調過來的)。"""
        out = {day.isoweekday()}
        for s in self.on(day):
            other = s.other(day)
            if other is not None:
                out.add(other.isoweekday())
        return out

    # ── 節次表 ──
    def table_of(self, class_id: int) -> int | None:
        if class_id not in self._table_of:
            klass = self.db.get(ClassUnit, class_id)
            table = pt_service.resolve_period_table(self.db, klass) if klass else None
            self._table_of[class_id] = table.id if table else None
        return self._table_of[class_id]

    def period(self, class_id: int, weekday: int, period_no: int) -> Period | None:
        table_id = self.table_of(class_id)
        if table_id is None:
            return None
        if table_id not in self._periods:
            rows = self.db.scalars(select(Period).where(Period.period_table_id == table_id))
            self._periods[table_id] = {(p.weekday, p.period_no): p for p in rows}
        return self._periods[table_id].get((weekday, period_no))

    # ── 判斷 ──
    def _covers(self, s: DaySwap, class_id: int, day: date, period_no: int) -> bool:
        if not (s.whole_school or class_id in self._class_ids[s.id]):
            return False
        if self.table_of(class_id) is None:
            return s.part == DayPart.all_day.value   # 沒有節次表:分不出上下午,只認整天
        morning = is_morning(self.period(class_id, day.isoweekday(), period_no))
        if morning is None:
            return False        # 這一天沒有這一節:另一天那一節的課沒地方上(檢查會列出)
        return s.part == DayPart.all_day.value or morning == (s.part == DayPart.morning.value)

    def class_source(self, class_id: int, day: date, period_no: int) -> date:
        """這一班 day 這一天第 period_no 節,上的是哪一天的課(沒對調就是 day 自己)。"""
        for s in self.on(day):
            if self._covers(s, class_id, day, period_no):
                return s.other(day) or day
        return day

    def source(self, class_ids: Iterable[int], day: date, period_no: int) -> date:
        """一門課(可能好幾班)跟哪一天走:每一班都換成同一天才換,不然照常。"""
        if day not in self._by_day:
            return day
        found = {self.class_source(c, day, period_no) for c in class_ids}
        return found.pop() if len(found) == 1 else day

    def assignment_source(self, a: CourseAssignment, day: date, period_no: int) -> date:
        if day not in self._by_day:
            return day
        return self.source([m.class_unit_id for m in a.scheduling_unit.members], day, period_no)

    def runs(self, a: CourseAssignment, weekday: int, day: date, period_no: int) -> bool:
        """週課表 weekday 第 period_no 節的這門課,day 這一天有沒有上(對調、單雙週都算進去)。"""
        src = self.assignment_source(a, day, period_no)
        if weekday != src.isoweekday():
            return False
        return runs_in_week(a.week_parity, week_parity(self.semester_start, src))

    def entry_runs(self, entry: ScheduleEntry, day: date, period_no: int | None = None) -> bool:
        """課表這一格(某一節;不給就是第一節)day 這一天有沒有上。"""
        no = entry.period_no if period_no is None else period_no
        return self.runs(entry.assignment, entry.weekday, day, no)

    def moved_in(self, entry: ScheduleEntry, day: date) -> DaySwap | None:
        """這一格是從別天對調過來的嗎?是就回那一筆(畫面標「對調」用)。"""
        if entry.weekday == day.isoweekday():
            return None
        return next((s for s in self.on(day)
                     if (o := s.other(day)) is not None and o.isoweekday() == entry.weekday),
                    None)


def calendar_for(db: Session, semester_id: int) -> Calendar:
    """整個學期的對調(代課推薦、調課這類要查很多天的地方用)。"""
    return Calendar(db, semester_id, date.min, date.max)


# ── 對調前的檢查 ─────────────────────────────────────────────

@dataclass(frozen=True, slots=True)
class Problem:
    """對調之後會出問題的一節:要組長另外安排。"""

    date: date
    period_no: int
    text: str


@dataclass(frozen=True, slots=True)
class _Occ:
    entry: ScheduleEntry
    period_no: int
    moved: bool
    start: time | None
    end: time | None


def _overlaps(x: _Occ, y: _Occ) -> bool:
    if x.start and x.end and y.start and y.end:
        return x.start < y.end and y.start < x.end
    return x.period_no == y.period_no


def _what(e: ScheduleEntry) -> str:
    a = e.assignment
    classes = "、".join(m.class_unit.name for m in a.scheduling_unit.members)
    return f"{classes} {a.subject.name if a.subject else ''}".strip()


def problems(db: Session, s: DaySwap, timetable_id: int | None) -> list[Problem]:
    """對調之後,那兩天哪些老師不能來、哪些課沒地方上。

    - 老師同一個時間要上兩堂(只有部分年級對調時常見:他在別的年級還有原本的課)。
    - 換過來的課落在老師設定的「不可排」時段(兼課老師那天不在學校)。
    - 跑班、合班只有部分班級對調,那一班同一節有兩堂課。
    - 另一天有這一節、這一天沒有(例如週三下午只有兩節),那一節的課沒地方上。
    """
    if timetable_id is None:
        return []
    cal = Calendar(db, s.semester_id, s.date_a, s.date_b, rows=[s])
    entries = list(db.scalars(
        select(ScheduleEntry).where(ScheduleEntry.timetable_id == timetable_id)))
    teachers_of: dict[int, list[int]] = {}
    for aid, tid in db.execute(
        select(AssignmentTeacher.course_assignment_id, AssignmentTeacher.teacher_id)
        .join(CourseAssignment, CourseAssignment.id == AssignmentTeacher.course_assignment_id)
        .where(CourseAssignment.semester_id == s.semester_id)
    ):
        teachers_of.setdefault(aid, []).append(tid)
    names = {t.id: t.name for t in db.scalars(
        select(Teacher).where(Teacher.semester_id == s.semester_id))}
    unavailable = {(t, wd, no) for t, wd, no in db.execute(
        select(TeacherTimeRule.teacher_id, TeacherTimeRule.weekday, TeacherTimeRule.period_no)
        .join(Teacher, Teacher.id == TeacherTimeRule.teacher_id)
        .where(Teacher.semester_id == s.semester_id,
               TeacherTimeRule.rule_type == TeacherRuleType.unavailable.value))}

    out: list[Problem] = []
    for day in sorted({s.date_a, s.date_b}):
        other = s.other(day)
        assert other is not None
        wd = day.isoweekday()
        occs: list[_Occ] = []
        for e in entries:
            members = [m.class_unit_id for m in e.assignment.scheduling_unit.members]
            for no in range(e.period_no, e.period_no + e.span):
                if cal.entry_runs(e, day, no):
                    p = cal.period(members[0], wd, no) if members else None
                    occs.append(_Occ(e, no, e.weekday != wd,
                                     p.start_time if p else None, p.end_time if p else None))
                elif (e.weekday == other.isoweekday()
                      and cal.assignment_source(e.assignment, other, no) == day
                      and runs_in_week(e.assignment.week_parity,
                                       week_parity(cal.semester_start, other))
                      and members
                      and (p := cal.period(members[0], wd, no)) is None):
                    out.append(Problem(day, no, (
                        f"{day_text(day)} 沒有第 {no} 節:{day_text(other)} 第 {no} 節的"
                        f" {_what(e)} 沒地方上")))

        by_teacher: dict[int, list[_Occ]] = {}
        for o in occs:
            for t in teachers_of.get(o.entry.course_assignment_id, []):
                by_teacher.setdefault(t, []).append(o)
        for t, mine in by_teacher.items():
            name = names.get(t, "")
            seen: set[tuple[int, int]] = set()
            for i, x in enumerate(mine):
                if x.moved and (t, wd, x.period_no) in unavailable:
                    out.append(Problem(day, x.period_no, (
                        f"{name}:{day_text(day)} 第 {x.period_no} 節要上 {_what(x.entry)}"
                        f"(換過來的課),但這個時段設定不可排")))
                for y in mine[i + 1:]:
                    if (x.entry.course_assignment_id == y.entry.course_assignment_id
                            or not (x.moved or y.moved) or not _overlaps(x, y)):
                        continue
                    key = (min(x.entry.id, y.entry.id), max(x.entry.id, y.entry.id))
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append(Problem(day, min(x.period_no, y.period_no), (
                        f"{name}:{day_text(day)} 第 {x.period_no} 節同時要上"
                        f" {_what(x.entry)} 和 {_what(y.entry)}")))

        # 同一班同一節:換過來的課和沒換的課撞在一起(跑班、合班只有部分班級對調)
        by_class: dict[tuple[int, int], list[_Occ]] = {}
        for o in occs:
            for m in o.entry.assignment.scheduling_unit.members:
                by_class.setdefault((m.class_unit_id, o.period_no), []).append(o)
        for (_cid, no), mine in sorted(by_class.items(), key=lambda x: x[0][1]):
            moved = [o for o in mine if o.moved]
            stayed = [o for o in mine if not o.moved]
            if moved and stayed:
                out.append(Problem(day, no, (
                    f"{day_text(day)} 第 {no} 節:{_what(stayed[0].entry)}(跑班或合班,"
                    f"有的班沒有一起對調)和換過來的 {_what(moved[0].entry)} 同一節")))

    uniq = list(dict.fromkeys(out))
    uniq.sort(key=lambda p: (p.date, p.period_no))
    return uniq


def _in_scope(s: DaySwap, class_ids: Iterable[int]) -> bool:
    if s.whole_school:
        return True
    chosen = {c.id for c in s.classes}
    return any(c in chosen for c in class_ids)


def conflicts(db: Session, s: DaySwap) -> list[str]:
    """那兩天已經登記的請假節次與調課:是照原本的課表列出的,對調後要重新處理。

    事後才設對調,之前安排的不自動改——可能已經通知了老師。列出來讓組長到
    「調代課處理」把那幾張假銷假後重新登記、調課撤回後重新安排。
    """
    days = (s.date_a, s.date_b)
    live = (
        LeaveRequest.status == LeaveStatus.registered.value,
        AffectedPeriod.status != AffectedStatus.cancelled.value,
        AffectedPeriod.semester_id == s.semester_id,
    )
    out: list[tuple[date, int, str]] = []
    for ap in db.scalars(
        select(AffectedPeriod)
        .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
        .where(AffectedPeriod.date.in_(days), *live)
        .order_by(AffectedPeriod.date, AffectedPeriod.period_no)
    ):
        a = db.get(CourseAssignment, ap.course_assignment_id) if ap.course_assignment_id else None
        if a is not None and not _in_scope(s, [m.class_unit_id for m in a.scheduling_unit.members]):
            continue
        who = ap.leave_request.teacher.name if ap.leave_request.teacher else ""
        out.append((ap.date, ap.period_no, (
            f"{day_text(ap.date)} {ap.period_name} {ap.class_names} {ap.subject_name}:"
            f"{who} {LEAVE_TYPE_CN.get(ap.leave_request.leave_type, '請假')}")))

    for sub in db.scalars(
        select(Substitution)
        .join(AffectedPeriod, Substitution.affected_period_id == AffectedPeriod.id)
        .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
        .where(Substitution.type == SubstitutionType.swap.value,
               or_(Substitution.swap_date.in_(days), Substitution.tri_date.in_(days)), *live)
    ):
        absent = db.get(AffectedPeriod, sub.affected_period_id)
        if absent is None:
            continue
        for leg in swap_legs.legs(absent, sub):
            entry = db.get(ScheduleEntry, leg.entry_id) if leg.entry_id else None
            if leg.absent_slot or entry is None or leg.date not in days:
                continue
            members = entry.assignment.scheduling_unit.members
            if not _in_scope(s, [m.class_unit_id for m in members]):
                continue
            out.append((leg.date, leg.period_no, (
                f"{day_text(leg.date)} {leg.period_name} {leg.class_names}:"
                f"{leg.teacher_name} 調課來上課")))
    out.sort(key=lambda x: (x[0], x[1]))
    return list(dict.fromkeys(text for _, _, text in out))
