"""課表上指定的超鐘點節次(v1.9.7)。

組長在已發布課表的教師課表上逐格標「超」,匯出教師課表時那幾格加註「(超)」。
只看**目前已發布的課表**:標記的時段這位老師還有課才算數(重新發布後課被搬走的標記
留著但不算、不印,畫面提醒重新標)。

節數的算法與配課頁一致:一格一節;單雙週的課一格算半節(單、雙週都在同一格就是一節)。
超鐘點節數照配課頁(配課總節數 − 應授,沒填基本鐘點、寒暑假輔導不算)。
已標的節數和超鐘點節數不一樣時只提醒、不擋——要標哪幾節由學校決定。

v1.9.8:組長可以把整個學期的標記鎖定(`OvertimeSlotLock`),鎖定後 `set_slots` 一律拒絕,
要改先解鎖;每位老師的最後修改時間與修改人從操作紀錄(action = overtime_slots)取。
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.week_parity import weekly_load
from app.models.audit import AuditLog
from app.models.basedata import Teacher
from app.models.overtime_slot import OvertimeSlot, OvertimeSlotLock
from app.models.period import PeriodTable
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus
from app.models.user import User
from app.services import assignments as assignment_service

Slot = tuple[int, int]  # (weekday, period_no)


class OvertimeSlotError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class TeacherSlots:
    teacher_id: int
    name: str
    overtime: float               # 依配課算的超鐘點節數(沒有超鐘點為 0)
    marked: float                 # 已標、而且那一格還有課的節數
    slots: list[Slot] = field(default_factory=list)   # 算數的標記
    stale: list[Slot] = field(default_factory=list)   # 那一格已經沒有這位老師的課


def published_timetable(db: Session, semester_id: int) -> Timetable | None:
    return db.scalar(
        select(Timetable).where(
            Timetable.semester_id == semester_id,
            Timetable.status == TimetableStatus.published.value,
        )
    )


def teacher_cells(db: Session, timetable_id: int) -> dict[int, dict[Slot, float]]:
    """每位老師在這份課表上有課的格子 → 那一格每週算幾節(單雙週一堂算半節)。

    連堂拆成每一節各一格。
    """
    out: dict[int, dict[Slot, float]] = {}
    for e in db.scalars(select(ScheduleEntry).where(ScheduleEntry.timetable_id == timetable_id)):
        a = e.assignment
        load = weekly_load(1, a.week_parity)
        for at in a.teachers:
            cells = out.setdefault(at.teacher_id, {})
            for k in range(e.span):
                key = (e.weekday, e.period_no + k)
                cells[key] = cells.get(key, 0.0) + load
    return out


def _overtime_by_teacher(db: Session, semester_id: int) -> dict[int, float]:
    out: dict[int, float] = {}
    for load in assignment_service.teacher_loads(db, semester_id):
        if load["tutoring"] or load["base_periods"] <= 0 or load["delta"] <= 0:
            continue
        out[load["teacher_id"]] = float(load["delta"])
    return out


def _stored(db: Session, semester_id: int) -> dict[int, list[Slot]]:
    out: dict[int, list[Slot]] = {}
    rows = db.scalars(
        select(OvertimeSlot).where(OvertimeSlot.semester_id == semester_id)
        .order_by(OvertimeSlot.weekday, OvertimeSlot.period_no)
    )
    for r in rows:
        out.setdefault(r.teacher_id, []).append((r.weekday, r.period_no))
    return out


def summary(db: Session, semester_id: int) -> list[TeacherSlots]:
    """有超鐘點、或已經標過的老師;依姓名排序。沒有已發布課表時,標記一律不算數。"""
    tt = published_timetable(db, semester_id)
    cells = teacher_cells(db, tt.id) if tt else {}
    overtime = _overtime_by_teacher(db, semester_id)
    stored = _stored(db, semester_id)
    ids = set(overtime) | set(stored)
    if not ids:
        return []
    names = {
        t.id: t.name
        for t in db.scalars(select(Teacher).where(Teacher.id.in_(ids)))
    }
    out: list[TeacherSlots] = []
    for tid in ids:
        mine = cells.get(tid, {})
        slots = [s for s in stored.get(tid, []) if s in mine]
        stale = [s for s in stored.get(tid, []) if s not in mine]
        out.append(TeacherSlots(
            teacher_id=tid, name=names.get(tid, ""), overtime=overtime.get(tid, 0.0),
            marked=sum(mine[s] for s in slots), slots=slots, stale=stale,
        ))
    out.sort(key=lambda t: (t.name, t.teacher_id))
    return out


def valid_slots(db: Session, semester_id: int) -> dict[int, set[Slot]]:
    """匯出用:每位老師算數的標記(目前已發布課表上那一格還有他的課)。"""
    return {t.teacher_id: set(t.slots) for t in summary(db, semester_id) if t.slots}


def in_use(db: Session, semester_id: int) -> bool:
    """這個學期有沒有在用「課表上指定超鐘點節次」(v1.9.9):標過任何一格,或已鎖定。

    沒在用的學校(沒有這個慣例)不顯示「還差幾節」與相關欄位,免得以為一定要標。
    """
    marked = db.scalar(
        select(OvertimeSlot.id).where(OvertimeSlot.semester_id == semester_id).limit(1))
    return marked is not None or get_lock(db, semester_id) is not None


def get_lock(db: Session, semester_id: int) -> OvertimeSlotLock | None:
    return db.scalar(select(OvertimeSlotLock).where(OvertimeSlotLock.semester_id == semester_id))


def lock_text(lock: OvertimeSlotLock) -> str:
    """「12/24 由王組長鎖定」。時間以學校時區(settings.tz)顯示;沒帶時區的視為 UTC。"""
    at = lock.locked_at
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    at = at.astimezone(ZoneInfo(settings.tz))
    who = f"由{lock.locked_by}" if lock.locked_by else ""
    return f"{at.month}/{at.day} {who}鎖定"


def set_lock(db: Session, semester_id: int, locked: bool, by_name: str) -> OvertimeSlotLock | None:
    """鎖定或解鎖。已經是那個狀態就不動(不重寫鎖定時間)。"""
    lock = get_lock(db, semester_id)
    if locked and lock is None:
        lock = OvertimeSlotLock(semester_id=semester_id, locked_by=by_name[:64])
        db.add(lock)
        db.flush()
        db.refresh(lock)
    elif not locked and lock is not None:
        db.delete(lock)
        db.flush()
        lock = None
    return lock


def last_changes(db: Session, teacher_ids: list[int]) -> dict[int, tuple[datetime, str]]:
    """每位老師標記的最後修改時間與修改人(姓名,帳號刪除後用當時的帳號)。"""
    if not teacher_ids:
        return {}
    rows = db.execute(
        select(AuditLog.target_id, AuditLog.created_at, AuditLog.username, User.display_name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .where(AuditLog.action == "overtime_slots", AuditLog.target_type == "teacher",
               AuditLog.target_id.in_(teacher_ids))
        .order_by(AuditLog.created_at, AuditLog.id)
    )
    out: dict[int, tuple[datetime, str]] = {}
    for tid, at, username, display in rows:
        if tid is not None:
            out[tid] = (at, display or username)  # 依時間排序,留下最後一筆
    return out


def set_slots(db: Session, semester_id: int, teacher_id: int, slots: list[Slot]) -> TeacherSlots:
    """整批取代這位老師的標記。每一格都要是他在已發布課表上有課的格子。"""
    teacher = db.get(Teacher, teacher_id)
    if teacher is None or teacher.semester_id != semester_id:
        raise OvertimeSlotError("找不到這位教師", 404)
    lock = get_lock(db, semester_id)
    if lock is not None:
        raise OvertimeSlotError(
            f"超鐘點節次已在 {lock_text(lock)},要修改請先解鎖", 409)
    tt = published_timetable(db, semester_id)
    if tt is None:
        raise OvertimeSlotError("這個學期還沒有發布課表,發布後才能標記超鐘點節次")
    mine = teacher_cells(db, tt.id).get(teacher_id, {})
    wanted = sorted(set(slots))
    if any(s not in mine for s in wanted):
        raise OvertimeSlotError(
            f"有些格子不是{teacher.name}老師的課(課表可能剛重新發布),請重新整理後再標記")
    db.execute(delete(OvertimeSlot).where(
        OvertimeSlot.semester_id == semester_id, OvertimeSlot.teacher_id == teacher_id))
    for wd, pno in wanted:
        db.add(OvertimeSlot(semester_id=semester_id, teacher_id=teacher_id,
                            weekday=wd, period_no=pno))
    db.flush()
    found = next((t for t in summary(db, semester_id) if t.teacher_id == teacher_id), None)
    return found or TeacherSlots(teacher_id=teacher_id, name=teacher.name, overtime=0.0, marked=0.0)


_DAYS = "一二三四五六日"


def slot_labeler(db: Session, semester_id: int):
    """(星期, 節次號) → 「週一第三節」。節次名稱取學期預設節次表(教師課表的格線)。"""
    tables = list(db.scalars(select(PeriodTable).where(PeriodTable.semester_id == semester_id)))
    default = next((t for t in tables if t.is_default), tables[0] if tables else None)
    names: dict[Slot, str] = {}
    for t in ([default] if default else []) + [t for t in tables if t is not default]:
        for p in t.periods:
            names.setdefault((p.weekday, p.period_no), p.name)

    def label(slot: Slot) -> str:
        wd, pno = slot
        day = _DAYS[wd - 1] if 1 <= wd <= 7 else str(wd)
        return f"週{day}{names.get(slot, f'第{pno}節')}"

    return label
