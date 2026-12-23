"""課表上指定的超鐘點節次(v1.9.7)。

學校慣例:課表排定後,由超鐘點的老師指定週課表哪幾節是固定超鐘點,課表標「(超)」。
組長(教學組長)在「課表查詢」的教師課表上逐格標記;教務主任可以看節數,不能改;
所有人看教師課表時都看得到「超」。
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_active_user, require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.overtime_slot import OvertimeSlotsIn, SlotOut, TeacherSlotsOut
from app.services import overtime_slots as svc

router = APIRouter(tags=["overtime-slots"])

editor = require_roles(Role.scheduler)
_COUNT_ROLES = {Role.admin.value, Role.scheduler.value, Role.director.value}
_DAYS = "一二三四五六日"


def _out(t: svc.TeacherSlots, with_counts: bool) -> TeacherSlotsOut:
    return TeacherSlotsOut(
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
    return [_out(t, with_counts) for t in svc.summary(db, semester_id)]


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
    return _out(t, True)
