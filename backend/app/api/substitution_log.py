"""今日調代課看板與調代課日誌(M4-4)。

看板/日誌是行政的當日排課與歷史查詢工具,限教學組長/教務主任。
"""

from dataclasses import asdict
from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.homeroom_covers import cover_log_out
from app.core.auth import require_roles
from app.core.clock import school_now
from app.core.db import get_db
from app.models.semester import Semester
from app.models.user import Role, User
from app.schemas.substitution_log import (
    DailyBoardOut,
    FreeReportOut,
    LiveOverviewOut,
    LogEntryOut,
    PatrolSheetsOut,
    TeacherWeekSheetsOut,
)
from app.services import (
    free_teachers,
    live_overview,
    patrol_sheets,
    patrol_xlsx,
    teacher_week_sheets,
    teacher_week_xlsx,
)
from app.services import homeroom_covers as cover_service
from app.services import settings as app_settings
from app.services import substitution_log as log_service

router = APIRouter(tags=["substitution-log"])

viewer = require_roles(Role.scheduler, Role.director)


def _entry_out(e: log_service.LogEntry) -> LogEntryOut:
    return LogEntryOut(**{f: getattr(e, f) for f in LogEntryOut.model_fields})


def _get_semester(db: Session, semester_id: int) -> Semester:
    sem = db.get(Semester, semester_id)
    if sem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "找不到學期")
    return sem


@router.get("/daily-board", response_model=DailyBoardOut)
def daily_board(
    semester_id: int = Query(...),
    on: date | None = Query(default=None, description="看板日期,預設為學校時區的今天"),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """某一天全校的調代課異動(預設今天);無異動則 entries 為空。"""
    sem = _get_semester(db, semester_id)
    day = on or log_service.school_today()
    entries = log_service.daily_board(db, semester_id, day)
    return DailyBoardOut(
        date=day,
        weekday=day.isoweekday(),
        school_name=app_settings.school_name(db),
        semester_label=sem.label,
        entries=[_entry_out(e) for e in entries],
        homeroom_covers=[
            cover_log_out(c) for c in sorted(
                cover_service.query(db, semester_id, date_from=day, date_to=day),
                key=lambda c: c.class_name)
        ],
    )


@router.get("/live-overview", response_model=LiveOverviewOut)
def get_live_overview(
    semester_id: int = Query(...),
    at: datetime | None = Query(
        default=None, description="指定時刻(學校時區,供測試與預覽);預設為現在"),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """儀表板即時概況:現在這一節各班實際在上什麼課、誰在上(已套用當天的調代課)。

    下課、早自習、午休時列出下一節;上學前、放學後、沒有課的日子只回一行說明。
    """
    _get_semester(db, semester_id)
    now = school_now() if at is None else at
    if now.tzinfo is not None:
        now = now.astimezone(school_now().tzinfo).replace(tzinfo=None)
    return LiveOverviewOut.model_validate(asdict(live_overview.build(db, semester_id, now)))


@router.get("/free-teachers", response_model=FreeReportOut)
def get_free_teachers(
    semester_id: int = Query(...),
    on_date: date = Query(..., alias="date"),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """空堂查詢(v1.9.21):這一天每一節有哪些老師有空,沒空的寫明原因。不必先有假單。"""
    semester = _get_semester(db, semester_id)
    return FreeReportOut.model_validate(asdict(free_teachers.build(db, semester, on_date)))


@router.get("/patrol-sheets", response_model=PatrolSheetsOut)
def get_patrol_sheets(
    semester_id: int = Query(...),
    date_from: date | None = Query(default=None, description="預設為學校時區的今天"),
    date_to: date | None = Query(default=None, description="預設同 date_from(只印一天)"),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """巡堂表的列印資料:已發布課表疊上當天的調代課,一天分上午/下午各一張。"""
    _get_semester(db, semester_id)
    start = date_from or log_service.school_today()
    try:
        sheets = patrol_sheets.build(db, semester_id, start, date_to or start)
    except patrol_sheets.PatrolError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return PatrolSheetsOut.model_validate(asdict(sheets))


@router.get("/patrol-sheets.xlsx")
def export_patrol_sheets(
    semester_id: int = Query(...),
    date_from: date | None = Query(default=None, description="預設為學校時區的今天"),
    date_to: date | None = Query(default=None, description="預設同 date_from(只匯出一天)"),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> Response:
    """巡堂表的 Excel 版:內容與列印頁相同,給學校下載後自行增減欄位、填巡堂人員。"""
    _get_semester(db, semester_id)
    start = date_from or log_service.school_today()
    end = date_to or start
    try:
        sheets = patrol_sheets.build(db, semester_id, start, end)
    except patrol_sheets.PatrolError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    name = f"巡堂表_{start:%Y-%m-%d}" + (f"_{end:%m-%d}" if end != start else "")
    # 中文檔名以 RFC 5987 filename* 表達;filename 提供 ASCII 後備(與課表匯出一致)
    disposition = f"attachment; filename=\"patrol.xlsx\"; filename*=UTF-8''{quote(name)}.xlsx"
    return Response(
        content=patrol_xlsx.to_xlsx(sheets),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": disposition},
    )


def _teacher_week(db: Session, semester_id: int, on: date | None, weeks: int):
    _get_semester(db, semester_id)
    try:
        return teacher_week_sheets.build(
            db, semester_id, on or log_service.school_today(), weeks)
    except teacher_week_sheets.TeacherWeekError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.get("/teacher-week-sheets", response_model=TeacherWeekSheetsOut)
def get_teacher_week_sheets(
    semester_id: int = Query(...),
    date_from: date | None = Query(default=None, description="這一天所在的那一週;預設本週"),
    weeks: int = Query(default=1, ge=1, le=teacher_week_sheets.MAX_WEEKS),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """全校教師週總表(列印頁用):老師為欄、日期 × 節次為列,已套用調代課。"""
    sheets = _teacher_week(db, semester_id, date_from, weeks)
    return TeacherWeekSheetsOut.model_validate(asdict(sheets))


@router.get("/teacher-week-sheets.xlsx")
def export_teacher_week_sheets(
    semester_id: int = Query(...),
    date_from: date | None = Query(default=None, description="這一天所在的那一週;預設本週"),
    weeks: int = Query(default=1, ge=1, le=teacher_week_sheets.MAX_WEEKS),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
) -> Response:
    """全校教師週總表 Excel:一週一個分頁,學校可再自行修改後列印。"""
    sheets = _teacher_week(db, semester_id, date_from, weeks)
    monday = sheets.weeks[0].monday
    name = f"教師週總表_{monday:%Y-%m-%d}" + (f"_{weeks}週" if weeks > 1 else "")
    disposition = f"attachment; filename=\"teacher-week.xlsx\"; filename*=UTF-8''{quote(name)}.xlsx"
    return Response(
        content=teacher_week_xlsx.to_xlsx(sheets),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": disposition},
    )


@router.get("/substitution-log", response_model=list[LogEntryOut])
def substitution_log(
    semester_id: int = Query(...),
    teacher_id: int | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    leave_type: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(viewer),
):
    """調代課歷史查詢:依教師(缺課或代課)、日期區間、假別篩選。"""
    _get_semester(db, semester_id)
    entries = log_service.query(
        db, semester_id,
        date_from=date_from, date_to=date_to,
        teacher_id=teacher_id, leave_type=leave_type,
    )
    return [_entry_out(e) for e in entries]
