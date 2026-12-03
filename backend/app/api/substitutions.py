"""調代課處理工作台:代課推薦、指派處置、調課(M4-2)。

處置是行政決定,一律限教學組長/教務主任。教師端不在這裡處理(只在通知端「確認收到」)。
"""

from dataclasses import asdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.leave import AffectedPeriod, LeaveRequest
from app.models.substitution import (
    FUNDING_SOURCES,
    SUBSTITUTION_TYPE_CN,
    Substitution,
    SubstitutionType,
)
from app.models.user import Role, User
from app.schemas.substitution import (
    AssignRequest,
    BatchAssignOut,
    BatchAssignRequest,
    BatchSkipOut,
    BillingUpdateIn,
    BillingUpdateOut,
    BlockedTeacherOut,
    CandidateOut,
    MergeOptionsOut,
    RecommendationOut,
    SlipsOut,
    SubstitutionOut,
    SwapOptionsOut,
    TriangleOptionsOut,
)
from app.services import sub_slips, swap_options, swap_slips
from app.services import substitution_recommender as recommender
from app.services import substitutions as sub_service
from app.services.slip_layout import SlipError

router = APIRouter(tags=["substitutions"])

editor = require_roles(Role.scheduler, Role.director)


def _get_affected(db: Session, affected_id: int) -> AffectedPeriod:
    ap = db.get(AffectedPeriod, affected_id)
    if ap is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到受影響節次")
    return ap


def _sub_out(sub: Substitution) -> SubstitutionOut:
    return SubstitutionOut(
        id=sub.id, affected_period_id=sub.affected_period_id, type=sub.type,
        type_label=SUBSTITUTION_TYPE_CN.get(sub.type, sub.type),
        handler_teacher_id=sub.handler_teacher_id,
        handler_name=sub.handler.name if sub.handler else None,
        counts_toward_hours=sub.counts_toward_hours, funding_source=sub.funding_source,
        swap_date=sub.swap_date, swap_period_name=sub.swap_period_name,
        swap_class_names=sub.swap_class_names, swap_subject_name=sub.swap_subject_name,
        tri_teacher_id=sub.tri_teacher_id,
        tri_teacher_name=sub.tri_teacher.name if sub.tri_teacher else "",
        tri_date=sub.tri_date, tri_period_name=sub.tri_period_name,
        tri_class_names=sub.tri_class_names, tri_subject_name=sub.tri_subject_name,
        created_by_name=sub.created_by_name,
    )


@router.get("/affected-periods/{affected_id}/recommendations", response_model=RecommendationOut)
def get_recommendations(
    affected_id: int, db: Session = Depends(get_db), _: User = Depends(editor)
):
    """這一節該找誰代:硬性過濾後排序,每位候選附理由。"""
    affected = _get_affected(db, affected_id)
    rec = recommender.recommend(db, affected)
    return RecommendationOut(
        affected_period_id=rec.affected_period_id,
        no_candidate_hint=rec.no_candidate_hint,
        candidates=[
            CandidateOut(
                teacher_id=c.teacher_id, teacher_name=c.teacher_name,
                same_subject=c.same_subject, at_school_that_day=c.at_school_that_day,
                sub_periods_this_month=c.sub_periods_this_month, reasons=list(c.reasons),
            )
            for c in rec.candidates
        ],
        blocked=[
            BlockedTeacherOut(teacher_id=b.teacher_id, teacher_name=b.teacher_name, reason=b.reason)
            for b in rec.blocked
        ],
    )


@router.get("/affected-periods/{affected_id}/merge-options", response_model=MergeOptionsOut)
def get_merge_options(
    affected_id: int, db: Session = Depends(get_db), _: User = Depends(editor)
):
    """併班:列出這一節正在上自己班的老師(同年級優先、同科目其次),選一位把班併過去。"""
    affected = _get_affected(db, affected_id)
    return MergeOptionsOut.model_validate(
        {"options": [asdict(o) for o in recommender.merge_options(db, affected)]})


@router.get("/affected-periods/{affected_id}/swap-options", response_model=SwapOptionsOut)
def get_swap_options(
    affected_id: int,
    teacher_id: int | None = Query(default=None),
    weeks: int = Query(default=swap_options.DEFAULT_WEEKS, ge=1, le=swap_options.MAX_WEEKS),
    start: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(editor),
):
    """調課:列出請假那週起 `weeks` 週內可對調的節次。未指定教師時只找也教這個班的老師。

    `start`:改從這天所在的那週開始找(v1.4.12:提早請假,想先在前幾週補課)。
    """
    affected = _get_affected(db, affected_id)
    return SwapOptionsOut.model_validate(asdict(swap_options.search(
        db, affected, teacher_id=teacher_id, weeks=weeks, start=start)))


@router.get("/affected-periods/{affected_id}/triangle-options",
            response_model=TriangleOptionsOut)
def get_triangle_options(
    affected_id: int,
    weeks: int = Query(default=swap_options.DEFAULT_WEEKS, ge=1, le=swap_options.MAX_WEEKS),
    start: date | None = Query(default=None),
    teacher_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(editor),
):
    """三角調課(v1.4.20):同一班三位老師輪流換課的可行組合,範圍與互調相同。

    `teacher_id`(v1.4.21):只列有這位老師的組合,並寫出他其餘節次為什麼湊不成。
    """
    affected = _get_affected(db, affected_id)
    return TriangleOptionsOut.model_validate(asdict(swap_options.triangle_search(
        db, affected, weeks=weeks, start=start, teacher_id=teacher_id)))


@router.get("/swap-slips", response_model=SlipsOut)
def get_swap_slips(
    semester_id: int = Query(...),
    affected_period_ids: list[int] = Query(..., min_length=1, max_length=500),
    db: Session = Depends(get_db),
    _: User = Depends(editor),
):
    """調課通知單(教師調課單 + 班級調課單)的列印資料。非調課的節次略過。"""
    try:
        slips = swap_slips.build(db, semester_id, affected_period_ids)
    except SlipError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return SlipsOut.model_validate(asdict(slips))


@router.get("/substitute-slips", response_model=SlipsOut)
def get_substitute_slips(
    semester_id: int = Query(...),
    affected_period_ids: list[int] = Query(..., min_length=1, max_length=500),
    db: Session = Depends(get_db),
    _: User = Depends(editor),
):
    """代課通知單(教師代課單 + 班級代課單)的列印資料。代課與併班以外的節次略過。"""
    try:
        slips = sub_slips.build(db, semester_id, affected_period_ids)
    except SlipError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return SlipsOut.model_validate(asdict(slips))


@router.put("/affected-periods/{affected_id}/substitution", response_model=SubstitutionOut)
def assign_substitution(
    affected_id: int,
    body: AssignRequest,
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """指派處置(代課/調課/併班/自習/不處理);指派即生效並通知處理教師。"""
    affected = _get_affected(db, affected_id)
    backfill = sub_service.is_backfill(affected)
    try:
        sub = sub_service.assign(
            db, affected,
            sub_type=body.type, handler_teacher_id=body.handler_teacher_id,
            counts_toward_hours=body.counts_toward_hours, funding_source=body.funding_source,
            swap_entry_id=body.swap_entry_id, swap_date=body.swap_date,
            swap_period_no=body.swap_period_no,
            created_by_user_id=user.id, created_by_name=user.username,
            tri_teacher_id=body.tri_teacher_id, tri_entry_id=body.tri_entry_id,
            tri_date=body.tri_date, tri_period_no=body.tri_period_no,
        )
    except sub_service.SubstitutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    db.add(AuditLog(
        user_id=user.id, username=user.username, action="assign_substitution",
        target_type="affected_period", target_id=affected.id,
        detail=(
            ("補登 " if backfill else "")
            + f"{affected.leave_request.teacher.name} {affected.date} {affected.period_name}"
            f" → {'三角調課' if sub.is_triangle else SUBSTITUTION_TYPE_CN.get(sub.type, sub.type)}"
            + (f"({sub.handler.name})" if sub.handler else "")
            + (f"、{sub.tri_teacher.name}" if sub.tri_teacher else "")
        )[:500],
    ))
    db.commit()
    db.refresh(sub)
    return _sub_out(sub)


@router.delete("/affected-periods/{affected_id}/substitution", status_code=status.HTTP_200_OK)
def clear_substitution(
    affected_id: int, db: Session = Depends(get_db), user: User = Depends(editor)
):
    """撤回處置:退回待處理,已指派教師收到取消通知。"""
    affected = _get_affected(db, affected_id)
    try:
        sub_service.clear(db, affected, actor_name=user.username)
    except sub_service.SubstitutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return {"affected_period_id": affected.id, "status": affected.status}


@router.get("/substitution-types", response_model=dict[str, str])
def substitution_types(_: User = Depends(editor)):
    return {t.value: SUBSTITUTION_TYPE_CN[t.value] for t in SubstitutionType}


@router.post("/leaves/{leave_id}/substitutions/batch", response_model=BatchAssignOut)
def assign_substitutions_batch(
    leave_id: int,
    body: BatchAssignRequest,
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """整批指派代課:這張假單(或其中一天)還沒處理的節次,全部派給同一位老師。

    派不成的節次(代課老師那一節自己有課等)跳過並回報原因;已處理過的不動。
    """
    leave = db.get(LeaveRequest, leave_id)
    if leave is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到假單")
    backfills = sum(1 for ap in leave.affected_periods if sub_service.is_backfill(ap))
    try:
        done, skipped = sub_service.assign_batch(
            db, leave,
            handler_teacher_id=body.handler_teacher_id,
            funding_source=body.funding_source,
            counts_toward_hours=body.counts_toward_hours, on_date=body.date,
            created_by_user_id=user.id, created_by_name=user.username,
        )
    except sub_service.SubstitutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    if done:
        scope = body.date.isoformat() if body.date else "整張假單"
        handler = done[0].handler
        db.add(AuditLog(
            user_id=user.id, username=user.username, action="assign_substitution_batch",
            target_type="leave_request", target_id=leave.id,
            detail=(
                f"{leave.teacher.name} {scope} → 代課({handler.name if handler else ''})"
                f" {len(done)} 節" + (f",{len(skipped)} 節未派" if skipped else "")
                + (",含補登已過去的節次" if backfills else "")
            )[:500],
        ))
    db.commit()
    return BatchAssignOut(
        assigned=len(done),
        skipped=[
            BatchSkipOut(
                affected_period_id=s.affected_period_id, date=s.date,
                period_name=s.period_name, class_names=s.class_names,
                subject_name=s.subject_name, reason=s.reason,
            )
            for s in skipped
        ],
    )


def _billing_audit(
    db: Session, user: User, target_type: str, target_id: int,
    leave: LeaveRequest, changed: list[AffectedPeriod], body: BillingUpdateIn,
) -> None:
    hours = "" if body.counts_toward_hours is None else (
        ",鐘點計入" if body.counts_toward_hours else ",鐘點不計")
    where = (f"{changed[0].date} {changed[0].period_name}" if len(changed) == 1
             else f"{len(changed)} 節")
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="update_substitution_billing",
        target_type=target_type, target_id=target_id,
        detail=(f"{leave.teacher.name} 的代課 {where} "
                f"計費方式改為「{body.funding_source}」{hours}")[:500],
    ))


@router.patch(
    "/affected-periods/{affected_id}/substitution/billing", response_model=BillingUpdateOut)
def update_substitution_billing(
    affected_id: int,
    body: BillingUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """修改一節代課的計費方式(v1.4.4):代課老師不變;已經過去的節次也可以改,不通知。"""
    affected = _get_affected(db, affected_id)
    try:
        changed = sub_service.update_billing(
            db, [affected], funding_source=body.funding_source,
            counts_toward_hours=body.counts_toward_hours)
    except sub_service.SubstitutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    _billing_audit(db, user, "affected_period", affected.id, affected.leave_request, changed, body)
    db.commit()
    return BillingUpdateOut(updated=len(changed))


@router.patch("/leaves/{leave_id}/substitutions/billing", response_model=BillingUpdateOut)
def update_leave_billing(
    leave_id: int,
    body: BillingUpdateIn,
    db: Session = Depends(get_db),
    user: User = Depends(editor),
):
    """一次修改整張假單所有代課節次的計費方式(v1.4.4)。"""
    leave = db.get(LeaveRequest, leave_id)
    if leave is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到假單")
    try:
        changed = sub_service.update_billing(
            db, list(leave.affected_periods), funding_source=body.funding_source,
            counts_toward_hours=body.counts_toward_hours)
    except sub_service.SubstitutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    _billing_audit(db, user, "leave_request", leave.id, leave, changed, body)
    db.commit()
    return BillingUpdateOut(updated=len(changed))


@router.get("/substitution-funding-sources", response_model=list[str])
def substitution_funding_sources(_: User = Depends(editor)):
    """代課鐘點的計費方式常用選項(印在代課通知單上);畫面也允許自行輸入。"""
    return list(FUNDING_SOURCES)


@router.get("/affected-periods/{affected_id}/substitution", response_model=SubstitutionOut | None)
def get_substitution(
    affected_id: int, db: Session = Depends(get_db), _: User = Depends(editor)
):
    sub = db.scalar(select(Substitution).where(Substitution.affected_period_id == affected_id))
    return _sub_out(sub) if sub else None
