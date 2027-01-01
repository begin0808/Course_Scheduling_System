"""手機/平板巡堂(v1.9.22)。

RBAC:
- 開放、指定巡堂人員、改選項:教學組長(管理員一律可以)。
- 填寫:學校開放後,教學組長、教務主任、管理員,以及被指定的巡堂人員。
- 查詢:教學組長、教務主任、管理員看全部;巡堂人員只看自己填的。**其他老師看不到**
  (內容寫的是老師的上課情形)。
"""

from dataclasses import asdict
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.auth import get_active_user, require_roles
from app.core.clock import school_now, school_today
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.patrol import PatrolRecord, PatrolUser
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.patrol import (
    PatrolAccessOut,
    PatrolCandidateOut,
    PatrolEnabledIn,
    PatrolRecordIn,
    PatrolRecordListOut,
    PatrolRecordOut,
    PatrolSetupIn,
    PatrolSetupOut,
    RoundOut,
)
from app.services import patrol_rounds
from app.services import settings as app_settings
from app.services.slip_layout import school_title

router = APIRouter(tags=["patrol"])

scheduler_only = require_roles(Role.scheduler)

_MANAGERS = {Role.scheduler.value, Role.director.value, Role.admin.value}


def _get_semester(db: Session, semester_id: int) -> Semester:
    sem = db.get(Semester, semester_id)
    if sem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return sem


def _record_out(r: PatrolRecord, user: User) -> PatrolRecordOut:
    return PatrolRecordOut(
        id=r.id, date=r.date, period_no=r.period_no, period_name=r.period_name,
        target=r.target, target_name=r.target_name, subject=r.subject, teacher=r.teacher,
        room=r.room, note=r.note, teaching=r.teaching.splitlines(),
        learning=r.learning.splitlines(), remark=r.remark, patroller_name=r.patroller_name,
        is_mine=r.user_id == user.id, created_at=r.created_at,
    )


def _audit(db: Session, user: User, action: str, detail: str, target_id: int | None = None) -> None:
    db.add(AuditLog(user_id=user.id, username=user.username, action=action,
                    target_type="patrol", target_id=target_id, detail=detail))


@router.get("/patrol/access", response_model=PatrolAccessOut)
def get_access(db: Session = Depends(get_db), user: User = Depends(get_active_user)):
    """目前使用者能不能巡堂、看不看得到紀錄(前端決定要不要顯示選單)。"""
    return patrol_rounds.access(db, user)


# ── 設定(教學組長)──
def _setup_out(db: Session) -> PatrolSetupOut:
    teaching, learning = app_settings.patrol_options(db)
    people = [u for u in db.scalars(select(User).where(User.is_active.is_(True))
                                    .order_by(User.display_name, User.username))
              if not u.role_names & _MANAGERS]
    chosen = set(db.scalars(select(PatrolUser.user_id)))
    return PatrolSetupOut(
        enabled=app_settings.patrol_mobile_enabled(db),
        teaching_options=teaching, learning_options=learning,
        user_ids=[u.id for u in people if u.id in chosen],
        candidates=[PatrolCandidateOut(id=u.id, display_name=u.display_name, username=u.username)
                    for u in people],
    )


@router.get("/patrol/setup", response_model=PatrolSetupOut)
def get_setup(db: Session = Depends(get_db), _: User = Depends(scheduler_only)):
    return _setup_out(db)


@router.put("/patrol/enabled", response_model=PatrolSetupOut)
def put_enabled(
    body: PatrolEnabledIn, db: Session = Depends(get_db), user: User = Depends(scheduler_only),
):
    """開放或關閉。關閉後不能再填,已經填的紀錄仍保留,組長與教務主任照樣查得到。"""
    app_settings.save_patrol_mobile(db, body.enabled)
    _audit(db, user, "update_patrol_mobile", ("開放" if body.enabled else "關閉") + "手機巡堂")
    db.commit()
    return _setup_out(db)


@router.put("/patrol/setup", response_model=PatrolSetupOut)
def put_setup(
    body: PatrolSetupIn, db: Session = Depends(get_db), user: User = Depends(scheduler_only),
):
    wanted = set(body.user_ids)
    people = list(db.scalars(select(User).where(User.id.in_(wanted or {0}), User.is_active)))
    if len(people) != len(wanted):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "有帳號已停用或不存在,請重新整理頁面")
    app_settings.save_patrol_options(db, body.teaching_options, body.learning_options)
    db.execute(delete(PatrolUser))
    db.add_all(PatrolUser(user_id=u.id) for u in people)
    names = "、".join(sorted(u.display_name or u.username for u in people)) or "無"
    _audit(db, user, "update_patrol_setup", f"修改巡堂設定;指定的巡堂人員:{names}"[:500])
    db.commit()
    return _setup_out(db)


# ── 巡堂 ──
@router.get("/patrol/round", response_model=RoundOut)
def get_round(
    semester_id: int = Query(...),
    on: date | None = Query(default=None, alias="date", description="預設為學校時區的今天"),
    at: datetime | None = Query(default=None, description="指定時刻(供測試與列印);預設為現在"),
    db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    """一天每一節各班的課(已套用當天的調代課),附上自己已經填的。

    教學組長、教務主任不論有沒有開放都看得到(儀表板「列印這一節」也用這裡)。
    """
    who = patrol_rounds.access(db, user)
    if not (who.can_view_all or who.can_patrol):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "權限不足")
    semester = _get_semester(db, semester_id)
    now = school_now() if at is None else at
    if now.tzinfo is not None:
        now = now.astimezone(school_now().tzinfo).replace(tzinfo=None)
    day = on or now.date()
    out = RoundOut.model_validate(asdict(patrol_rounds.build(db, semester, day, now)))
    out.records = [_record_out(r, user)
                   for r in patrol_rounds.my_records(db, semester_id, day, user)]
    return out


@router.post("/patrol/records", response_model=PatrolRecordOut)
def save_record(
    body: PatrolRecordIn, semester_id: int = Query(...),
    db: Session = Depends(get_db), user: User = Depends(get_active_user),
):
    """存一班的巡堂紀錄;同一節同一班再存就是修改自己那一筆。"""
    if not patrol_rounds.access(db, user).can_patrol:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "學校目前沒有開放,或您不是巡堂人員")
    semester = _get_semester(db, semester_id)
    try:
        record = patrol_rounds.save(
            db, semester, user, on=body.date, now=school_now().replace(tzinfo=None),
            period_no=body.period_no, target=body.target,
            teaching=body.teaching, learning=body.learning, remark=body.remark)
    except patrol_rounds.PatrolRoundError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.commit()
    db.refresh(record)
    return _record_out(record, user)


@router.get("/patrol/records", response_model=PatrolRecordListOut)
def list_records(
    semester_id: int = Query(...),
    date_from: date | None = Query(default=None, description="預設為今天"),
    date_to: date | None = Query(default=None, description="預設為今天"),
    q: str = Query(default="", max_length=60, description="班級、老師、科目或巡堂人員"),
    db: Session = Depends(get_db),
    user: User = Depends(get_active_user),
):
    who = patrol_rounds.access(db, user)
    if not (who.can_view_all or who.can_patrol):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "權限不足")
    _get_semester(db, semester_id)
    start, end = date_from or school_today(), date_to or school_today()
    if end < start:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "結束日期不可早於開始日期")
    rows, more = patrol_rounds.query(
        db, semester_id, date_from=start, date_to=end, keyword=q,
        user_id=None if who.can_view_all else user.id)
    return PatrolRecordListOut(
        title=school_title(db, semester_id),
        records=[_record_out(r, user) for r in rows], truncated=more)


@router.delete("/patrol/records/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(
    record_id: int, db: Session = Depends(get_db), user: User = Depends(get_active_user),
):
    """刪除點錯的紀錄:自己填的,或由教學組長刪除。"""
    who = patrol_rounds.access(db, user)
    record = db.get(PatrolRecord, record_id)
    mine = record is not None and record.user_id == user.id and (who.can_patrol or who.can_view_all)
    # 不是自己的一律說找不到,不透露別人有沒有填
    if record is None or not (mine or who.can_setup):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到這筆巡堂紀錄")
    _audit(db, user, "delete_patrol_record",
           f"刪除巡堂紀錄:{record.date} {record.period_name} {record.target_name}"
           f"(巡堂人員 {record.patroller_name})", record.id)
    db.delete(record)
    db.commit()
