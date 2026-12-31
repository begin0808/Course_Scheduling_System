"""請假登記與受影響節次展開(M4-1,architecture.md §5.3)。

**把週循環格展開成日曆日期。** 課表說「王師週三第三節上 301 班國文」;
請假說「王師 11/12 上午請假」。這裡負責把兩者對起來:

1. 走訪請假期間的每一天;
2. 跳過該班節次表沒有的星期(週末,或六日制學校的週六以外);
3. 取出**已發布課表**中該教師當天的每一節課(連堂展開成每一節);
4. 半天假以牆鐘時間區間重疊判定,整天假則全部列入;
5. 寫成 `affected_period` 快照。

只看**已發布**課表:草稿隨時會變,拿草稿去找代課老師沒有意義。

請假的若是導師,另依「他帶的班 × 請假期間的上課日」展開代導(`homeroom_cover`,v1.4.0),
與課表無關——導師當天沒課,班上也要有人帶。
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.models.assignment import AssignmentTeacher, CourseAssignment
from app.models.basedata import ClassUnit, Room, Subject, Teacher
from app.models.leave import (
    LEAVE_TYPE_CN,
    AffectedPeriod,
    AffectedStatus,
    HomeroomCover,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
)
from app.models.notification import NotificationType
from app.models.period import Period, PeriodType
from app.models.semester import Semester
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus
from app.services import day_swaps, notifications
from app.services import period_tables as pt_service
from app.services import suspensions as suspension_service

MAX_LEAVE_DAYS = 180  # 產假上限約 8 週;180 天足夠,同時擋住手殘輸入的 2099 年


class LeaveError(Exception):
    """請假單本身不合法(呼叫端轉為 400)。"""


def school_dates(start: date, end: date) -> Iterator[date]:
    """請假期間的每一天(含頭尾)。是否為上課日由節次表決定,不在這裡判斷。"""
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def _leave_window(leave: LeaveRequest, day: date) -> tuple[time | None, time | None]:
    """該日的請假時間區間。回傳 (from, to),None 表示該端點沒有限制(整天)。

    只有第一天受 start_time 限制、最後一天受 end_time 限制;中間的日子一律整天。
    「11/12 13:00 ~ 11/14 12:00」= 12 日下午 + 13 日整天 + 14 日上午。
    """
    begin = leave.start_time if day == leave.start_date else None
    finish = leave.end_time if day == leave.end_date else None
    return begin, finish


def _overlaps(period: Period, window: tuple[time | None, time | None]) -> bool:
    """節次是否落在該日的請假區間內。"""
    begin, finish = window
    if begin is None and finish is None:
        return True  # 整天假
    if period.start_time is None or period.end_time is None:
        # 節次表沒填起訖時間就無法判定半天假。寧可多列一節讓組長刪掉,
        # 也不要漏掉一節沒人代課——漏掉的那節會直接變成沒有老師的教室。
        return True
    if finish is not None and period.start_time >= finish:
        return False
    if begin is not None and period.end_time <= begin:
        return False
    return True


def _published_timetable(db: Session, semester_id: int) -> Timetable | None:
    return db.scalar(
        select(Timetable).where(
            Timetable.semester_id == semester_id,
            Timetable.status == TimetableStatus.published.value,
        )
    )


def _teacher_entries(db: Session, timetable_id: int, teacher_id: int) -> list[ScheduleEntry]:
    return list(
        db.scalars(
            select(ScheduleEntry)
            .join(CourseAssignment, ScheduleEntry.course_assignment_id == CourseAssignment.id)
            .join(AssignmentTeacher, AssignmentTeacher.course_assignment_id == CourseAssignment.id)
            .where(
                ScheduleEntry.timetable_id == timetable_id,
                AssignmentTeacher.teacher_id == teacher_id,
            )
            .order_by(ScheduleEntry.weekday, ScheduleEntry.period_no)
        ).unique()
    )


class _Expander:
    """一次展開所需的節次表/班級/科目/場地查詢,全部先撈好再組裝。"""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._periods: dict[int, dict[tuple[int, int], Period]] = {}
        self._num_weekdays: dict[int, int] = {}

    def table_of(self, assignment: CourseAssignment) -> int | None:
        members = assignment.scheduling_unit.members
        if not members:
            return None
        table = pt_service.resolve_period_table(self.db, members[0].class_unit)
        return table.id if table else None

    def _load_table(self, table_id: int) -> dict[tuple[int, int], Period]:
        if table_id not in self._periods:
            rows = list(self.db.scalars(select(Period).where(Period.period_table_id == table_id)))
            self._periods[table_id] = {(p.weekday, p.period_no): p for p in rows}
            self._num_weekdays[table_id] = max((p.weekday for p in rows), default=0)
        return self._periods[table_id]

    def is_school_day(self, table_id: int, day: date) -> bool:
        """節次表沒有這個星期 = 不上課(週末;六日制學校則週六有課)。"""
        self._load_table(table_id)
        return day.isoweekday() <= self._num_weekdays[table_id]

    def period(self, table_id: int, weekday: int, period_no: int) -> Period | None:
        return self._load_table(table_id).get((weekday, period_no))

    def describe(self, a: CourseAssignment, entry: ScheduleEntry) -> tuple[str, str, str]:
        subject = self.db.get(Subject, a.subject_id)
        classes = "、".join(m.class_unit.name for m in a.scheduling_unit.members)
        room_id = entry.room_id if entry.room_id is not None else a.room_id
        room = self.db.get(Room, room_id) if room_id else None
        return (subject.name if subject else ""), classes, (room.name if room else "")


def expand(
    db: Session, leave: LeaveRequest, suspended: list["Skipped"] | None = None,
) -> list[AffectedPeriod]:
    """依已發布課表展開受影響節次。呼叫端負責 commit。

    課表尚未發布時回傳空清單——假單照樣成立,只是沒有課要處理。
    停課的節次不列入(v1.4.19:那節本來就不上課);給了 `suspended` 就把它們記在裡面。
    """
    timetable = _published_timetable(db, leave.semester_id)
    if timetable is None:
        return []

    entries = _teacher_entries(db, timetable.id, leave.teacher_id)
    if not entries:
        return []

    exp = _Expander(db)
    cal = suspension_service.Calendar(db, leave.semester_id, leave.start_date, leave.end_date)
    # 上課日對調(v1.7.10):週三改上週五的課,週三請假列的是週五的課。單雙週也在這裡判斷
    swaps = day_swaps.Calendar(db, leave.semester_id, leave.start_date, leave.end_date)
    out: list[AffectedPeriod] = []
    seen: set[tuple[date, int, str]] = set()

    for day in school_dates(leave.start_date, leave.end_date):
        window = _leave_window(leave, day)
        weekday = day.isoweekday()
        weekdays = swaps.weekdays(day)
        for entry in entries:
            if entry.weekday not in weekdays:
                continue
            a = entry.assignment
            table_id = exp.table_of(a)
            if table_id is None or not exp.is_school_day(table_id, day):
                continue

            subject_name, class_names, room_name = exp.describe(a, entry)
            # 連堂佔用連續數節,逐節展開:代課是逐節找人的
            for k in range(entry.span):
                if not swaps.runs(a, entry.weekday, day, entry.period_no + k):
                    continue  # 不是這一天的課:單雙週這一週沒上(v1.3.0)、對調到別天
                period = exp.period(table_id, weekday, entry.period_no + k)
                if period is None or period.type != PeriodType.regular.value:
                    continue
                if not _overlaps(period, window):
                    continue
                key = (day, period.period_no, class_names)
                if key in seen:
                    continue
                seen.add(key)
                off = cal.for_assignment(a, day, period.period_no)
                if off is not None:
                    if suspended is not None:
                        suspended.append(Skipped(day, period.name, suspension_service.label(off)))
                    continue
                out.append(AffectedPeriod(
                    leave_request_id=leave.id, semester_id=leave.semester_id,
                    date=day, weekday=weekday, period_no=period.period_no,
                    period_name=period.name, start_time=period.start_time,
                    end_time=period.end_time,
                    subject_name=subject_name, class_names=class_names, room_name=room_name,
                    schedule_entry_id=entry.id, course_assignment_id=a.id,
                    status=AffectedStatus.pending.value,
                ))

    out.sort(key=lambda p: (p.date, p.period_no))
    return out


# 班級沒有可用的節次表時,保守當作週一到週五上課
_DEFAULT_WEEKDAYS = 5


def expand_covers(db: Session, leave: LeaveRequest) -> list[HomeroomCover]:
    """請假教師若是導師,依他帶的班 × 請假期間的上課日展開代導。呼叫端負責 commit。

    以天為單位、與課表無關(課表沒發布也照樣展開)。上課日依該班節次表的一週天數判斷,
    和受影響節次相同;半天假記下該日的請假時段,統計時「半天」另外算。
    """
    classes = list(db.scalars(
        select(ClassUnit).where(
            ClassUnit.semester_id == leave.semester_id,
            ClassUnit.homeroom_teacher_id == leave.teacher_id,
        ).order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)
    ))
    if not classes:
        return []

    exp = _Expander(db)
    cal = suspension_service.Calendar(db, leave.semester_id, leave.start_date, leave.end_date)
    out: list[HomeroomCover] = []
    for klass in classes:
        table = pt_service.resolve_period_table(db, klass)
        for day in school_dates(leave.start_date, leave.end_date):
            if table is not None:
                if not exp.is_school_day(table.id, day):
                    continue
            elif day.isoweekday() > _DEFAULT_WEEKDAYS:
                continue
            if cal.all_day_for_class(klass.id, day) is not None:
                continue        # 這班整天停課,不必代導(v1.4.19)
            begin, finish = _leave_window(leave, day)
            out.append(HomeroomCover(
                leave_request_id=leave.id, semester_id=leave.semester_id,
                class_id=klass.id, class_name=klass.name, grade=klass.grade,
                date=day, weekday=day.isoweekday(), from_time=begin, to_time=finish,
                status=AffectedStatus.pending.value, no_cover=False,
            ))
    out.sort(key=lambda c: (c.date, c.class_name))
    return out


@dataclass(frozen=True, slots=True)
class Skipped:
    """登記請假時沒列入的一節:它已經在別張假單或調課裡(v1.4.16),或那一節停課(v1.4.19)。"""

    day: date
    period_name: str
    taken_by: str  # 那張的假別名稱,例如「調課(未請假)」;停課時是「停課(校慶補假)」


def cover_is_past(day: date) -> bool:
    """代導以天為單位:那一天過完了才算代過(當天仍可改派、銷假仍會取消)。"""
    return day < clock.school_today()


def validate(semester: Semester, start: date, end: date) -> None:
    if end < start:
        raise LeaveError("結束日期不可早於開始日期")
    if (end - start).days + 1 > MAX_LEAVE_DAYS:
        raise LeaveError(f"單張假單最長 {MAX_LEAVE_DAYS} 天")
    if semester.start_date is None or semester.end_date is None:
        raise LeaveError(
            "學期尚未設定起訖日期,無法登記請假;"
            "請到「學期與節次表」點該學期的「編輯學期」補上開學日與結業日"
        )
    if start < semester.start_date or end > semester.end_date:
        raise LeaveError(
            f"請假日期須落在學期範圍內({semester.start_date} ~ {semester.end_date})"
        )


def create(
    db: Session,
    semester: Semester,
    teacher: Teacher,
    *,
    leave_type: str,
    start_date: date,
    start_time: time | None,
    end_date: date,
    end_time: time | None,
    reason: str,
    created_by_user_id: int | None,
    created_by_name: str,
    notify_teacher: bool,
) -> tuple[LeaveRequest, list[Skipped]]:
    """登記請假並展開受影響節次。呼叫端負責 commit。

    已經在別張有效假單或「調課(未請假)」裡的節次不再列入,回傳在第二個值(v1.4.16,
    組長回報:導師先把當天的課調走,再請假讓系統排代導,那兩節又變成待處理,怎麼處理都不對)。
    同一節不能處理兩次——和「新增調課」的檢查同一條規則,只是反過來。
    """
    validate(semester, start_date, end_date)
    if start_date == end_date and start_time and end_time and end_time <= start_time:
        raise LeaveError("結束時間不可早於開始時間")

    leave = LeaveRequest(
        semester_id=semester.id, teacher_id=teacher.id, leave_type=leave_type,
        start_date=start_date, start_time=start_time,
        end_date=end_date, end_time=end_time,
        reason=reason, created_by_user_id=created_by_user_id, created_by_name=created_by_name,
    )
    db.add(leave)
    db.flush()

    taken = taken_slots(db, teacher.id, start_date, end_date)
    skipped: list[Skipped] = []
    for period in expand(db, leave, suspended=skipped):
        label = taken.get((period.date, period.period_no))
        if label:
            skipped.append(Skipped(period.date, period.period_name, label))
            continue
        db.add(period)
    for cover in expand_covers(db, leave):
        db.add(cover)
    db.flush()

    if notify_teacher:
        # 組長代登:當事人要知道有人替他請了假
        body = f"{range_text(leave)},共 {len(leave.affected_periods)} 節課受影響"
        if leave.homeroom_covers:
            body += f";導師班需代導 {len(leave.homeroom_covers)} 天次"
        notifications.notify(
            db, semester_id=semester.id, teacher_id=teacher.id,
            type=NotificationType.leave_registered,
            title=f"{created_by_name} 已為您登記{LEAVE_TYPE_CN[leave.leave_type]}",
            body=body,
        )
    return leave, skipped


def propose_substitute(
    db: Session, leave: LeaveRequest, *, teacher_id: int | None, name: str, note: str,
) -> None:
    """記下老師自己找好的代課老師(v1.9.21)。只記錄:不指派、不通知,教學組確認後才指派。"""
    if teacher_id is not None:
        if teacher_id == leave.teacher_id:
            raise LeaveError("代課老師不能是請假的老師自己")
        teacher = find_teacher(db, leave.semester_id, teacher_id)
        if teacher is None or not teacher.is_active:
            raise LeaveError("找不到這位代課老師,請重新選擇")
        name = teacher.name
    name = name.strip()
    if not name:
        raise LeaveError("請選擇代課老師,或填寫代課老師的姓名")
    leave.proposed_teacher_id = teacher_id
    leave.proposed_name = name
    leave.proposed_note = note.strip()
    db.flush()


def proposed_busy(db: Session, leave: LeaveRequest) -> list[AffectedPeriod]:
    """填的人選不能代的節次(自己有課、請假、已代別班、設定不可排);不在名單的人無從判斷。"""
    if leave.proposed_teacher_id is None:
        return []
    from app.services.availability import Availability

    av = Availability(db, leave.semester_id)
    return [
        p for p in sorted(leave.affected_periods, key=lambda p: (p.date, p.period_no))
        if av.conflict_for(
            leave.proposed_teacher_id, p.date, av.slot_of(p),
            time_rules=not clock.is_past_slot(p.date, p.end_time)) is not None
    ]


def day_periods(
    db: Session, semester: Semester, teacher_id: int, day: date
) -> list[AffectedPeriod]:
    """這位老師這一天的課(依已發布課表,含單雙週),給「新增調課(未請假)」勾選。

    借用請假的展開邏輯:假設他請了這一整天,會受影響的就是他這天的每一節。
    回傳的節次尚未加入資料庫。
    """
    probe = LeaveRequest(
        semester_id=semester.id, teacher_id=teacher_id, leave_type=LeaveType.swap_only.value,
        start_date=day, end_date=day,
    )
    return sorted(expand(db, probe), key=lambda p: p.period_no)


def taken_slots(
    db: Session, teacher_id: int, start: date, end: date
) -> dict[tuple[date, int], str]:
    """這段期間已經在有效假單(或調課)裡的節次 → 那張的假別名稱。同一節不能處理兩次。"""
    rows = db.execute(
        select(AffectedPeriod.date, AffectedPeriod.period_no, LeaveRequest.leave_type)
        .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
        .where(
            LeaveRequest.teacher_id == teacher_id,
            LeaveRequest.status == LeaveStatus.registered.value,
            AffectedPeriod.date >= start,
            AffectedPeriod.date <= end,
            AffectedPeriod.status != AffectedStatus.cancelled.value,
        )
    ).all()
    return {(d, no): LEAVE_TYPE_CN.get(lt, lt) for d, no, lt in rows}


def taken_periods(db: Session, teacher_id: int, day: date) -> dict[int, str]:
    """這一天已經在別張有效假單(或調課)裡的節次 → 那張的假別名稱。"""
    return {no: label for (_, no), label in taken_slots(db, teacher_id, day, day).items()}


def create_swap_request(
    db: Session,
    semester: Semester,
    teacher: Teacher,
    *,
    day: date,
    period_nos: list[int],
    reason: str,
    created_by_user_id: int | None,
    created_by_name: str,
) -> LeaveRequest:
    """新增調課(未請假,v1.4.5,組長回報):老師沒請假,只是要和別人調課。

    建一筆「調課(未請假)」紀錄,只展開選定的節次,之後沿用調課的流程(可對調節次、
    調課單、看板、通知)。不產生代導、不通知(調課成立時才通知雙方)。呼叫端負責 commit。

    已經上過的節次也可以選(v1.4.10,組長回報:事後補登,留紀錄查老師多常換課);
    之後選對調節次就是補登調課,不通知老師,見 `substitutions.assign`。
    """
    validate(semester, day, day)
    wanted = set(period_nos)
    if not wanted:
        raise LeaveError("請選擇要調課的節次")
    periods = [p for p in day_periods(db, semester, teacher.id, day) if p.period_no in wanted]
    missing = wanted - {p.period_no for p in periods}
    if missing:
        raise LeaveError(f"{teacher.name} {day} 沒有這幾節課,請重新選擇")
    taken = taken_periods(db, teacher.id, day)
    for p in periods:
        if p.period_no in taken:
            raise LeaveError(f"{p.period_name}已經在「{taken[p.period_no]}」裡,請到那一筆處理")

    leave = LeaveRequest(
        semester_id=semester.id, teacher_id=teacher.id, leave_type=LeaveType.swap_only.value,
        start_date=day, end_date=day, reason=reason,
        created_by_user_id=created_by_user_id, created_by_name=created_by_name,
    )
    db.add(leave)
    db.flush()
    for p in periods:
        p.leave_request_id = leave.id
        db.add(p)
    db.flush()
    return leave


def cancel(
    db: Session, leave: LeaveRequest, *, actor_name: str
) -> tuple[list[AffectedPeriod], list[HomeroomCover]]:
    """銷假:級聯取消所有受影響節次與代導,並通知已被指派的代課/代導教師。

    回傳「原本已指派、現在被取消」的節次與代導。已完成的不動——那堂課已經上過了、
    那天已經代導過了,事後銷假不能把歷史抹掉(鐘點與代導統計要照算)。
    """
    if leave.status == LeaveStatus.cancelled.value:
        raise LeaveError("此假單已銷假")

    leave.status = LeaveStatus.cancelled.value
    leave.cancelled_at = datetime.now().astimezone()

    revoked: list[AffectedPeriod] = []
    for period in leave.affected_periods:
        if period.status == AffectedStatus.completed.value:
            continue
        # 已上過的課不因銷假抹除——那堂課發生了,代課鐘點照算(architecture.md §5.3 已完成)
        if clock.is_past_slot(period.date, period.end_time):
            continue
        if period.status == AffectedStatus.resolved.value:
            revoked.append(period)
        period.status = AffectedStatus.cancelled.value

    # 一位代課老師可能被取消好幾節,合併成一封通知
    by_handler: dict[int, list[AffectedPeriod]] = {}
    for period in revoked:
        if period.handler_teacher_id:
            by_handler.setdefault(period.handler_teacher_id, []).append(period)

    swap_only = leave.leave_type == LeaveType.swap_only.value
    for handler_id, periods in by_handler.items():
        detail = "、".join(f"{p.date} {p.period_name}({p.class_names}{p.subject_name})"
                           for p in periods)
        notifications.notify(
            db, semester_id=leave.semester_id, teacher_id=handler_id,
            type=NotificationType.substitution_cancelled,
            title=(f"原訂調課已取消({leave.teacher.name} 取消調課)" if swap_only
                   else f"原訂代課已取消({leave.teacher.name} 銷假)"),
            body=f"以下 {len(periods)} 節課不需要您代課了:{detail}",
        )

    # 三角調課的丙(v1.4.20):不必來上乙那一節,自己那一節也照原課表
    for period in revoked:
        sub = period.substitution
        if sub is not None and sub.is_triangle and sub.tri_teacher_id is not None:
            notifications.notify(
                db, semester_id=leave.semester_id, teacher_id=sub.tri_teacher_id,
                type=NotificationType.substitution_cancelled,
                title=f"原訂三角調課已取消({leave.teacher.name} "
                      f"{'取消調課' if swap_only else '銷假'})",
                body=(f"您不必於 {sub.tri_date} {sub.tri_period_name} 上"
                      f"{sub.tri_class_names}的課,{sub.swap_date} {sub.swap_period_name}"
                      " 照原課表上課"),
            )

    # 代導:已經過完的日子保留(代過了,代導費照算),其餘取消並通知代導老師
    revoked_covers: list[HomeroomCover] = []
    covers_by_handler: dict[int, list[HomeroomCover]] = {}
    for cover in leave.homeroom_covers:
        if cover.status == AffectedStatus.cancelled.value or cover_is_past(cover.date):
            continue
        if cover.status == AffectedStatus.resolved.value and cover.handler_teacher_id:
            revoked_covers.append(cover)
            covers_by_handler.setdefault(cover.handler_teacher_id, []).append(cover)
        cover.status = AffectedStatus.cancelled.value

    for handler_id, covers in covers_by_handler.items():
        detail = "、".join(f"{c.date}({c.part_label}){c.class_name}" for c in covers)
        notifications.notify(
            db, semester_id=leave.semester_id, teacher_id=handler_id,
            type=NotificationType.substitution_cancelled,
            title=f"原訂代導已取消({leave.teacher.name} 銷假)",
            body=f"以下 {len(covers)} 天不需要您代導了:{detail}",
        )

    if swap_only:
        # 調課成立時當事人收過「回來補課」的通知;取消了要讓他知道不必補
        if revoked:
            notifications.notify(
                db, semester_id=leave.semester_id, teacher_id=leave.teacher_id,
                type=NotificationType.leave_cancelled,
                title=f"{actor_name} 已取消您的調課",
                body=f"{leave.start_date} 的調課已取消,照原課表上課,也不必補課",
            )
    else:
        notifications.notify(
            db, semester_id=leave.semester_id, teacher_id=leave.teacher_id,
            type=NotificationType.leave_cancelled,
            title=f"{actor_name} 已為您銷假" if actor_name != leave.teacher.name else "銷假完成",
            body=f"{range_text(leave)} 的{LEAVE_TYPE_CN[leave.leave_type]}已銷假",
        )
    db.flush()
    return revoked, revoked_covers


def range_text(leave: LeaveRequest) -> str:
    if leave.start_date == leave.end_date:
        if leave.is_half_day:
            begin = leave.start_time.strftime("%H:%M") if leave.start_time else "上課起"
            finish = leave.end_time.strftime("%H:%M") if leave.end_time else "放學"
            return f"{leave.start_date} {begin}~{finish}"
        return f"{leave.start_date} 整天"
    return f"{leave.start_date} ~ {leave.end_date}"


def find_teacher(db: Session, semester_id: int, teacher_id: int) -> Teacher | None:
    return db.scalar(
        select(Teacher).where(Teacher.id == teacher_id, Teacher.semester_id == semester_id)
    )


def effective_status(status: str, day: date, end_time: time | None) -> str:
    """顯示用的推導狀態:已指派且已上過的節次顯示為『已完成』(不落盤,見 core.clock)。"""
    if status == AffectedStatus.resolved.value and clock.is_past_slot(day, end_time):
        return AffectedStatus.completed.value
    return status


def cover_status(cover: HomeroomCover) -> str:
    """代導的顯示狀態:已安排且那天已過完 = 已完成。"""
    if cover.status == AffectedStatus.resolved.value and cover_is_past(cover.date):
        return AffectedStatus.completed.value
    return cover.status
