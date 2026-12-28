"""國小導師調整課表(v1.9.0)。

組長(教學組長):選一份草稿、設定開放期間(到幾點幾分截止)、看國小導師名單與帳號狀態、
看導師換了哪些課、退回。教務主任可以看,不能改。
導師:這學期國小班的導師,在開放期間把自己班裡、只有自己上的兩節課互換。
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.timetables import _serialize_entry
from app.core.auth import get_active_user, require_roles
from app.core.clock import school_now
from app.core.config import settings
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.basedata import ClassTrack, ClassUnit
from app.models.homeroom_swap import HomeroomSwap, HomeroomWindow
from app.models.semester import Semester
from app.models.timetable import Timetable, TimetableStatus
from app.models.user import Role, User
from app.schemas.homeroom_swap import (
    HomeroomAdminOut,
    HomeroomEntryOut,
    MyClass,
    MyClassTimetableOut,
    MyHomeroomOut,
    RevertClassIn,
    RevertResult,
    RosterRow,
    SwapIn,
    SwapOptionOut,
    SwapOut,
    WindowIn,
    WindowOut,
)
from app.schemas.semester import PeriodTableOut
from app.services import homeroom_swaps as service
from app.services import period_tables as pt_service
from app.services.homeroom_swaps import SwapError, aware
from app.services.teachers import current_teacher

router = APIRouter(tags=["homeroom-swaps"])

viewer = require_roles(Role.scheduler, Role.director)
editor = require_roles(Role.scheduler)


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.tz)


def _school_time(dt: datetime) -> datetime:
    """畫面送來沒有時區的時間當作學校時區;存進資料庫一律換成 UTC(SQLite 不留時區)。"""
    return (dt.replace(tzinfo=_tz()) if dt.tzinfo is None else dt).astimezone(UTC)


def _local(dt: datetime) -> datetime:
    return aware(dt).astimezone(_tz())


def _when(dt: datetime) -> str:
    d = _local(dt)
    return f"{d.month}/{d.day} {d:%H:%M}"


def _semester(db: Session, semester_id: int) -> Semester:
    s = db.get(Semester, semester_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return s


def _window_out(w: HomeroomWindow) -> WindowOut:
    return WindowOut(
        timetable_id=w.timetable_id, timetable_name=w.timetable.name,
        opens_at=_local(w.opens_at), closes_at=_local(w.closes_at),
        state=service.window_state(w), updated_by_name=w.updated_by_name,
    )


def _swap_out(s: HomeroomSwap, class_names: dict[int, str]) -> SwapOut:
    return SwapOut(
        id=s.id, class_id=s.class_unit_id, class_name=class_names.get(s.class_unit_id, ""),
        teacher_name=s.teacher_name, text=service.describe(s),
        a_weekday=s.a_weekday, a_period_no=s.a_period_no,
        b_weekday=s.b_weekday, b_period_no=s.b_period_no,
        a_subject=s.a_subject, b_subject=s.b_subject, span=s.span,
        created_at=_local(s.created_at),
        reverted_at=_local(s.reverted_at) if s.reverted_at else None,
        reverted_by_name=s.reverted_by_name,
    )


def _class_names(db: Session, semester_id: int) -> dict[int, str]:
    return dict(db.execute(
        select(ClassUnit.id, ClassUnit.name).where(ClassUnit.semester_id == semester_id)).all())


def _error(e: SwapError) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT,
                         detail={"message": e.message, "conflicts": e.conflicts})


# ── 組長:開放設定與導師名單 ─────────
def _roster(db: Session, semester_id: int, w: HomeroomWindow | None) -> list[RosterRow]:
    classes = db.scalars(select(ClassUnit).where(
        ClassUnit.semester_id == semester_id, ClassUnit.track == ClassTrack.elementary.value,
    ).order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)).all()
    counts: dict[int, int] = {}
    if w is not None:
        counts = dict(db.execute(
            select(HomeroomSwap.class_unit_id, func.count())
            .where(HomeroomSwap.timetable_id == w.timetable_id,
                   HomeroomSwap.reverted_at.is_(None))
            .group_by(HomeroomSwap.class_unit_id)).all())
    rows: list[RosterRow] = []
    for c in classes:
        t = c.homeroom_teacher
        row = RosterRow(class_id=c.id, class_name=c.name, grade=c.grade,
                        status="no_teacher", swap_count=counts.get(c.id, 0))
        if t is not None:
            row.teacher_id, row.teacher_name = t.id, t.name
            user = t.user
            row.username = user.username if user else None
            if not t.is_active:
                row.status = "teacher_inactive"
            elif user is None:
                row.status = "no_account"
            elif not user.is_active:
                row.status = "disabled"
            elif user.must_change_password:
                row.status = "must_change"
            else:
                row.status = "ok"
        rows.append(row)
    return rows


@router.get("/homeroom-window", response_model=HomeroomAdminOut)
def get_window(semester_id: int = Query(...), db: Session = Depends(get_db),
               _: User = Depends(viewer)) -> HomeroomAdminOut:
    _semester(db, semester_id)
    w = service.window_for(db, semester_id)
    return HomeroomAdminOut(window=_window_out(w) if w else None,
                            roster=_roster(db, semester_id, w))


@router.put("/homeroom-window", response_model=HomeroomAdminOut)
def set_window(body: WindowIn, semester_id: int = Query(...), db: Session = Depends(get_db),
               user: User = Depends(editor)) -> HomeroomAdminOut:
    """開放(或修改開放期間、改開放另一份草稿)。同一學期一次只開放一份草稿。"""
    _semester(db, semester_id)
    tt = db.get(Timetable, body.timetable_id)
    if tt is None or tt.semester_id != semester_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "請選這學期的一份草稿")
    if tt.status != TimetableStatus.draft.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "已發布的課表不能開放給導師調整,請選一份草稿")
    opens, closes = _school_time(body.opens_at), _school_time(body.closes_at)
    if closes <= opens:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "截止時間要晚於開始時間")
    if closes <= school_now():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "截止時間已經過了,請重新設定")
    w = service.window_for(db, semester_id)
    if w is None:
        w = HomeroomWindow(semester_id=semester_id)
        db.add(w)
    w.timetable_id = tt.id
    w.timetable = tt
    w.opens_at, w.closes_at = opens, closes
    w.updated_by_name = user.display_name or user.username
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="homeroom_window",
        target_type="timetable", target_id=tt.id,
        detail=f"開放導師調整「{tt.name}」{_when(opens)} ~ {_when(closes)}",
    ))
    db.commit()
    return get_window(semester_id, db, user)


@router.post("/homeroom-window/close", response_model=HomeroomAdminOut)
def close_window(semester_id: int = Query(...), db: Session = Depends(get_db),
                 user: User = Depends(editor)) -> HomeroomAdminOut:
    """提早結束:截止時間改成現在。"""
    w = service.window_for(db, semester_id)
    if w is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "還沒有開放給導師調整")
    now = school_now().astimezone(UTC)
    if aware(w.closes_at) > now:
        w.closes_at = now
        if aware(w.opens_at) > now:
            w.opens_at = now
        w.updated_by_name = user.display_name or user.username
        db.add(AuditLog(
            user_id=user.id, username=user.username, action="homeroom_window_close",
            target_type="timetable", target_id=w.timetable_id,
            detail=f"結束導師調整「{w.timetable.name}」",
        ))
        db.commit()
    return get_window(semester_id, db, user)


@router.get("/homeroom-swaps", response_model=list[SwapOut])
def list_swaps(semester_id: int = Query(...), timetable_id: int | None = None,
               db: Session = Depends(get_db), _: User = Depends(viewer)) -> list[SwapOut]:
    """導師換過的課(新的在前);沒指定課表就看目前開放的那一份。"""
    if timetable_id is None:
        w = service.window_for(db, semester_id)
        if w is None:
            return []
        timetable_id = w.timetable_id
    tt = db.get(Timetable, timetable_id)
    if tt is None or tt.semester_id != semester_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到課表")
    names = _class_names(db, semester_id)
    rows = db.scalars(select(HomeroomSwap).where(HomeroomSwap.timetable_id == tt.id)
                      .order_by(HomeroomSwap.id.desc()))
    return [_swap_out(s, names) for s in rows]


@router.post("/homeroom-swaps/{swap_id}/revert", response_model=SwapOut)
def revert_swap(swap_id: int, db: Session = Depends(get_db),
                user: User = Depends(editor)) -> SwapOut:
    s = db.get(HomeroomSwap, swap_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到這筆異動")
    try:
        service.revert(db, s, user)
    except SwapError as e:
        db.rollback()
        raise _error(e) from e
    db.commit()
    tt = db.get(Timetable, s.timetable_id)
    return _swap_out(s, _class_names(db, tt.semester_id if tt else 0))


@router.post("/homeroom-swaps/revert-class", response_model=RevertResult)
def revert_class(body: RevertClassIn, semester_id: int = Query(...),
                 db: Session = Depends(get_db), user: User = Depends(editor)) -> RevertResult:
    """這一班在開放中的那份草稿裡的互換,從最後一筆往前全部退回;有一筆退不回就全部不動。"""
    w = service.window_for(db, semester_id)
    if w is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "還沒有開放給導師調整")
    swaps = db.scalars(select(HomeroomSwap).where(
        HomeroomSwap.timetable_id == w.timetable_id,
        HomeroomSwap.class_unit_id == body.class_id,
        HomeroomSwap.reverted_at.is_(None),
    ).order_by(HomeroomSwap.id.desc())).all()
    for s in swaps:
        try:
            service.revert(db, s, user)
        except SwapError as e:
            db.rollback()
            raise _error(SwapError(f"「{service.describe(s)}」退不回去:{e.message}",
                                   e.conflicts)) from e
    db.commit()
    return RevertResult(reverted=len(swaps))


# ── 導師 ────────────────────────────
@router.get("/my-homeroom", response_model=MyHomeroomOut)
def my_homeroom(semester_id: int | None = None, db: Session = Depends(get_db),
                user: User = Depends(get_active_user)) -> MyHomeroomOut:
    """我是哪幾班的國小導師、組長有沒有開放;不是國小導師就回空清單(選單不顯示)。

    沒指定學期時,找組長開放中(或即將開放、已截止但還沒發布)的那個學期:開放的常是
    還沒開始的下學期,不能用「今天所在的學期」。
    """
    if semester_id is None:
        windows = db.scalars(select(HomeroomWindow).order_by(HomeroomWindow.id.desc())).all()
        for w in windows:
            if service.window_state(w) == "published":
                continue
            if service.homeroom_classes(db, user, w.semester_id):
                semester_id = w.semester_id
                break
        if semester_id is None:
            return MyHomeroomOut()
    classes = service.homeroom_classes(db, user, semester_id)
    if not classes:
        return MyHomeroomOut()
    current = service.window_for(db, semester_id)
    sem = db.get(Semester, semester_id)
    return MyHomeroomOut(semester_id=semester_id, semester_name=sem.label if sem else "",
                         classes=[MyClass(id=c.id, name=c.name) for c in classes],
                         window=_window_out(current) if current else None)


def _my_class(db: Session, user: User, semester_id: int, class_id: int) -> ClassUnit:
    c = next((c for c in service.homeroom_classes(db, user, semester_id) if c.id == class_id),
             None)
    if c is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能調整自己導師班(國小)的課表")
    return c


def _my_window(db: Session, semester_id: int, *, must_be_open: bool) -> HomeroomWindow:
    w = service.window_for(db, semester_id)
    if w is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "教學組長還沒有開放調整課表")
    state = service.window_state(w)
    if state == "published":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "課表已經發布,不能再調整;要換課請找教學組長")
    if must_be_open and state == "upcoming":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"還沒開放,{_when(w.opens_at)} 開始")
    if must_be_open and state == "closed":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"已經在 {_when(w.closes_at)} 截止;要換課請找教學組長")
    return w


@router.get("/my-homeroom/classes/{class_id}", response_model=MyClassTimetableOut)
def my_class_timetable(class_id: int, semester_id: int = Query(...),
                       db: Session = Depends(get_db),
                       user: User = Depends(get_active_user)) -> MyClassTimetableOut:
    c = _my_class(db, user, semester_id, class_id)
    w = _my_window(db, semester_id, must_be_open=False)
    teacher = current_teacher(db, user, semester_id)
    assert teacher is not None  # _my_class 已確認
    table = pt_service.resolve_period_table(db, c)
    if table is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "此學期尚無任何節次表")
    editable = service.window_state(w) == "open"
    entries: list[HomeroomEntryOut] = []
    for e in service.class_entries(db, w.timetable_id, c.id):
        reason = service.blocked_reason(e, teacher, c.id)
        entries.append(HomeroomEntryOut(
            **_serialize_entry(e).model_dump(), movable=editable and reason is None,
            blocked_reason=reason))
    names = {c.id: c.name}
    swaps = db.scalars(select(HomeroomSwap).where(
        HomeroomSwap.timetable_id == w.timetable_id, HomeroomSwap.class_unit_id == c.id,
    ).order_by(HomeroomSwap.id.desc()))
    return MyClassTimetableOut(
        class_id=c.id, class_name=c.name, window=_window_out(w),
        period_table=PeriodTableOut.model_validate(table), entries=entries,
        swaps=[_swap_out(s, names) for s in swaps],
    )


@router.get("/my-homeroom/classes/{class_id}/options", response_model=list[SwapOptionOut])
def my_swap_options(class_id: int, entry_id: int = Query(...), semester_id: int = Query(...),
                    db: Session = Depends(get_db),
                    user: User = Depends(get_active_user)) -> list[SwapOptionOut]:
    """選了一節之後,這班其他每一節能不能和它互換。"""
    c = _my_class(db, user, semester_id, class_id)
    w = _my_window(db, semester_id, must_be_open=True)
    teacher = current_teacher(db, user, semester_id)
    assert teacher is not None
    try:
        opts = service.swap_options(db, w.timetable, teacher, c.id, entry_id)
    except SwapError as e:
        raise _error(e) from e
    return [SwapOptionOut(entry_id=o.entry_id, ok=o.ok, reason=o.reason, conflicts=o.conflicts)
            for o in opts]


@router.post("/my-homeroom/classes/{class_id}/swap", response_model=MyClassTimetableOut)
def my_swap(class_id: int, body: SwapIn, semester_id: int = Query(...),
            db: Session = Depends(get_db),
            user: User = Depends(get_active_user)) -> MyClassTimetableOut:
    c = _my_class(db, user, semester_id, class_id)
    w = _my_window(db, semester_id, must_be_open=True)
    teacher = current_teacher(db, user, semester_id)
    assert teacher is not None
    try:
        service.swap(db, w.timetable, teacher, c, user, body.entry_a_id, body.entry_b_id)
    except SwapError as e:
        db.rollback()
        raise _error(e) from e
    db.commit()
    return my_class_timetable(class_id, semester_id, db, user)
