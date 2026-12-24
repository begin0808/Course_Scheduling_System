"""匯入已排好的課表(v1.9.12):學期中才導入的學校,把原本的課表整理成一節一列匯入。

欄位:班級、星期、節次、科目、教師(多位以、分隔,第一位為主教)、場地(選填)。

規則:
- 班級、科目、教師、場地要和系統裡的名稱一樣;節次可以填「第幾節」的數字(早自習、午休不算),
  或節次表上的名稱(第一節、早自習)。名稱或格式有錯的列一次全部列出,資料庫不寫入(和其他匯入一樣)。
- 配課從課表自動產生:同一班、同科目、同一組老師算一筆,節數就是出現幾次。已經有一樣的單班配課
  就沿用,節數不夠才補到課表上的節數。
- 匯成一份新的草稿,排進去的課全部鎖定(這就是學校現在在上的課表,自動排課不能動它)。
- 同一班同一節有兩筆以上(跑班、分組、單雙週),只靠這幾欄分不出是哪一種,先略過並列出來,
  請組長建好跑班群組或單雙週組後在工作台補排。
- 同一位老師(或同一間場地)同一時段排了兩個班,後面那一節不排、列出來;配課照算,
  工作台右側會出現一節還沒排的課,組長自己判斷(合班上課要建跑班群組)。
- 只擋「不可能同時發生」的衝突;每日節數上限、不可排時段這類規則不擋,
  匯入的是學校已經在上的課表。
"""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assignment import (
    AssignmentTeacher,
    CourseAssignment,
    SchedulingUnit,
    SchedulingUnitMember,
    SchedulingUnitType,
)
from app.models.basedata import ClassUnit, Room, Subject, Teacher
from app.models.period import Period, PeriodTable, PeriodType
from app.models.timetable import ScheduleEntry, Timetable
from app.services import period_tables as pt_service
from app.services.assignments import (
    DomainError,
    assert_within_overtime_limit,
    get_or_create_single_unit,
)
from app.services.importer import ImportResult, _cell, _data_rows
from app.solver.problem import Slot, slots_overlap

DRAFT_NAME = "匯入課表"
MAX_NOTES = 40  # 略過的節次太多時只列前面幾筆,其餘合計一句

WEEKDAY_CN = "一二三四五六日"
_WEEKDAY_PREFIX = ("星期", "禮拜", "週", "周")
_CN_NUM = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
           "十一", "十二", "十三", "十四", "十五"]


def wd_text(wd: int) -> str:
    return f"週{WEEKDAY_CN[wd - 1]}"


def parse_weekday(value: str) -> int | None:
    """「一」「週一」「星期一」「1」都當週一;7、日也接受,之後由節次表判斷有沒有這一天。"""
    text = value.strip()
    for p in _WEEKDAY_PREFIX:
        if text.startswith(p):
            text = text[len(p):]
            break
    if text in WEEKDAY_CN:
        return WEEKDAY_CN.index(text) + 1
    if text == "天":
        return 7
    try:
        n = int(float(text))
    except ValueError:
        return None
    return n if 1 <= n <= 7 else None


@dataclass
class _TableInfo:
    table: PeriodTable
    cells: dict[tuple[int, int], Period]
    by_name: dict[str, int]          # 節次名稱 → period_no(名稱整列共用)
    class_rows: list[int]            # 有一般課的列,依序;「第 N 節」就是第 N 個

    def resolve(self, value: str) -> int | None:
        text = value.strip()
        if text in self.by_name:
            return self.by_name[text]
        m = re.fullmatch(r"第?\s*(\d+)\s*節?", text)
        if m is None:
            try:
                n = int(float(text))       # Excel 把 1 讀成 1.0
            except ValueError:
                return None
        else:
            n = int(m.group(1))
        for name in (f"第{n}節", f"第{_CN_NUM[n]}節" if n < len(_CN_NUM) else None):
            if name and name in self.by_name:
                return self.by_name[name]
        if 1 <= n <= len(self.class_rows):
            return self.class_rows[n - 1]
        return None


def _table_info(db: Session, table: PeriodTable) -> _TableInfo:
    periods = list(db.scalars(
        select(Period).where(Period.period_table_id == table.id)
        .order_by(Period.period_no, Period.weekday)
    ))
    cells = {(p.weekday, p.period_no): p for p in periods}
    by_name: dict[str, int] = {}
    for p in periods:
        by_name.setdefault(p.name.strip(), p.period_no)
    class_rows = sorted({p.period_no for p in periods if p.type == PeriodType.regular.value})
    return _TableInfo(table, cells, by_name, class_rows)


def _minutes(t: time | None) -> int | None:
    return None if t is None else t.hour * 60 + t.minute


@dataclass
class _Row:
    idx: int
    cu: ClassUnit
    table_id: int
    period: Period
    subject: Subject
    teachers: tuple[Teacher, ...]
    room: Room | None

    @property
    def cell_key(self) -> tuple[int, int, int]:
        return (self.cu.id, self.period.weekday, self.period.period_no)

    @property
    def assign_key(self) -> tuple[int, int, tuple[int, ...]]:
        return (self.cu.id, self.subject.id, tuple(t.id for t in self.teachers))

    @property
    def where(self) -> str:
        return f"{self.cu.name} {wd_text(self.period.weekday)}{self.period.name}"

    def slot(self) -> Slot:
        p = self.period
        return Slot(p.weekday, p.period_no, p.name, _minutes(p.start_time), _minutes(p.end_time))


def _by_name(db: Session, model: Any, semester_id: int) -> dict[str, Any]:
    objs = db.scalars(select(model).where(model.semester_id == semester_id))
    return {o.name.strip(): o for o in objs}


def _parse_rows(db: Session, semester_id: int, file_bytes: bytes,
                result: ImportResult) -> list[_Row]:
    classes = _by_name(db, ClassUnit, semester_id)
    subjects = _by_name(db, Subject, semester_id)
    teachers = _by_name(db, Teacher, semester_id)
    rooms = _by_name(db, Room, semester_id)
    infos: dict[int, _TableInfo] = {}
    rows: list[_Row] = []
    for idx, row in _data_rows(file_bytes, "timetable", result):
        class_name, wd_raw, pno_raw = _cell(row, 0), _cell(row, 1), _cell(row, 2)
        subj_name, teacher_field, room_name = _cell(row, 3), _cell(row, 4), _cell(row, 5)
        if not (class_name and wd_raw and pno_raw and subj_name and teacher_field):
            result.errors.append(f"第 {idx} 列:班級、星期、節次、科目、教師都要填")
            continue
        cu = classes.get(class_name)
        if cu is None:
            result.errors.append(f"第 {idx} 列:班級「{class_name}」不存在")
            continue
        subject = subjects.get(subj_name)
        if subject is None:
            result.errors.append(f"第 {idx} 列:科目「{subj_name}」不存在")
            continue
        names = [s.strip() for s in teacher_field.replace(",", "、").replace(",", "、").split("、")
                 if s.strip()]
        missing = [n for n in names if n not in teachers]
        if missing:
            result.errors.append(f"第 {idx} 列:教師「{missing[0]}」不存在")
            continue
        if len(set(names)) != len(names):
            result.errors.append(f"第 {idx} 列:教師「{teacher_field}」有重複的名字")
            continue
        room = None
        if room_name:
            room = rooms.get(room_name)
            if room is None:
                result.errors.append(f"第 {idx} 列:場地「{room_name}」不存在")
                continue
        wd = parse_weekday(wd_raw)
        if wd is None:
            result.errors.append(f"第 {idx} 列:星期「{wd_raw}」看不懂,請填一～六或 1～6")
            continue
        table = pt_service.resolve_period_table(db, cu)
        if table is None:
            result.errors.append(f"第 {idx} 列:{cu.name} 沒有節次表,請先建立節次表")
            continue
        info = infos.get(table.id)
        if info is None:
            info = infos[table.id] = _table_info(db, table)
        pno = info.resolve(pno_raw)
        if pno is None:
            result.errors.append(
                f"第 {idx} 列:節次「{pno_raw}」在「{table.name}」找不到"
                "(填第幾節的數字,或節次表上的名稱)")
            continue
        period = info.cells.get((wd, pno))
        if period is None:
            result.errors.append(f"第 {idx} 列:「{table.name}」沒有{wd_text(wd)}")
            continue
        if period.type != PeriodType.regular.value:
            result.errors.append(
                f"第 {idx} 列:{cu.name} {wd_text(wd)}{period.name}在節次表上不是一般課,不能排課")
            continue
        rows.append(_Row(idx, cu, table.id, period, subject,
                         tuple(teachers[n] for n in names), room))
    return rows


def _existing_assignments(db: Session, semester_id: int) -> dict[tuple, CourseAssignment]:
    """既有的單班配課,依(班級, 科目, 老師組合)找;老師順序不同也算同一筆。"""
    out: dict[tuple, CourseAssignment] = {}
    q = (
        select(CourseAssignment, SchedulingUnitMember.class_unit_id)
        .join(SchedulingUnit, SchedulingUnit.id == CourseAssignment.scheduling_unit_id)
        .join(SchedulingUnitMember, SchedulingUnitMember.scheduling_unit_id == SchedulingUnit.id)
        .where(
            CourseAssignment.semester_id == semester_id,
            SchedulingUnit.unit_type == SchedulingUnitType.single.value,
            CourseAssignment.week_parity.is_(None),
        )
        .order_by(CourseAssignment.id)
    )
    for a, class_id in db.execute(q):
        key = (class_id, a.subject_id, frozenset(t.teacher_id for t in a.teachers))
        out.setdefault(key, a)
    return out


def _draft_name(db: Session, semester_id: int) -> str:
    taken = set(db.scalars(select(Timetable.name).where(Timetable.semester_id == semester_id)))
    if DRAFT_NAME not in taken:
        return DRAFT_NAME
    n = 2
    while f"{DRAFT_NAME} {n}" in taken:
        n += 1
    return f"{DRAFT_NAME} {n}"


def import_timetable(db: Session, semester_id: int, file_bytes: bytes) -> ImportResult:
    result = ImportResult()
    rows = _parse_rows(db, semester_id, file_bytes, result)
    if result.errors:
        return result
    if not rows:
        result.errors.append("檔案裡沒有課表資料(請從第 4 列開始填)")
        return result

    skipped: list[str] = []

    # 完全一樣的列(同一班同一節、同科目同老師)只算一次
    seen: dict[tuple, _Row] = {}
    unique: list[_Row] = []
    for r in rows:
        dup = (r.cell_key, r.assign_key)
        if dup in seen:
            skipped.append(f"第 {r.idx} 列和第 {seen[dup].idx} 列重複,只算一次。")
            continue
        seen[dup] = r
        unique.append(r)

    # 同一班同一節有兩筆以上:跑班、分組或單雙週,先略過
    per_cell = Counter(r.cell_key for r in unique)
    multi = [r for r in unique if per_cell[r.cell_key] > 1]
    noted: set[tuple] = set()
    for r in multi:
        if r.cell_key in noted:
            continue
        noted.add(r.cell_key)
        subs = "、".join(x.subject.name for x in multi if x.cell_key == r.cell_key)
        skipped.append(
            f"{r.where}有 {per_cell[r.cell_key]} 筆課({subs}),可能是跑班、分組或單雙週的課,"
            "先略過,請建好跑班群組或單雙週組後在排課工作台補排。")
    rows = [r for r in unique if per_cell[r.cell_key] == 1]
    if not rows:
        result.errors.append("每一節都有兩筆以上的課,沒有可以匯入的節次")
        result.notes.extend(skipped[:MAX_NOTES])
        return result

    # 配課:同一班、同科目、同一組老師算一筆
    existing = _existing_assignments(db, semester_id)
    counts = Counter(r.assign_key for r in rows)
    assignment_for: dict[tuple, CourseAssignment] = {}
    created = reused = 0
    raised: list[str] = []
    first_row: dict[tuple, _Row] = {}
    for r in rows:
        first_row.setdefault(r.assign_key, r)
    for key, n in counts.items():
        r = first_row[key]
        found = existing.get((r.cu.id, r.subject.id, frozenset(key[2])))
        if found is not None:
            reused += 1
            if found.periods_per_week < n:
                raised.append(
                    f"{r.cu.name}「{r.subject.name}」的配課原本每週 {found.periods_per_week} 節,"
                    f"課表上有 {n} 節,已改成 {n} 節。")
                found.periods_per_week = n
            assignment_for[key] = found
            continue
        unit = get_or_create_single_unit(db, r.cu)
        a = CourseAssignment(semester_id=semester_id, scheduling_unit_id=unit.id,
                             subject_id=r.subject.id, periods_per_week=n)
        db.add(a)
        db.flush()
        for i, t in enumerate(r.teachers):
            a.teachers.append(AssignmentTeacher(teacher_id=t.id, is_lead=(i == 0)))
        assignment_for[key] = a
        created += 1
    db.flush()
    touched = {t.id for r in rows for t in r.teachers}
    try:
        assert_within_overtime_limit(db, semester_id, touched)
    except DomainError as exc:
        db.rollback()
        result.errors.append(exc.message)
        return result

    # 排進一份新的草稿;老師或場地同一時段已經有課的那一節不排
    name = _draft_name(db, semester_id)
    tt = Timetable(semester_id=semester_id, name=name)
    db.add(tt)
    db.flush()
    teacher_busy: dict[int, list[_Row]] = {}
    room_busy: dict[int, list[_Row]] = {}

    def clash(busy: list[_Row], r: _Row) -> _Row | None:
        for other in busy:
            if slots_overlap(other.slot(), r.slot(), same_table=other.table_id == r.table_id):
                return other
        return None

    placed = 0
    for r in rows:
        hit = None
        for t in r.teachers:
            other = clash(teacher_busy.get(t.id, []), r)
            if other is not None:
                hit = f"{t.name}老師同一時段已經在 {other.cu.name} 上課(第 {other.idx} 列)"
                break
        if hit is None and r.room is not None:
            other = clash(room_busy.get(r.room.id, []), r)
            if other is not None:
                hit = f"{r.room.name}同一時段已經有 {other.cu.name} 在用(第 {other.idx} 列)"
        if hit is not None:
            skipped.append(f"第 {r.idx} 列 {r.where}「{r.subject.name}」沒排進去:{hit}。")
            continue
        for t in r.teachers:
            teacher_busy.setdefault(t.id, []).append(r)
        if r.room is not None:
            room_busy.setdefault(r.room.id, []).append(r)
        db.add(ScheduleEntry(
            timetable_id=tt.id, course_assignment_id=assignment_for[r.assign_key].id,
            weekday=r.period.weekday, period_no=r.period.period_no, span=1, locked=True,
            room_id=r.room.id if r.room else None,
        ))
        placed += 1
    db.commit()

    result.imported = placed
    summary = f"已建立草稿「{name}」,排入 {placed} 節(全部鎖定);新增配課 {created} 筆"
    if reused:
        summary += f",沿用既有配課 {reused} 筆"
    result.notes.append(summary + "。請到「排課工作台」選這份草稿檢查,沒問題再發布。")
    result.notes.extend(raised)
    if len(skipped) > MAX_NOTES:
        rest = len(skipped) - MAX_NOTES
        skipped = skipped[:MAX_NOTES] + [f"……還有 {rest} 筆沒列出。"]
    result.notes.extend(skipped)
    return result
