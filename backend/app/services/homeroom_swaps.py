"""國小導師調整課表(v1.9.0):誰能換、哪幾格能換、互換與退回。

校長的建議:「程式先預排,導師可以更換自己的課(今天數學改國語、明天國語改數學,反正都是
他的課)」。所以導師只能把**自己班裡、只有自己上的兩節課**互換,不能排進空堂:
換完之後導師和班級在那兩個時段都還是有課,不會和其他老師、其他班撞課,也不會改變導師
每天的節數。剩下要檢查的是連堂、同班同科目每日上限、專科教室,沿用排課工作台的檢查。

誰是導師:這學期「學制為國小」的班級,班級設定裡的導師。教師資料、班級導師每學期各一份,
今年當導師、明年不當,組長照常改班級的導師欄位,權限就跟著變,不另設身分。
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import school_now
from app.models.assignment import CourseAssignment, SchedulingUnitMember, SchedulingUnitType
from app.models.audit import AuditLog
from app.models.basedata import ClassTrack, ClassUnit, Teacher
from app.models.homeroom_swap import HomeroomSwap, HomeroomWindow
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus
from app.models.user import User
from app.services import conflict_checker as cc
from app.services import period_tables as pt_service
from app.services.teachers import current_teacher

WEEKDAY_CN = "一二三四五六日"


class SwapError(Exception):
    """不能互換/退回;message 直接給畫面看。"""

    def __init__(self, message: str, conflicts: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.conflicts = conflicts or []


def aware(dt: datetime) -> datetime:
    """資料庫讀回來沒有時區的時間(SQLite)當成 UTC。"""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


# ── 開放期間 ─────────────────────────
def window_for(db: Session, semester_id: int) -> HomeroomWindow | None:
    return db.scalar(select(HomeroomWindow).where(HomeroomWindow.semester_id == semester_id))


def window_state(w: HomeroomWindow, now: datetime | None = None) -> str:
    """upcoming 還沒開始 / open 開放中 / closed 已截止 / published 那份草稿已經發布或封存。"""
    if w.timetable.status != TimetableStatus.draft.value:
        return "published"
    now = now or school_now()
    if now < aware(w.opens_at):
        return "upcoming"
    if now >= aware(w.closes_at):
        return "closed"
    return "open"


# ── 誰是國小導師 ─────────────────────
def homeroom_classes(db: Session, user: User, semester_id: int) -> list[ClassUnit]:
    """登入者這學期當導師的國小班(教師資料停用、沒有綁定帳號的都不算)。"""
    teacher = current_teacher(db, user, semester_id)
    if teacher is None or not teacher.is_active:
        return []
    return list(db.scalars(
        select(ClassUnit).where(
            ClassUnit.semester_id == semester_id,
            ClassUnit.homeroom_teacher_id == teacher.id,
            ClassUnit.track == ClassTrack.elementary.value,
        ).order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)))


# ── 哪幾格能換 ───────────────────────
def class_entries(db: Session, timetable_id: int, class_id: int) -> list[ScheduleEntry]:
    """這份課表裡有這一班的格位(含分組課、科任課,畫面要整張畫出來)。"""
    return list(db.scalars(
        select(ScheduleEntry)
        .join(CourseAssignment, ScheduleEntry.course_assignment_id == CourseAssignment.id)
        .join(SchedulingUnitMember,
              SchedulingUnitMember.scheduling_unit_id == CourseAssignment.scheduling_unit_id)
        .where(ScheduleEntry.timetable_id == timetable_id,
               SchedulingUnitMember.class_unit_id == class_id)
        .order_by(ScheduleEntry.weekday, ScheduleEntry.period_no, ScheduleEntry.id)))


def blocked_reason(e: ScheduleEntry, teacher: Teacher, class_id: int) -> str | None:
    """這一格導師不能動的原因;None = 可以換。"""
    a = e.assignment
    su = a.scheduling_unit
    if su.unit_type == SchedulingUnitType.group.value:
        return "分組課(跑班),要調整請找教學組長"
    if su.unit_type == SchedulingUnitType.alternate.value:
        return "單雙週的課,要調整請找教學組長"
    if [m.class_unit_id for m in su.members] != [class_id]:
        return "和別班一起上的課,要調整請找教學組長"
    ids = [at.teacher_id for at in a.teachers]
    if teacher.id not in ids:
        names = "、".join(at.teacher.name for at in a.teachers) or "其他"
        return f"{names}老師的課,不能調整"
    if len(ids) > 1:
        return "協同教學的課(會動到另一位老師),要調整請找教學組長"
    if e.locked:
        return "教學組長已鎖定這節課"
    return None


def slot_labels(db: Session, class_unit: ClassUnit) -> dict[tuple[int, int], str]:
    """(星期, 節次編號) → 「星期一第一節」(照這班的節次表)。"""
    table = pt_service.resolve_period_table(db, class_unit)
    if table is None:
        return {}
    return {(p.weekday, p.period_no): f"星期{WEEKDAY_CN[p.weekday - 1]}{p.name}"
            for p in table.periods}


def slot_text(labels: dict[tuple[int, int], str], weekday: int, period_no: int) -> str:
    return labels.get((weekday, period_no)) or f"星期{WEEKDAY_CN[weekday - 1]}第 {period_no} 節"


def _swap_problems(
    db: Session, tt: Timetable, a: ScheduleEntry, b: ScheduleEntry
) -> tuple[str | None, list[str]]:
    """(不能換的原因, 衝突清單);兩個都空 = 可以換。不看權限,只看這兩格本身。"""
    if a.id == b.id:
        return "請選另一節課", []
    if (a.weekday, a.period_no) == (b.weekday, b.period_no):
        return "這兩節在同一個時段", []
    if a.course_assignment_id == b.course_assignment_id or (
            a.assignment.subject_id == b.assignment.subject_id):
        return f"兩節都是{a.assignment.subject.name},換了也一樣", []
    if a.span != b.span:
        if 1 in (a.span, b.span):
            return "連堂不能和單節互換", []
        return "連堂只能和同樣節數的連堂互換", []
    conflicts = cc.check_placements(db, tt, [
        cc.Placement(a.assignment, b.weekday, b.period_no, a.span, a.room_id),
        cc.Placement(b.assignment, a.weekday, a.period_no, b.span, b.room_id),
    ], {a.id, b.id})
    if conflicts:
        return "換過去會違反排課規則", [c.message for c in conflicts]
    return None, []


@dataclass
class SwapOption:
    entry_id: int
    ok: bool
    reason: str | None = None
    conflicts: list[str] = field(default_factory=list)


def swap_options(
    db: Session, tt: Timetable, teacher: Teacher, class_id: int, entry_id: int
) -> list[SwapOption]:
    """選了一節之後,這班其他每一節能不能和它互換(不能的寫原因)。"""
    entries = class_entries(db, tt.id, class_id)
    a = next((e for e in entries if e.id == entry_id), None)
    if a is None:
        raise SwapError("找不到這節課")
    reason = blocked_reason(a, teacher, class_id)
    if reason:
        raise SwapError(reason)
    out: list[SwapOption] = []
    for b in entries:
        if b.id == a.id:
            continue
        r = blocked_reason(b, teacher, class_id)
        if r:
            out.append(SwapOption(b.id, False, r))
            continue
        r, conflicts = _swap_problems(db, tt, a, b)
        out.append(SwapOption(b.id, r is None, r, conflicts))
    return out


def _exchange(a: ScheduleEntry, b: ScheduleEntry) -> None:
    a.weekday, a.period_no, b.weekday, b.period_no = b.weekday, b.period_no, a.weekday, a.period_no


def swap(
    db: Session, tt: Timetable, teacher: Teacher, class_unit: ClassUnit, user: User,
    entry_a_id: int, entry_b_id: int,
) -> HomeroomSwap:
    """導師互換兩節課(呼叫端已確認開放中、是這班的導師)。不 commit。"""
    entries = {e.id: e for e in class_entries(db, tt.id, class_unit.id)}
    a, b = entries.get(entry_a_id), entries.get(entry_b_id)
    if a is None or b is None:
        raise SwapError("找不到這節課,請重新整理頁面")
    labels = slot_labels(db, class_unit)
    for e in (a, b):
        reason = blocked_reason(e, teacher, class_unit.id)
        if reason:
            raise SwapError(f"{slot_text(labels, e.weekday, e.period_no)}:{reason}")
    reason, conflicts = _swap_problems(db, tt, a, b)
    if reason:
        raise SwapError(reason, conflicts)
    log = HomeroomSwap(
        timetable_id=tt.id, class_unit_id=class_unit.id,
        teacher_name=teacher.name, username=user.username,
        entry_a_id=a.id, entry_b_id=b.id,
        a_weekday=a.weekday, a_period_no=a.period_no,
        b_weekday=b.weekday, b_period_no=b.period_no,
        a_label=slot_text(labels, a.weekday, a.period_no),
        b_label=slot_text(labels, b.weekday, b.period_no),
        a_subject=a.assignment.subject.name, b_subject=b.assignment.subject.name,
        span=a.span,
    )
    _exchange(a, b)
    db.add(log)
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="homeroom_swap",
        target_type="timetable", target_id=tt.id,
        detail=f"{class_unit.name} {describe(log)}"[:500],
    ))
    return log


def describe(s: HomeroomSwap) -> str:
    span = f"({s.span} 連堂)" if s.span > 1 else ""
    return f"{s.a_label}{s.a_subject} 和 {s.b_label}{s.b_subject} 互換{span}"


def revert(db: Session, s: HomeroomSwap, user: User) -> None:
    """組長退回一筆互換:兩格換回原位。不 commit。"""
    if s.reverted_at is not None:
        raise SwapError("這一筆已經退回過了")
    tt = db.get(Timetable, s.timetable_id)
    if tt is None or tt.status != TimetableStatus.draft.value:
        raise SwapError("這份課表已發布或封存,不能再改;要調整請用調課")
    a, b = db.get(ScheduleEntry, s.entry_a_id), db.get(ScheduleEntry, s.entry_b_id)
    moved = (
        a is None or b is None or a.timetable_id != tt.id or b.timetable_id != tt.id
        or (a.weekday, a.period_no) != (s.b_weekday, s.b_period_no)
        or (b.weekday, b.period_no) != (s.a_weekday, s.a_period_no)
    )
    if moved:
        raise SwapError(
            "這兩節後來又動過了(導師又換了一次,或在排課工作台改過),"
            "請先退回後面的異動,或到排課工作台手動調整")
    assert a is not None and b is not None
    if a.locked or b.locked:
        raise SwapError("這兩節有一節已鎖定,請先在排課工作台解鎖")
    conflicts = cc.check_placements(db, tt, [
        cc.Placement(a.assignment, b.weekday, b.period_no, a.span, a.room_id),
        cc.Placement(b.assignment, a.weekday, a.period_no, b.span, b.room_id),
    ], {a.id, b.id})
    if conflicts:
        raise SwapError("換回原位會違反排課規則", [c.message for c in conflicts])
    _exchange(a, b)
    s.reverted_at = school_now().astimezone(UTC)
    s.reverted_by_name = user.display_name or user.username
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="homeroom_swap_revert",
        target_type="timetable", target_id=tt.id, detail=describe(s)[:500],
    ))
    db.flush()
