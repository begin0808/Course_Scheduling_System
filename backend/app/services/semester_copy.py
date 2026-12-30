"""開新學期:從既有學期複製資料。

依 FK 依賴逐層複製並建立 舊id→新id 對照,確保新學期資料完全獨立(見 D3 學期快照)。
可勾選複製項目;班級可選年級進位(超過該學制最高年級者視為畢業,不複製)。
同學年第 1 學期 → 第 2 學期(年級不進位)可以連配課與課表一起帶過去(v1.9.4):
上下學期的課表大多相同,組長只要改有變動的配課再微調。
換學年也可以(v1.9.17),一樣要年級不進位:班級當成固定的位置(今年的一年級配課給明年的
一年級用),學生換了、課程架構不變,只要改導師與異動的老師。
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assignment import (
    AssignmentTeacher,
    BlockRule,
    CourseAssignment,
    SchedulingUnit,
    SchedulingUnitMember,
)
from app.models.basedata import (
    ClassTrack,
    ClassUnit,
    Room,
    Subject,
    Teacher,
    TeacherTimeRule,
)
from app.models.constraint import ConstraintConfig
from app.models.period import Period, PeriodTable
from app.models.semester import Semester
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus

# 各學制最高年級(進位後超過即畢業)
TRACK_MAX_GRADE = {
    ClassTrack.elementary.value: 6,
    ClassTrack.junior_high.value: 3,
    ClassTrack.senior_high.value: 3,
    ClassTrack.comprehensive.value: 3,
    ClassTrack.vocational.value: 3,
}


@dataclass
class CopyOptions:
    period_tables: bool = True
    subjects: bool = True
    teachers: bool = True
    rooms: bool = True
    classes: bool = True
    grade_promotion: bool = True
    # 軟約束權重(constraint_configs)。不帶的話新學期會悄悄回到預設值,
    # 上學期調好的偏好設定就白調了(M6-4)。
    constraint_config: bool = True
    # 配課(含跑班群組、單雙週組、連堂)與已發布課表(複製成草稿),v1.9.4。
    # 只在年級不進位、且班級/科目/教師都有複製時才有意義,由 API 層先檢查。
    assignments: bool = False
    timetable: bool = False


def copy_semester(
    db: Session,
    source: Semester,
    academic_year: int,
    term: int,
    opts: CopyOptions,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> Semester:
    """複製 source 到新學期。呼叫端負責檢查目標學年學期未重複、並 commit。

    起訖日必須明確給:它不能沿用來源學期(那是上學期的日期),但少了它,請假展開、
    今日看板、代課的「已上過」判定全部失準——而且畫面上看不出哪裡不對(M6-4)。
    """
    new = Semester(
        academic_year=academic_year, term=term,
        start_date=start_date, end_date=end_date,
    )
    db.add(new)
    db.flush()

    if opts.constraint_config:
        for cc in db.scalars(
            select(ConstraintConfig).where(ConstraintConfig.semester_id == source.id)
        ):
            db.add(ConstraintConfig(semester_id=new.id, key=cc.key, value=cc.value))

    table_map: dict[int, int] = {}
    if opts.period_tables:
        for pt in source.period_tables:
            npt = PeriodTable(
                semester_id=new.id, name=pt.name,
                num_weekdays=pt.num_weekdays, is_default=pt.is_default,
            )
            for p in pt.periods:
                npt.periods.append(
                    Period(
                        weekday=p.weekday, period_no=p.period_no, name=p.name,
                        start_time=p.start_time, end_time=p.end_time, type=p.type,
                        label=p.label,
                    )
                )
            db.add(npt)
            db.flush()
            table_map[pt.id] = npt.id

    subject_map: dict[int, Subject] = {}  # 舊 subject id → 新 Subject
    if opts.subjects:
        for s in db.scalars(select(Subject).where(Subject.semester_id == source.id)):
            ns = Subject(
                semester_id=new.id, name=s.name, sort_order=s.sort_order, domain=s.domain,
                required_room_type=s.required_room_type, default_block_size=s.default_block_size,
                is_major=s.is_major,
                hr_category=s.hr_category, hr_domain=s.hr_domain,
                hr_subject=s.hr_subject, hr_sub_subject=s.hr_sub_subject,
            )
            db.add(ns)
            db.flush()
            subject_map[s.id] = ns

    teacher_map: dict[int, int] = {}
    if opts.teachers:
        for t in db.scalars(select(Teacher).where(Teacher.semester_id == source.id)):
            nt = Teacher(
                semester_id=new.id, name=t.name, sort_order=t.sort_order, id_last4=t.id_last4,
                base_periods=t.base_periods, admin_title=t.admin_title,
                admin_reduction=t.admin_reduction, is_external=t.is_external,
                is_active=t.is_active,
                # 帳號綁定與聯絡資訊跨學期延續(user_id 唯一性以 semester 為範圍,不衝突)
                email=t.email, phone=t.phone, line_id=t.line_id, user_id=t.user_id,
            )
            # 任教科目(僅在科目也複製時對應)
            nt.subjects = [subject_map[s.id] for s in t.subjects if s.id in subject_map]
            for r in t.time_rules:
                nt.time_rules.append(
                    TeacherTimeRule(weekday=r.weekday, period_no=r.period_no, rule_type=r.rule_type)
                )
            db.add(nt)
            db.flush()
            teacher_map[t.id] = nt.id

    room_map: dict[int, int] = {}
    if opts.rooms:
        for room in db.scalars(select(Room).where(Room.semester_id == source.id)):
            nr = Room(
                semester_id=new.id, name=room.name, sort_order=room.sort_order,
                room_type=room.room_type,
                capacity=room.capacity,
            )
            nr.subjects = [subject_map[s.id] for s in room.subjects if s.id in subject_map]
            db.add(nr)
            db.flush()
            room_map[room.id] = nr.id

    class_map: dict[int, int] = {}
    if opts.classes:
        for c in db.scalars(select(ClassUnit).where(ClassUnit.semester_id == source.id)):
            grade = c.grade
            if opts.grade_promotion:
                grade += 1
                if grade > TRACK_MAX_GRADE.get(c.track, 12):
                    continue  # 畢業年級,不複製
            nc = ClassUnit(
                semester_id=new.id, grade=grade, name=c.name, sort_order=c.sort_order,
                track=c.track,
                department=c.department, student_count=c.student_count,
                homeroom_teacher_id=teacher_map.get(c.homeroom_teacher_id or -1),
                period_table_id=table_map.get(c.period_table_id or -1),
            )
            db.add(nc)
            db.flush()
            class_map[c.id] = nc.id

    db.flush()
    if opts.assignments:
        assignment_map = _copy_assignments(
            db, source, new, class_map, subject_map, teacher_map, room_map
        )
        if opts.timetable:
            _copy_published_timetable(db, source, new, assignment_map, room_map)
        db.flush()
    return new


def _copy_assignments(
    db: Session,
    source: Semester,
    new: Semester,
    class_map: dict[int, int],
    subject_map: dict[int, Subject],
    teacher_map: dict[int, int],
    room_map: dict[int, int],
) -> dict[int, int]:
    """複製排課單位(單班、跑班群組、單雙週組)與其配課、授課教師、連堂規則。

    回傳 舊配課id → 新配課id,供複製課表格位用。班級或科目對不上的(理論上不會發生,
    呼叫端已要求年級不進位且班級、科目都複製)整筆略過,不讓半套資料進新學期。
    """
    assignment_map: dict[int, int] = {}
    units = db.scalars(
        select(SchedulingUnit)
        .where(SchedulingUnit.semester_id == source.id)
        .order_by(SchedulingUnit.id)
    )
    for unit in units:
        member_ids = [m.class_unit_id for m in unit.members]
        if not member_ids or any(cid not in class_map for cid in member_ids):
            continue
        nu = SchedulingUnit(semester_id=new.id, unit_type=unit.unit_type, name=unit.name)
        for cid in member_ids:
            nu.members.append(SchedulingUnitMember(class_unit_id=class_map[cid]))
        db.add(nu)
        db.flush()
        # 依 id 排序:跑班群組在課表格子裡照配課建立順序列出各組(v1.7.2),要保持一樣
        for a in sorted(unit.assignments, key=lambda x: x.id):
            if a.subject_id not in subject_map:
                continue
            room_id = room_map.get(a.room_id) if a.room_id is not None else None
            na = CourseAssignment(
                semester_id=new.id, scheduling_unit_id=nu.id,
                subject_id=subject_map[a.subject_id].id,
                periods_per_week=a.periods_per_week,
                required_room_type=a.required_room_type,
                room_id=room_id,
                lock_room=a.lock_room and room_id is not None,
                week_parity=a.week_parity,
            )
            for t in sorted(a.teachers, key=lambda x: x.id):
                if t.teacher_id in teacher_map:
                    na.teachers.append(
                        AssignmentTeacher(teacher_id=teacher_map[t.teacher_id], is_lead=t.is_lead)
                    )
            for b in a.block_rules:
                na.block_rules.append(
                    BlockRule(block_size=b.block_size, count_per_week=b.count_per_week)
                )
            db.add(na)
            db.flush()
            assignment_map[a.id] = na.id
    return assignment_map


def _copy_published_timetable(
    db: Session,
    source: Semester,
    new: Semester,
    assignment_map: dict[int, int],
    room_map: dict[int, int],
) -> None:
    """把來源學期已發布的課表複製成新學期的一份草稿(沒有已發布的就不複製)。

    複製成草稿而不是直接發布:下學期多少有配課變動,組長改完、檢查過再自己發布。
    鎖定狀態一起帶過去(組長鎖的多半是固定時段,下學期一樣)。
    """
    published = db.scalar(
        select(Timetable).where(
            Timetable.semester_id == source.id,
            Timetable.status == TimetableStatus.published.value,
        )
    )
    if published is None:
        return
    # 換學年時寫出學年度,不然「第1學期課表」看起來像是新學年自己的
    year = "" if source.academic_year == new.academic_year else f"{source.academic_year}學年度"
    tt = Timetable(
        semester_id=new.id, name=f"{year}第{source.term}學期課表",
        status=TimetableStatus.draft.value,
    )
    db.add(tt)
    db.flush()
    entries = db.scalars(
        select(ScheduleEntry)
        .where(ScheduleEntry.timetable_id == published.id)
        .order_by(ScheduleEntry.id)
    )
    for e in entries:
        if e.course_assignment_id not in assignment_map:
            continue
        db.add(
            ScheduleEntry(
                timetable_id=tt.id,
                course_assignment_id=assignment_map[e.course_assignment_id],
                weekday=e.weekday, period_no=e.period_no, span=e.span, locked=e.locked,
                room_id=room_map.get(e.room_id) if e.room_id is not None else None,
            )
        )
