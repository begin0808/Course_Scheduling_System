"""課表上指定的超鐘點節次(v1.9.7)。

學校慣例:課表排定後,由超鐘點的老師指定週課表哪幾節是固定超鐘點,課表標「(超)」。
組長(教學組長)在「課表查詢」的教師課表上逐格標記;教務主任可以看節數,不能改;
所有人看教師課表時都看得到「超」。

v1.9.8:組長可以鎖定整個學期的標記,鎖定後不能改(要改先解鎖),鎖定、解鎖寫操作紀錄。
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_active_user, require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.overtime_slot import OvertimeSlotLock
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.overtime_slot import (
    OvertimeLockIn,
    OvertimeLockOut,
    OvertimeSlotsIn,
    SlotOut,
    TeacherSlotsOut,
)
from app.services import overtime_slots as svc

router = APIRouter(tags=["overtime-slots"])

editor = require_roles(Role.scheduler)
_COUNT_ROLES = {Role.admin.value, Role.scheduler.value, Role.director.value}
_DAYS = "一二三四五六日"


def _out(
    t: svc.TeacherSlots, with_counts: bool,
    changed: dict[int, tuple[datetime, str]] | None = None,
) -> TeacherSlotsOut:
    at, by = (changed or {}).get(t.teacher_id, (None, None))
    return TeacherSlotsOut(
        updated_at=at, updated_by=by,
        teacher_id=t.teacher_id, name=t.name,
        overtime=t.overtime if with_counts else None,
        marked=t.marked if with_counts else None,
        slots=[SlotOut(weekday=w, period_no=p) for w, p in t.slots],
        stale=[SlotOut(weekday=w, period_no=p) for w, p in t.stale],
    )


def _require_semester(db: Session, semester_id: int) -> None:
    if db.get(Semester, semester_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")


@router.get("/overtime-slots", response_model=list[TeacherSlotsOut])
def list_overtime_slots(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    """有超鐘點或已標記的老師:標在哪幾格、已標幾節、超鐘點幾節。"""
    _require_semester(db, semester_id)
    with_counts = bool(_COUNT_ROLES & user.role_names)
    rows = svc.summary(db, semester_id)
    changed = svc.last_changes(db, [t.teacher_id for t in rows])
    return [_out(t, with_counts, changed) for t in rows]


def _lock_out(lock: OvertimeSlotLock | None) -> OvertimeLockOut:
    if lock is None:
        return OvertimeLockOut(locked=False)
    return OvertimeLockOut(locked=True, locked_at=lock.locked_at, locked_by=lock.locked_by)


# 放在 /overtime-slots/{teacher_id} 之前,免得 "lock" 被當成 teacher_id
@router.get("/overtime-slots/lock", response_model=OvertimeLockOut)
def get_overtime_lock(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_active_user),
):
    """這個學期的超鐘點節次是否已鎖定、誰在什麼時候鎖的。"""
    _require_semester(db, semester_id)
    return _lock_out(svc.get_lock(db, semester_id))


@router.put("/overtime-slots/lock", response_model=OvertimeLockOut)
def put_overtime_lock(
    body: OvertimeLockIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """鎖定或解鎖整個學期的超鐘點節次(組長、管理員)。"""
    _require_semester(db, semester_id)
    before = svc.get_lock(db, semester_id) is not None
    lock = svc.set_lock(db, semester_id, body.locked, user.display_name or user.username)
    if before != body.locked:
        db.add(AuditLog(
            user_id=user.id, username=user.username,
            action="lock_overtime_slots" if body.locked else "unlock_overtime_slots",
            target_type="semester", target_id=semester_id,
            detail="鎖定超鐘點節次" if body.locked else "解鎖超鐘點節次",
        ))
    db.commit()
    return _lock_out(lock)


@router.put("/overtime-slots/{teacher_id}", response_model=TeacherSlotsOut)
def put_overtime_slots(
    teacher_id: int,
    body: OvertimeSlotsIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """整批取代這位老師標記的超鐘點節次(送空清單 = 全部取消)。"""
    _require_semester(db, semester_id)
    try:
        t = svc.set_slots(db, semester_id, teacher_id,
                          [(s.weekday, s.period_no) for s in body.slots])
    except svc.OvertimeSlotError as e:
        raise HTTPException(e.status_code, e.message) from e
    where = "、".join(f"{_DAYS[w - 1]}{p}" for w, p in t.slots) or "無"
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="overtime_slots",
        target_type="teacher", target_id=teacher_id,
        detail=f"{t.name}老師的超鐘點節次:{where}"[:500],
    ))
    db.commit()
    return _out(t, True, svc.last_changes(db, [teacher_id]))
