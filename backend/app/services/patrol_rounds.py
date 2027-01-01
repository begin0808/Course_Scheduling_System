"""手機/平板巡堂(v1.9.22):一天每一節要巡哪些班、存下巡堂紀錄、查詢。

和巡堂表同一份資料(`patrol_sheets.Day`:已發布課表疊上當天的調代課),差別是一班一格、
可以填。一次給整天的節次:走廊的 Wi-Fi 常斷,換節次不必再連一次;列印「這一節」也用它。

社團這類 4 組以上的跑班,班級打散了,巡的是一組一組:那幾班改列成一組一格。
"""

from dataclasses import dataclass, field
from datetime import date as date_type
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.basedata import ClassUnit
from app.models.patrol import PatrolRecord, PatrolUser
from app.models.period import PeriodType
from app.models.semester import Semester
from app.models.user import Role, User
from app.services import live_overview, patrol_sheets
from app.services import settings as app_settings
from app.services.availability import published_timetable
from app.services.slip_layout import school_title

MAX_ROWS = 3000     # 一次查詢最多列出的筆數(整學期可能上萬筆)
REMARK_MAX = 200


class PatrolRoundError(Exception):
    """存不了這筆巡堂紀錄(呼叫端轉 400)。"""


@dataclass(frozen=True, slots=True)
class RoundCell:
    target: str         # 「c12」班級 / 「a34」大型跑班的一組
    name: str           # 班級名稱;跑班為群組名稱
    subject: str = ""
    teacher: str = ""
    room: str = ""
    note: str = ""
    is_group: bool = False


@dataclass
class RoundPeriod:
    period_no: int
    name: str
    start: str
    end: str
    cells: list[RoundCell] = field(default_factory=list)


@dataclass
class RoundSection:
    """一套節次表(全校只有一套時 table_name 為空)。"""

    table_name: str
    state: str = ""             # 同即時概況;不是今天時為空
    message: str = ""
    now_label: str = ""
    current: int | None = None  # 現在這一節(下課時為下一節)的 period_no
    periods: list[RoundPeriod] = field(default_factory=list)


@dataclass
class Round:
    date: date_type
    weekday: int
    time: str
    title: str
    legend: str
    teaching_options: list[str]
    learning_options: list[str]
    message: str = ""           # 沒有課可巡的原因
    note: str = ""              # 上課日對調的說明
    sections: list[RoundSection] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Access:
    enabled: bool       # 學校有沒有開放
    can_view_all: bool  # 組長、教務主任、管理員:看全部紀錄
    can_setup: bool     # 組長、管理員:開放、指定人員、改選項
    can_patrol: bool    # 現在能不能填


def access(db: Session, user: User) -> Access:
    roles = user.role_names
    can_setup = bool(roles & {Role.scheduler.value, Role.admin.value})
    can_view_all = can_setup or Role.director.value in roles
    enabled = app_settings.patrol_mobile_enabled(db)
    return Access(
        enabled=enabled, can_view_all=can_view_all, can_setup=can_setup,
        can_patrol=enabled and (can_view_all or db.get(PatrolUser, user.id) is not None),
    )


def _is_big_group(lessons: list) -> bool:
    return bool(lessons) and lessons[0].is_group and len(lessons) >= patrol_sheets.GROUP_LIST_MIN


def _class_cell(klass: ClassUnit, lessons: list) -> RoundCell:
    j = patrol_sheets.join
    return RoundCell(
        target=f"c{klass.id}", name=klass.name,
        subject=j([x.subject for x in lessons]), teacher=j([x.teacher for x in lessons]),
        room=j([x.room for x in lessons]), note=j([x.note for x in lessons], "、"),
    )


def _group_cell(lesson) -> RoundCell:
    return RoundCell(
        target=f"a{lesson.assignment_id}", name=lesson.unit_name, subject=lesson.subject,
        teacher=lesson.teacher, room=lesson.room, note=lesson.note, is_group=True)


def _out_of_semester(semester: Semester, on: date_type) -> bool:
    return bool((semester.start_date and on < semester.start_date)
                or (semester.end_date and on > semester.end_date))


def build(
    db: Session, semester: Semester, on: date_type, now: datetime, only: int | None = None,
) -> Round:
    """`on` 那一天每一節各班的課。`now` 為學校時區的現在,用來標出正在上的那一節。

    `only` = 只算這一個 period_no(存檔時用,不必算整天)。
    """
    teaching, learning = app_settings.patrol_options(db)
    result = Round(
        date=on, weekday=on.isoweekday(), time=now.strftime("%H:%M"),
        title=school_title(db, semester.id), legend=app_settings.patrol_legend(db),
        teaching_options=teaching, learning_options=learning,
    )
    if _out_of_semester(semester, on):
        result.message = "這一天不在這個學期的起訖日期內"
        return result
    timetable = published_timetable(db, semester.id)
    if timetable is None:
        result.message = "這個學期還沒有發布課表"
        return result
    day = patrol_sheets.Day(db, semester.id, timetable.id, on)
    if not day.entries:
        result.message = "這一天沒有課"
        return result
    if day.all_off:
        result.message = "這一天全校停課"
        return result

    result.note = day.swap_note()
    by_table = patrol_sheets.classes_by_period_table(db, semester.id)
    multi = len(by_table) > 1
    for table, members in by_table.values():
        periods = [p for p in table.periods if p.weekday == on.isoweekday()]
        section = RoundSection(table_name=table.name if multi else "")
        if on == now.date():
            live, current = live_overview.section_at(periods, now.time())
            section.state, section.message = live.state, live.message
            section.now_label = live.now_label
            section.current = current.period_no if current is not None else None
        for p in sorted(periods, key=lambda x: x.period_no):
            if p.type != PeriodType.regular.value or only not in (None, p.period_no):
                continue
            out = RoundPeriod(
                period_no=p.period_no, name=p.name,
                start=p.start_time.strftime("%H:%M") if p.start_time else "",
                end=p.end_time.strftime("%H:%M") if p.end_time else "")
            groups: dict[str, RoundCell] = {}
            for c in members:
                lessons = day.lessons(c.id, p.period_no)
                if _is_big_group(lessons):
                    for lesson in lessons:
                        cell = _group_cell(lesson)
                        groups.setdefault(cell.target, cell)
                else:
                    out.cells.append(_class_cell(c, lessons))
            out.cells.extend(groups.values())
            section.periods.append(out)
        result.sections.append(section)
    return result


def my_records(db: Session, semester_id: int, on: date_type, user: User) -> list[PatrolRecord]:
    return list(db.scalars(select(PatrolRecord).where(
        PatrolRecord.semester_id == semester_id, PatrolRecord.date == on,
        PatrolRecord.user_id == user.id)))


def _check_options(chosen: list[str], allowed: list[str], before: str) -> str:
    """只收目前的選項(修改舊紀錄時,原本選的也算);依選項順序存。"""
    known = list(dict.fromkeys([*allowed, *before.splitlines()]))
    if set(chosen) - set(known):
        raise PatrolRoundError("巡堂選項已經更新,請重新整理頁面再填")
    return "\n".join(x for x in known if x in chosen)


def save(
    db: Session, semester: Semester, user: User, *, on: date_type, now: datetime,
    period_no: int, target: str, teaching: list[str], learning: list[str], remark: str,
) -> PatrolRecord:
    """存一筆(呼叫端 commit)。同一個人同一節同一班再存 = 修改,當時的科目與老師不變。"""
    remark = remark.strip()
    if not (teaching or learning or remark):
        raise PatrolRoundError("請至少選一項,或填寫備註")
    if on > now.date():
        raise PatrolRoundError("還沒到這一天,不能先填巡堂紀錄")
    t_options, l_options = app_settings.patrol_options(db)

    def find() -> PatrolRecord | None:
        return db.scalar(select(PatrolRecord).where(
            PatrolRecord.semester_id == semester.id, PatrolRecord.date == on,
            PatrolRecord.period_no == period_no, PatrolRecord.target == target,
            PatrolRecord.user_id == user.id))

    def fill(row: PatrolRecord) -> None:
        row.teaching = _check_options(teaching, t_options, row.teaching or "")
        row.learning = _check_options(learning, l_options, row.learning or "")
        row.remark = remark

    record = find()
    if record is not None:
        fill(record)
        db.flush()
        return record

    found = next(
        ((p, c) for s in build(db, semester, on, now, only=period_no).sections for p in s.periods
         for c in p.cells if c.target == target and c.subject), None)
    if found is None:
        raise PatrolRoundError("這一節沒有課,或課表剛更新過;請重新整理頁面")
    period, cell = found
    record = PatrolRecord(
        semester_id=semester.id, date=on, period_no=period_no, period_name=period.name,
        target=target, target_name=cell.name, subject=cell.subject, teacher=cell.teacher,
        room=cell.room, note=cell.note, user_id=user.id,
        patroller_name=user.display_name or user.username,
    )
    fill(record)
    try:
        with db.begin_nested():
            db.add(record)
    except IntegrityError:
        # 連點兩下:前一個請求剛存好,改成修改那一筆
        existing = find()
        if existing is None:
            raise
        fill(existing)
        record = existing
    db.flush()
    return record


def query(
    db: Session, semester_id: int, *, date_from: date_type, date_to: date_type, keyword: str = "",
    user_id: int | None = None,
) -> tuple[list[PatrolRecord], bool]:
    """(紀錄, 是否超過上限沒列完)。依日期、節次、班級順序排;`user_id` = 只看這個人填的。"""
    stmt = select(PatrolRecord).where(
        PatrolRecord.semester_id == semester_id,
        PatrolRecord.date >= date_from, PatrolRecord.date <= date_to)
    if user_id is not None:
        stmt = stmt.where(PatrolRecord.user_id == user_id)
    for word in keyword.split():
        stmt = stmt.where(or_(*(
            col.icontains(word, autoescape=True) for col in (
                PatrolRecord.target_name, PatrolRecord.teacher, PatrolRecord.subject,
                PatrolRecord.patroller_name))))
    # 超過上限時留下最近的
    rows = list(db.scalars(stmt.order_by(
        PatrolRecord.date.desc(), PatrolRecord.period_no.desc(), PatrolRecord.id.desc(),
    ).limit(MAX_ROWS + 1)))
    more = len(rows) > MAX_ROWS
    order = {
        f"c{cid}": i for i, cid in enumerate(db.scalars(
            select(ClassUnit.id).where(ClassUnit.semester_id == semester_id)
            .order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)))
    }
    rows = rows[:MAX_ROWS]
    rows.sort(key=lambda r: (r.date, r.period_no, order.get(r.target, len(order)), r.target, r.id))
    return rows, more
