"""請假登記與受影響節次(M4-1)。

RBAC:教師只能登記/銷自己的假、只看得到自己的假單;
教學組長與教務主任可代登、可看全校、可代銷。
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.auth import get_active_user, require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.basedata import Teacher
from app.models.leave import (
    LEAVE_TYPE_CN,
    OTHER_NEEDS_REASON,
    REGISTRABLE_LEAVE_TYPES,
    AffectedStatus,
    HomeroomCover,
    LeaveRequest,
    LeaveStatus,
    LeaveType,
)
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.leave import (
    AffectedPeriodOut,
    DayPeriodOut,
    HomeroomCoverOut,
    LeaveCancelled,
    LeaveRequestIn,
    LeaveRequestOut,
    LeaveSummaryOut,
    LeaveUpdateIn,
    OwnSubstituteSetting,
    ProposedBusyOut,
    SkippedPeriodOut,
    SwapRequestIn,
    TeacherNameOut,
)
from app.services import leaves as leave_service
from app.services import settings as app_settings
from app.services.teachers import current_teacher

router = APIRouter(tags=["leaves"])

# 假單清單的保護性上限(M6-5);完整分頁 UI 留 v1.2
MAX_LEAVE_ROWS = 1000

registrar = require_roles(Role.scheduler, Role.director)  # 可代登/代銷
scheduler_only = require_roles(Role.scheduler)


def _is_registrar(user: User) -> bool:
    """可代登/代銷/看全校。admin 一律通過(與 require_roles 一致)。"""
    return bool(user.role_names & {Role.scheduler.value, Role.director.value, Role.admin.value})


def _get_semester(db: Session, semester_id: int) -> Semester:
    sem = db.get(Semester, semester_id)
    if sem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return sem


def cover_out(c: HomeroomCover) -> HomeroomCoverOut:
    return HomeroomCoverOut(
        id=c.id, date=c.date, weekday=c.weekday, class_name=c.class_name,
        part_label=c.part_label, is_half_day=c.is_half_day,
        status=leave_service.cover_status(c), no_cover=c.no_cover,
        is_past=leave_service.cover_is_past(c.date),
        handler_teacher_id=c.handler_teacher_id,
        handler_name=c.handler.name if c.handler else None,
    )


def _serialize(leave: LeaveRequest) -> LeaveRequestOut:
    periods = sorted(leave.affected_periods, key=lambda p: (p.date, p.period_no))
    return LeaveRequestOut(
        id=leave.id, semester_id=leave.semester_id,
        teacher_id=leave.teacher_id, teacher_name=leave.teacher.name,
        leave_type=leave.leave_type,
        leave_type_label=LEAVE_TYPE_CN.get(leave.leave_type, leave.leave_type),
        start_date=leave.start_date, start_time=leave.start_time,
        end_date=leave.end_date, end_time=leave.end_time,
        reason=leave.reason, status=leave.status,
        created_by_name=leave.created_by_name, created_at=leave.created_at,
        affected_count=len(periods),
        pending_count=sum(1 for p in periods if p.status == AffectedStatus.pending.value),
        affected_periods=[
            AffectedPeriodOut(
                **{k: getattr(p, k) for k in (
                    "id", "date", "weekday", "period_no", "period_name", "start_time",
                    "end_time", "subject_name", "class_names", "room_name",
                    "handler_teacher_id",
                )},
                status=leave_service.effective_status(p.status, p.date, p.end_time),
                is_past=clock.is_past_slot(p.date, p.end_time),
                handler_name=p.handler.name if p.handler else None,
                sub_type=p.substitution.type if p.substitution else None,
                swap_date=p.substitution.swap_date if p.substitution else None,
                swap_period_name=p.substitution.swap_period_name if p.substitution else "",
                tri_teacher_name=(p.substitution.tri_teacher.name
                                  if p.substitution and p.substitution.tri_teacher else ""),
                tri_date=p.substitution.tri_date if p.substitution else None,
                tri_period_name=p.substitution.tri_period_name if p.substitution else "",
                funding_source=p.substitution.funding_source if p.substitution else "",
                counts_toward_hours=(
                    p.substitution.counts_toward_hours if p.substitution else None),
            )
            for p in periods
        ],
        homeroom_covers=[cover_out(c) for c in leave.homeroom_covers],
        cover_pending_count=sum(
            1 for c in leave.homeroom_covers if c.status == AffectedStatus.pending.value),
        proposed_teacher_id=leave.proposed_teacher_id,
        proposed_name=leave.proposed_name, proposed_note=leave.proposed_note,
    )


def _resolve_target_teacher(db: Session, semester_id: int, body_teacher_id: int | None, user: User):
    """代登指定教師;自登則解析登入者綁定的教師主檔。"""
    if body_teacher_id is not None:
        if not _is_registrar(user):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "只有教學組長或教務主任可代為登記")
        teacher = leave_service.find_teacher(db, semester_id, body_teacher_id)
        if teacher is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到教師")
        return teacher

    teacher = current_teacher(db, user, semester_id)
    if teacher is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "您的帳號尚未綁定本學期的教師主檔,無法登記請假;請洽教學組長",
        )
    return teacher


@router.post("/leaves", response_model=LeaveRequestOut, status_code=status.HTTP_201_CREATED)
def create_leave(
    body: LeaveRequestIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    """登記請假,並依已發布課表展開受影響節次。"""
    sem = _get_semester(db, semester_id)
    # 調課(未請假)走「新增調課」,不從請假登記進來
    if body.leave_type not in REGISTRABLE_LEAVE_TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"未知的假別:{body.leave_type}")
    if body.leave_type == LeaveType.other.value and not body.reason.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, OTHER_NEEDS_REASON)

    if body.proposed is not None and not app_settings.own_substitute_enabled(db):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "學校目前沒有開放填寫代課老師,請重新整理頁面再登記;代課由教學組安排")

    teacher = _resolve_target_teacher(db, semester_id, body.teacher_id, user)
    on_behalf = teacher.user_id != user.id

    try:
        leave, skipped = leave_service.create(
            db, sem, teacher,
            leave_type=body.leave_type,
            start_date=body.start_date, start_time=body.start_time,
            end_date=body.end_date, end_time=body.end_time,
            reason=body.reason,
            created_by_user_id=user.id, created_by_name=user.username,
            notify_teacher=on_behalf,
        )
        if body.proposed is not None:
            leave_service.propose_substitute(
                db, leave, teacher_id=body.proposed.teacher_id,
                name=body.proposed.name, note=body.proposed.note)
    except leave_service.LeaveError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    db.add(AuditLog(
        user_id=user.id, username=user.username, action="create_leave",
        target_type="leave_request", target_id=leave.id,
        detail=(
            f"{teacher.name} {leave_service.range_text(leave)}"
            f" {LEAVE_TYPE_CN.get(leave.leave_type, '')},"
            f"受影響 {len(leave.affected_periods)} 節"
            + (f",代導 {len(leave.homeroom_covers)} 天次" if leave.homeroom_covers else "")
            + (f",自找代課 {leave.proposed_name}" if leave.proposed_name else "")
        )[:500],
    ))
    db.commit()
    db.refresh(leave)
    out = _serialize(leave)
    out.skipped = [SkippedPeriodOut(date=s.day, period_name=s.period_name, taken_by=s.taken_by)
                   for s in skipped]
    out.proposed_busy = [ProposedBusyOut(date=p.date, period_name=p.period_name)
                         for p in leave_service.proposed_busy(db, leave)]
    return out


# ── 老師自己找好的代課老師(v1.9.21):學校決定要不要開放,預設關閉 ──
@router.get("/leave-settings/own-substitute", response_model=OwnSubstituteSetting)
def get_own_substitute(db: Session = Depends(get_db), _: User = Depends(get_active_user)):
    return OwnSubstituteSetting(enabled=app_settings.own_substitute_enabled(db))


@router.put("/leave-settings/own-substitute", response_model=OwnSubstituteSetting)
def put_own_substitute(
    body: OwnSubstituteSetting, db: Session = Depends(get_db),
    user: User = Depends(scheduler_only),
):
    """教學組長開放或關閉。關閉後已經填的人選仍留在假單上給教學組看。"""
    app_settings.save_own_substitute(db, body.enabled)
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_own_substitute",
        target_type="app_setting", target_id=None,
        detail=("開放" if body.enabled else "關閉") + "老師請假時填寫自己找好的代課老師",
    ))
    db.commit()
    return OwnSubstituteSetting(enabled=app_settings.own_substitute_enabled(db))


@router.get("/leave-settings/own-substitute/teachers", response_model=list[TeacherNameOut])
def own_substitute_teachers(
    semester_id: int = Query(...), db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    """可以填的老師(含已建立的外聘老師)。只給姓名;沒開放時不提供。老師登記自己的假,不列自己。"""
    if not app_settings.own_substitute_enabled(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "學校目前沒有開放填寫代課老師")
    _get_semester(db, semester_id)
    me = None if _is_registrar(user) else current_teacher(db, user, semester_id)
    rows = db.scalars(
        select(Teacher).where(Teacher.semester_id == semester_id, Teacher.is_active.is_(True))
        .order_by(Teacher.sort_order, Teacher.name)
    ).all()
    return [t for t in rows if me is None or t.id != me.id]


@router.get("/leaves", response_model=list[LeaveRequestOut])
def list_leaves(
    semester_id: int = Query(...),
    teacher_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    """組長看全校;教師只看得到自己的假單(即使指定了別人的 teacher_id)。"""
    _get_semester(db, semester_id)
    stmt = select(LeaveRequest).where(LeaveRequest.semester_id == semester_id)

    if not _is_registrar(user):
        me = current_teacher(db, user, semester_id)
        if me is None:
            return []
        stmt = stmt.where(LeaveRequest.teacher_id == me.id)
    elif teacher_id is not None:
        stmt = stmt.where(LeaveRequest.teacher_id == teacher_id)

    # 保護性上限(M6-5):整學期的假單會越積越多,不設限就會一次全部拉進記憶體。
    # 取最新的 MAX_LEAVE_ROWS 筆;完整分頁 UI 留 v1.2。
    rows = db.scalars(
        stmt.order_by(LeaveRequest.start_date.desc(), LeaveRequest.id.desc())
        .limit(MAX_LEAVE_ROWS)
    ).unique()
    return [_serialize(leave) for leave in rows]


def _get_leave(db: Session, leave_id: int, user: User) -> LeaveRequest:
    leave = db.get(LeaveRequest, leave_id)
    if leave is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到假單")
    if not _is_registrar(user):
        me = current_teacher(db, user, leave.semester_id)
        if me is None or me.id != leave.teacher_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "只能存取自己的假單")
    return leave


@router.get("/leaves/{leave_id}", response_model=LeaveRequestOut)
def get_leave(leave_id: int, db: Session = Depends(get_db), user: User = Depends(get_active_user)):
    return _serialize(_get_leave(db, leave_id, user))


@router.get("/leaves/{leave_id}/summary", response_model=LeaveSummaryOut)
def leave_summary(
    leave_id: int, db: Session = Depends(get_db), user: User = Depends(get_active_user),
):
    """假單調代課總表(v1.9.14):校名、學期加上整張假單(受影響的節次與代導)。"""
    leave = _get_leave(db, leave_id, user)
    sem = db.get(Semester, leave.semester_id)
    return LeaveSummaryOut(
        school_name=app_settings.school_name(db),
        semester_label=sem.label if sem is not None else "",
        leave=_serialize(leave),
    )


@router.patch("/leaves/{leave_id}", response_model=LeaveRequestOut)
def update_leave(
    leave_id: int,
    body: LeaveUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(registrar),
):
    """修改假單的假別與事由(v1.4.4,組長回報:假別預設病假,登成病假改不回來)。

    只改紀錄上的資訊,受影響節次與代導不動,也不通知;已安排代課的計費方式**不會跟著變**
    (組長可能已經手動調過),畫面會提醒到「調代課處理」一併修改。
    """
    leave = _get_leave(db, leave_id, user)
    if leave.status == LeaveStatus.cancelled.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "此假單已銷假,無法修改")
    if leave.leave_type == LeaveType.swap_only.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "這是沒有請假的調課,不能改成請假")
    if body.leave_type is not None and body.leave_type not in REGISTRABLE_LEAVE_TYPES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"未知的假別:{body.leave_type}")
    new_type = body.leave_type if body.leave_type is not None else leave.leave_type
    new_reason = body.reason if body.reason is not None else leave.reason
    if new_type == LeaveType.other.value and not new_reason.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, OTHER_NEEDS_REASON)

    changes: list[str] = []
    if body.leave_type is not None and body.leave_type != leave.leave_type:
        changes.append(
            f"假別 {LEAVE_TYPE_CN[leave.leave_type]} → {LEAVE_TYPE_CN[body.leave_type]}")
        leave.leave_type = body.leave_type
    if body.reason is not None and body.reason != leave.reason:
        changes.append(f"事由「{leave.reason}」→「{body.reason}」")
        leave.reason = body.reason
    if changes:
        db.add(AuditLog(
            user_id=user.id, username=user.username, action="update_leave",
            target_type="leave_request", target_id=leave.id,
            detail=(f"{leave.teacher.name} {leave_service.range_text(leave)}:"
                    + ";".join(changes))[:500],
        ))
        db.commit()
        db.refresh(leave)
    return _serialize(leave)


@router.post("/leaves/{leave_id}/cancel", response_model=LeaveCancelled)
def cancel_leave(
    leave_id: int, db: Session = Depends(get_db), user: User = Depends(get_active_user)
):
    """銷假:級聯取消所有受影響節次,已被指派的代課教師會收到取消通知。

    已完成的節次不動——那堂課已經上過了,事後銷假不能把歷史抹掉。
    """
    leave = _get_leave(db, leave_id, user)
    try:
        revoked, revoked_covers = leave_service.cancel(db, leave, actor_name=user.username)
    except leave_service.LeaveError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    notified = sorted({p.handler.name for p in revoked if p.handler}
                      | {c.handler.name for c in revoked_covers if c.handler})
    detail = (f"{leave.teacher.name} 取消調課(未請假),取消 {len(revoked)} 節已成立的調課"
              if leave.leave_type == LeaveType.swap_only.value
              else f"{leave.teacher.name} 銷假,取消 {len(revoked)} 節已指派代課")
    if revoked_covers:
        detail += f"、{len(revoked_covers)} 天次已安排代導"
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="cancel_leave",
        target_type="leave_request", target_id=leave.id, detail=detail[:500],
    ))
    db.commit()
    return LeaveCancelled(
        id=leave.id, status=leave.status, revoked_count=len(revoked),
        revoked_cover_count=len(revoked_covers), notified_teachers=notified,
    )


@router.get("/leaves/{leave_id}/affected", response_model=list[AffectedPeriodOut])
def list_affected(
    leave_id: int, db: Session = Depends(get_db), user: User = Depends(get_active_user)
):
    return _serialize(_get_leave(db, leave_id, user)).affected_periods


@router.get("/leave-types", response_model=dict[str, str])
def leave_types(_: object = Depends(get_active_user)):
    """請假登記可選的假別(不含「調課(未請假)」)。"""
    return {t.value: LEAVE_TYPE_CN[t] for t in LeaveType if t.value in REGISTRABLE_LEAVE_TYPES}


@router.get("/teachers/{teacher_id}/day-periods", response_model=list[DayPeriodOut])
def teacher_day_periods(
    teacher_id: int,
    semester_id: int = Query(...),
    on: date = Query(..., alias="date"),
    db: Session = Depends(get_db),
    _: User = Depends(registrar),
):
    """這位老師這一天的課,給「新增調課(未請假)」勾選(v1.4.5)。"""
    sem = _get_semester(db, semester_id)
    if leave_service.find_teacher(db, semester_id, teacher_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到教師")
    taken = leave_service.taken_periods(db, teacher_id, on)
    return [
        DayPeriodOut(
            period_no=p.period_no, period_name=p.period_name,
            start_time=p.start_time, end_time=p.end_time,
            class_names=p.class_names, subject_name=p.subject_name,
            is_past=clock.is_past_slot(p.date, p.end_time),
            taken_by=taken.get(p.period_no, ""),
        )
        for p in leave_service.day_periods(db, sem, teacher_id, on)
    ]


@router.post("/swap-requests", response_model=LeaveRequestOut, status_code=status.HTTP_201_CREATED)
def create_swap_request(
    body: SwapRequestIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(registrar),
):
    """新增調課(未請假,v1.4.5,組長回報):老師沒請假,只是要把這幾節和別人調。

    建好後在「調代課處理」照一般調課的方式選對調節次;不出現在請假登記。
    """
    sem = _get_semester(db, semester_id)
    teacher = leave_service.find_teacher(db, semester_id, body.teacher_id)
    if teacher is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到教師")
    try:
        leave = leave_service.create_swap_request(
            db, sem, teacher, day=body.date, period_nos=body.period_nos, reason=body.reason,
            created_by_user_id=user.id, created_by_name=user.username,
        )
    except leave_service.LeaveError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="create_swap_request",
        target_type="leave_request", target_id=leave.id,
        detail=(f"{teacher.name} {leave.start_date} "
                + "、".join(p.period_name for p in leave.affected_periods)
                + " 調課(未請假)")[:500],
    ))
    db.commit()
    db.refresh(leave)
    return _serialize(leave)
