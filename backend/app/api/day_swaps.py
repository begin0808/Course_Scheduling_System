"""上課日對調(v1.7.10):兩天整天、上午或下午對調課表;全校、年級或指定班級。

RBAC:看,所有登入的人(老師在課表查詢也會看到對調);設定,教學組長與教務主任。
"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import get_active_user, require_roles
from app.core.db import get_db
from app.models.audit import AuditLog
from app.models.basedata import ClassUnit
from app.models.day_swap import DayPart, DaySwap
from app.models.period import Period
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.day_swap import DaySwapCheck, DaySwapIn, DaySwapOut, DaySwapSaved
from app.services import day_swaps as service
from app.services import period_tables as pt_service
from app.services import suspensions as suspension_service
from app.services.availability import published_timetable

router = APIRouter(tags=["day-swaps"])

registrar = require_roles(Role.scheduler, Role.director)


def _classes(db: Session, semester_id: int) -> list[ClassUnit]:
    return list(db.scalars(
        select(ClassUnit).where(ClassUnit.semester_id == semester_id)
        .order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)))


def _out(s: DaySwap, all_classes: list[ClassUnit]) -> DaySwapOut:
    return DaySwapOut(
        id=s.id, date_a=s.date_a, date_b=s.date_b, part=s.part, whole_school=s.whole_school,
        class_ids=[c.id for c in s.classes], reason=s.reason,
        target_text=suspension_service.target_text(s, all_classes),
        part_text=service.part_text(s), text=service.describe(s),
        created_by_name=s.created_by_name,
    )


def _school_day(db: Session, classes: list[ClassUnit], day: date) -> bool:
    """那一天至少有一班的節次表有那個星期(週末、沒有課的日子不能對調)。"""
    tables = {t.id for c in classes if (t := pt_service.resolve_period_table(db, c)) is not None}
    if not tables:
        return day.isoweekday() <= 5
    hit = db.scalar(select(Period.id).where(
        Period.period_table_id.in_(tables), Period.weekday == day.isoweekday()).limit(1))
    return hit is not None


def _apply(db: Session, s: DaySwap, body: DaySwapIn, semester: Semester) -> None:
    """檢查並寫入(不 flush);不合法時丟 400。"""
    a, b = sorted((body.date_a, body.date_b))
    if a == b:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "請選兩個不同的日期")
    if ((semester.start_date and a < semester.start_date)
            or (semester.end_date and b > semester.end_date)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "對調的日期要在學期期間內")
    classes: list[ClassUnit] = []
    if not body.whole_school:
        ids = set(body.class_ids)
        if not ids:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "請選擇對調的年級或班級")
        classes = list(db.scalars(
            select(ClassUnit).where(ClassUnit.id.in_(ids), ClassUnit.semester_id == semester.id)))
        if len(classes) != len(ids):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "班級清單含無效或跨學期的班級")
    scope = classes or _classes(db, semester.id)
    for d in (a, b):
        if not _school_day(db, scope, d):
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"{service.day_text(d)} 不是上課日,不能對調")
    # 同一天、同一班、同一個時段只能有一筆對調(不然分不清上的是哪一天的課)
    mine = {c.id for c in classes}
    for other in db.scalars(select(DaySwap).where(
            DaySwap.semester_id == semester.id, DaySwap.id != (s.id or 0))):
        if not ({other.date_a, other.date_b} & {a, b}):
            continue
        if not (body.whole_school or other.whole_school or mine & {c.id for c in other.classes}):
            continue
        parts = {body.part.value, other.part}
        if DayPart.all_day.value not in parts and len(parts) == 2:
            continue            # 一筆上午、一筆下午,不衝突
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"和「{service.describe(other)}」重疊了,請先修改或刪除那一筆")
    s.date_a, s.date_b = a, b
    s.part = body.part.value
    s.whole_school = body.whole_school
    s.classes = classes
    s.reason = body.reason.strip()


def _check(db: Session, s: DaySwap) -> DaySwapCheck:
    tt = published_timetable(db, s.semester_id)
    return DaySwapCheck(
        problems=[p.text for p in service.problems(db, s, tt.id if tt else None)],
        conflicts=service.conflicts(db, s),
        published=tt is not None,
    )


def _saved(db: Session, s: DaySwap, user: User, action: str) -> DaySwapSaved:
    item = _out(s, _classes(db, s.semester_id))
    db.add(AuditLog(
        user_id=user.id, username=user.username, action=action,
        target_type="day_swap", target_id=s.id,
        detail=f"{item.text} {item.target_text} {s.reason}"[:500],
    ))
    check = _check(db, s)
    db.commit()
    return DaySwapSaved(item=item, **check.model_dump())


def _semester(db: Session, semester_id: int) -> Semester:
    semester = db.get(Semester, semester_id)
    if semester is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return semester


@router.get("/day-swaps", response_model=list[DaySwapOut])
def list_day_swaps(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: User = Depends(get_active_user),
) -> list[DaySwapOut]:
    all_classes = _classes(db, semester_id)
    rows = db.scalars(
        select(DaySwap).where(DaySwap.semester_id == semester_id)
        .order_by(DaySwap.date_a, DaySwap.id))
    return [_out(s, all_classes) for s in rows]


@router.post("/day-swaps/check", response_model=DaySwapCheck)
def check_day_swap(
    body: DaySwapIn,
    semester_id: int = Query(...),
    swap_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _: User = Depends(registrar),
) -> DaySwapCheck:
    """存檔前先看:對調之後哪些老師不能來、哪些課沒地方上、那兩天已經登記的調代課。"""
    semester = _semester(db, semester_id)
    # 不存檔:用一筆沒加進資料庫的對調來算(編輯時帶 swap_id,重疊檢查才會略過自己)
    s = DaySwap(semester_id=semester_id, id=swap_id)
    with db.no_autoflush:
        _apply(db, s, body, semester)
        return _check(db, s)


@router.post("/day-swaps", response_model=DaySwapSaved, status_code=status.HTTP_201_CREATED)
def create_day_swap(
    body: DaySwapIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(registrar),
) -> DaySwapSaved:
    semester = _semester(db, semester_id)
    s = DaySwap(semester_id=semester_id, created_by_name=user.username)
    _apply(db, s, body, semester)
    db.add(s)
    db.flush()
    return _saved(db, s, user, "create_day_swap")


@router.put("/day-swaps/{swap_id}", response_model=DaySwapSaved)
def update_day_swap(
    swap_id: int,
    body: DaySwapIn,
    db: Session = Depends(get_db),
    user: User = Depends(registrar),
) -> DaySwapSaved:
    s = db.get(DaySwap, swap_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到這筆對調")
    _apply(db, s, body, _semester(db, s.semester_id))
    db.flush()
    return _saved(db, s, user, "update_day_swap")


@router.delete("/day-swaps/{swap_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_day_swap(
    swap_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(registrar),
) -> None:
    s = db.get(DaySwap, swap_id)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到這筆對調")
    db.add(AuditLog(
        user_id=user.id, username=user.username, action="delete_day_swap",
        target_type="day_swap", target_id=s.id,
        detail=f"{service.describe(s)} {s.reason}"[:500],
    ))
    db.delete(s)
    db.commit()
