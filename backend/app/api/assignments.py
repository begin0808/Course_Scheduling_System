"""配課 API:排課單位(跑班群組)、配課 CRUD、鐘點/負載統計。

權限:讀取 = 教學組長/教務主任;寫入 = 教學組長(admin 一律通過)。
所有資源以 semester_id 為範圍。
"""

from dataclasses import asdict
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import require_roles
from app.core.db import get_db
from app.models.assignment import (
    BUNDLE_UNIT_TYPES,
    AssignmentTeacher,
    BlockRule,
    CourseAssignment,
    SchedulingUnit,
    SchedulingUnitType,
)
from app.models.basedata import ClassUnit, Room, Subject, Teacher
from app.models.semester import Semester
from app.models.user import Role
from app.schemas.assignment import (
    AlternateIn,
    AssignmentIn,
    AssignmentOut,
    ClassLoad,
    ClearRoomTypeIn,
    ClearRoomTypeOut,
    GroupIn,
    OvertimeReportOut,
    SchedulingUnitOut,
    TeacherLoad,
)
from app.services import assignments as svc
from app.services import hr_export
from app.services import overtime as overtime_service

router = APIRouter(tags=["assignments"])

viewer = require_roles(Role.scheduler, Role.director)
editor = require_roles(Role.scheduler)


def _require_semester(db: Session, semester_id: int) -> Semester:
    semester = db.get(Semester, semester_id)
    if semester is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return semester


def _domain(exc: svc.DomainError) -> HTTPException:
    return HTTPException(exc.status_code, exc.message)


# ── 跑班群組 ──────────────────────────
@router.get("/scheduling-units", response_model=list[SchedulingUnitOut])
def list_groups(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    """列出跑班群組(single 單班單位為內部用,不在此列出)。"""
    units = db.scalars(
        select(SchedulingUnit).where(
            SchedulingUnit.semester_id == semester_id,
            SchedulingUnit.unit_type == SchedulingUnitType.group.value,
        ).order_by(SchedulingUnit.name)
    ).all()
    return [svc.serialize_unit(u) for u in units]


@router.post(
    "/scheduling-units", response_model=SchedulingUnitOut, status_code=status.HTTP_201_CREATED
)
def create_group(
    body: GroupIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(editor),
):
    _require_semester(db, semester_id)
    try:
        unit = svc.create_group(db, semester_id, body.name, body.class_ids)
    except svc.DomainError as e:
        raise _domain(e) from e
    db.commit()
    db.refresh(unit)
    return svc.serialize_unit(unit)


@router.delete("/scheduling-units/{unit_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_group(
    unit_id: int, db: Session = Depends(get_db), _: object = Depends(editor)
) -> None:
    """刪除跑班群組或單雙週組(連同組內的配課)。"""
    unit = db.get(SchedulingUnit, unit_id)
    if unit is None or unit.unit_type not in BUNDLE_UNIT_TYPES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到跑班群組或單雙週組")
    db.delete(unit)  # 級聯刪除其配課
    db.commit()


# ── 單雙週組(v1.3.0)────────────────────
@router.get("/alternate-units", response_model=list[SchedulingUnitOut])
def list_alternates(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    units = db.scalars(
        select(SchedulingUnit).where(
            SchedulingUnit.semester_id == semester_id,
            SchedulingUnit.unit_type == SchedulingUnitType.alternate.value,
        ).order_by(SchedulingUnit.name)
    ).all()
    return [svc.serialize_unit(u) for u in units]


@router.post(
    "/alternate-units", response_model=SchedulingUnitOut, status_code=status.HTTP_201_CREATED
)
def create_alternate(
    body: AlternateIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(editor),
):
    """建立單雙週組:一個班,之後在組裡配單週、雙週各一筆課。"""
    _require_semester(db, semester_id)
    try:
        unit = svc.create_alternate(db, semester_id, body.class_id, body.name)
    except svc.DomainError as e:
        raise _domain(e) from e
    db.commit()
    db.refresh(unit)
    return svc.serialize_unit(unit)


# ── 統計(需在 /assignments/{id} 之前註冊)────
@router.get("/assignments/teacher-load", response_model=list[TeacherLoad])
def teacher_load(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    return svc.teacher_loads(db, semester_id)


def _graduating(values: list[str] | None) -> list[str] | None:
    """沒帶參數 = 用預設(各學制最高年級);帶空字串 = 不選任何年級。"""
    if values is None:
        return None
    return [v for v in values if v]


@router.get("/assignments/overtime", response_model=OvertimeReportOut)
def overtime(
    semester_id: int = Query(...),
    graduating: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    """超鐘點明細:年級由高到低、同一班先標滿;並試算選定年級畢業後每週還剩幾節。"""
    _require_semester(db, semester_id)
    return asdict(overtime_service.overtime_report(db, semester_id, _graduating(graduating)))


@router.get("/assignments/overtime/export")
def export_overtime(
    semester_id: int = Query(...),
    graduating: list[str] | None = Query(default=None),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
) -> Response:
    semester = _require_semester(db, semester_id)
    report = overtime_service.overtime_report(db, semester_id, _graduating(graduating))
    filename = quote(f"超鐘點明細-{semester.label}.xlsx")
    return Response(
        content=overtime_service.build_workbook(report),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition":
                f"attachment; filename=\"overtime.xlsx\"; filename*=UTF-8''{filename}",
        },
    )


@router.get("/assignments/hr-export")
def export_hr_assignments(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
) -> Response:
    """國教署人資網的配課表(v1.9.13):欄位和官方範例檔一樣,另附「請確認」頁。"""
    semester = _require_semester(db, semester_id)
    content = hr_export.build_workbook(hr_export.build_export(db, semester_id))
    filename = quote(f"人資網配課表-{semester.label}.xlsx")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition":
                f"attachment; filename=\"hr-assignments.xlsx\"; filename*=UTF-8''{filename}",
        },
    )


@router.get("/assignments/class-load", response_model=list[ClassLoad])
def class_load(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    return svc.class_loads(db, semester_id)


# ── 配課 CRUD ─────────────────────────
@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(viewer),
):
    items = db.scalars(
        select(CourseAssignment).where(CourseAssignment.semester_id == semester_id)
        .order_by(CourseAssignment.id)
    ).all()
    return [svc.serialize_assignment(a) for a in items]


def _resolve_unit(db: Session, semester_id: int, body: AssignmentIn) -> SchedulingUnit:
    if body.class_id is not None:
        cu = db.get(ClassUnit, body.class_id)
        if cu is None or cu.semester_id != semester_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "班級無效或不屬於本學期")
        return svc.get_or_create_single_unit(db, cu)
    unit = db.get(SchedulingUnit, body.scheduling_unit_id or -1)
    if unit is None or unit.semester_id != semester_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "排課單位無效或不屬於本學期")
    return unit


def _validate_refs(db: Session, semester_id: int, body: AssignmentIn) -> None:
    subject = db.get(Subject, body.subject_id)
    if subject is None or subject.semester_id != semester_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "科目無效或不屬於本學期")
    if body.room_id is not None:
        room = db.get(Room, body.room_id)
        if room is None or room.semester_id != semester_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "場地無效或不屬於本學期")
    teacher_ids = [t.teacher_id for t in body.teachers]
    found = db.scalars(
        select(Teacher.id).where(
            Teacher.id.in_(teacher_ids), Teacher.semester_id == semester_id
        )
    ).all()
    if set(found) != set(teacher_ids):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "教師清單含無效或跨學期的教師")


def _check_week(db: Session, unit: SchedulingUnit, body: AssignmentIn, assignment_id: int | None):
    try:
        svc.check_week_parity(db, unit, body.week_parity, assignment_id)
    except svc.DomainError as e:
        raise _domain(e) from e


def _apply(db: Session, assignment: CourseAssignment, body: AssignmentIn) -> None:
    assignment.subject_id = body.subject_id
    assignment.week_parity = body.week_parity
    assignment.periods_per_week = body.periods_per_week
    assignment.required_room_type = (
        body.required_room_type.value if body.required_room_type else None
    )
    assignment.room_id = body.room_id
    assignment.lock_room = body.lock_room
    assignment.teachers.clear()
    assignment.block_rules.clear()
    db.flush()
    for t in body.teachers:
        assignment.teachers.append(
            AssignmentTeacher(teacher_id=t.teacher_id, is_lead=t.is_lead)
        )
    for b in body.block_rules:
        assignment.block_rules.append(
            BlockRule(block_size=b.block_size, count_per_week=b.count_per_week)
        )


def _check_overtime(db: Session, semester_id: int, body: AssignmentIn) -> None:
    """超鐘點上限檢核。只看這次配到的教師——被移除的教師節數只會變少,不可能新違規。

    必須在 commit 之前呼叫,且要先 flush,統計才看得到這筆尚未提交的配課。
    """
    db.flush()
    try:
        svc.assert_within_overtime_limit(
            db, semester_id, {t.teacher_id for t in body.teachers}
        )
    except svc.DomainError as exc:
        db.rollback()
        raise _domain(exc) from exc


@router.post("/assignments", response_model=AssignmentOut, status_code=status.HTTP_201_CREATED)
def create_assignment(
    body: AssignmentIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(editor),
):
    _require_semester(db, semester_id)
    _validate_refs(db, semester_id, body)
    unit = _resolve_unit(db, semester_id, body)
    _check_week(db, unit, body, None)
    assignment = CourseAssignment(
        semester_id=semester_id, scheduling_unit_id=unit.id, subject_id=body.subject_id,
        periods_per_week=body.periods_per_week,
    )
    db.add(assignment)
    db.flush()
    _apply(db, assignment, body)
    _check_overtime(db, semester_id, body)
    db.commit()
    db.refresh(assignment)
    return svc.serialize_assignment(assignment)


@router.post("/assignments/clear-room-type", response_model=ClearRoomTypeOut)
def clear_room_type(
    body: ClearRoomTypeIn,
    semester_id: int = Query(...),
    db: Session = Depends(get_db),
    _: object = Depends(editor),
):
    """清掉選到的配課的場地類型(v1.9.20):自動排課就不會再替它們挑教室。

    只動場地類型,已指定的場地不變;已經排好的課表也不變,要重新自動排課才會更新。
    """
    _require_semester(db, semester_id)
    items = db.scalars(
        select(CourseAssignment).where(
            CourseAssignment.semester_id == semester_id,
            CourseAssignment.id.in_(body.assignment_ids),
            CourseAssignment.required_room_type.is_not(None),
        )
    ).all()
    for a in items:
        a.required_room_type = None
    db.commit()
    return ClearRoomTypeOut(cleared=len(items))


@router.get("/assignments/{assignment_id}", response_model=AssignmentOut)
def get_assignment(
    assignment_id: int, db: Session = Depends(get_db), _: object = Depends(viewer)
):
    a = db.get(CourseAssignment, assignment_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到配課")
    return svc.serialize_assignment(a)


@router.patch("/assignments/{assignment_id}", response_model=AssignmentOut)
def update_assignment(
    assignment_id: int,
    body: AssignmentIn,
    db: Session = Depends(get_db),
    _: object = Depends(editor),
):
    a = db.get(CourseAssignment, assignment_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到配課")
    _validate_refs(db, a.semester_id, body)
    unit = _resolve_unit(db, a.semester_id, body)
    _check_week(db, unit, body, a.id)
    a.scheduling_unit_id = unit.id
    _apply(db, a, body)
    _check_overtime(db, a.semester_id, body)
    db.commit()
    db.refresh(a)
    return svc.serialize_assignment(a)


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_assignment(
    assignment_id: int, db: Session = Depends(get_db), _: object = Depends(editor)
) -> None:
    a = db.get(CourseAssignment, assignment_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到配課")
    db.delete(a)
    db.commit()
