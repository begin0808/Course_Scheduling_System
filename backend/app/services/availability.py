"""特定日期的教師可用性(M4-2)。

**這是「週循環格」與「特定日期」的交界。** 課表只知道「李師週三第二節有課」;
但要判斷「11/11(週三)第二節李師能不能來代課」,週格不夠——那個週三他自己可能也
請假了,或已經被指派去代別班。這一層把三件事疊起來:

1. **週課表**:李師在該節次的牆鐘時間有沒有自己的課(D7:跨節次表以時間重疊判定)。
2. **當日請假**:李師那一天那個時段自己是不是也請假了。
3. **當日已接手**:李師是不是已經被指派代別班、或調課到那個時段。
4. **不可排時段**(v1.7.5):教師時段設定裡標「不可排」的節次(兼課老師那天不在學校)。
   與排課的 H4 同一套比對方式(星期 + 節次號)。補登過去的節次時不看,那時人已經來上過了。

停課日(v1.7.9,組長:「年級活動遺留下來的課務,排監考、督課時用」):那一節停課的課
不算「有課」——九年級戶外教學時,九年級的任課老師空出來了,可以找來代課、併班名單也不列他。

M4-4 的今日看板、M4-2 的代課推薦都建立在這一層上。判斷一律用牆鐘時間區間,
不用 period_no——不同節次表的「第二節」時間不同(D7)。

單雙週(v1.3.0):週課表裡單週/雙週的課,只在對應的那一週算「有課」。

上課日對調(v1.7.10):週三和週五對調時,週三那天看的是週五的課。給了日期的查詢一律經過
`_held`(問 `day_swaps.Calendar`),換過來的課用那一天的節次時間比對。
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.week_parity import runs_in_week, week_parity
from app.models.assignment import AssignmentTeacher, CourseAssignment
from app.models.basedata import Teacher, TeacherRuleType, TeacherTimeRule
from app.models.leave import AffectedPeriod, AffectedStatus, LeaveRequest, LeaveStatus, LeaveType
from app.models.period import Period
from app.models.semester import Semester
from app.models.substitution import Substitution
from app.models.suspension import ClassSuspension
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus
from app.services import day_swaps
from app.services import period_tables as pt_service
from app.services import suspensions as suspension_service


@dataclass(frozen=True, slots=True)
class Interval:
    """某個上課時段的牆鐘區間。缺起訖時間時退化為 period_no(單表學校的正確值)。"""

    weekday: int
    period_no: int
    start: time | None
    end: time | None

    def overlaps(self, other: "Interval") -> bool:
        if self.weekday != other.weekday:
            return False
        if self.start and self.end and other.start and other.end:
            return self.start < other.end and other.start < self.end
        # 任一方缺時間:退化為同節次號(單一節次表的學校天然如此)
        return self.period_no == other.period_no


@dataclass(frozen=True, slots=True)
class Conflict:
    """為什麼這位教師那個時段不能用。"""

    kind: str  # teaching / on_leave / already_covering / unavailable
    detail: str


def _window_covers(slot: Interval, begin: time | None, finish: time | None) -> bool:
    """slot 是否落在請假時間窗 [begin, finish] 內(None = 該端點不限,即整天/半天開放端)。"""
    if begin is None and finish is None:
        return True  # 整天假
    if slot.start is None or slot.end is None:
        return True  # 節次缺時間時保守視為涵蓋(與 leaves 展開的保守策略一致)
    if finish is not None and slot.start >= finish:
        return False
    if begin is not None and slot.end <= begin:
        return False
    return True


def published_timetable(db: Session, semester_id: int) -> Timetable | None:
    return db.scalar(
        select(Timetable).where(
            Timetable.semester_id == semester_id,
            Timetable.status == TimetableStatus.published.value,
        )
    )


class Availability:
    """一個學期的可用性查詢器。批次撈好課表/請假/處置,供推薦引擎逐一比對。

    只建構一次、重複查詢:代課推薦要對全校教師逐一判斷同一個時段。

    **它是建構當下的快照**:查過的課表、請假、已接手的節次都記在實例上(v1.8.1,三角調課
    要問上千次)。寫入請假或代課之後要重新建構,不要拿舊的實例判斷。
    """

    def __init__(self, db: Session, semester_id: int, timetable: Timetable | None = None) -> None:
        self.db = db
        self.semester_id = semester_id
        self.timetable = timetable or published_timetable(db, semester_id)
        # 每位教師的授課時段,附上週別(None = 每週;odd/even = 只上單週/雙週)
        self._teaching: dict[int, list[tuple[Interval, str | None]]] | None = None
        # 同上,另附配課 id(併班要知道接手老師那一節在上哪個班)
        self._lessons: dict[int, list[tuple[Interval, str | None, int]]] | None = None
        self._table_periods: dict[int, dict[tuple[int, int], Period]] = {}
        # 教師時段設定裡「不可排」的 (教師, 星期, 節次號)(v1.7.5)
        self._unavailable: set[tuple[int, int, int]] | None = None
        self._calendar: suspension_service.Calendar | None = None
        self._swaps: day_swaps.Calendar | None = None
        # 同一次查詢會對同一門課、同一天反覆問「這節那天有沒有上」(三角調課一次問上千次)。
        # 有上課日對調或停課的日子,每問一次都要讀配課與班級;記在這裡,同一次查詢只讀一次。
        # 配課要自己留著:session 的 identity map 是弱參照,沒人引用的物件會被回收,
        # 下次 db.get 又得重查一次(連同 selectin 的班級)。
        self._assignments: dict[int, CourseAssignment | None] = {}
        self._held_memo: dict[tuple[Interval, str | None, int, date], Interval | None] = {}
        self._assignment_table: dict[int, int | None] = {}
        # 某位老師某一天的請假時間窗、已接手的節次:同一天的每一節都要問,一天查一次
        self._leave_rows: dict[tuple[int, date], list[tuple]] = {}
        self._covering_rows: dict[tuple[int, date], tuple[list, list, list]] = {}
        semester = db.get(Semester, semester_id)
        self.semester_start = semester.start_date if semester else None

    def week_of(self, when: date | None) -> str | None:
        """when 是單週還是雙週(學期第一週為單週);不知道日期時回 None。"""
        return week_parity(self.semester_start, when) if when else None

    def swaps(self) -> day_swaps.Calendar:
        """這學期的上課日對調(v1.7.10)。"""
        if self._swaps is None:
            self._swaps = day_swaps.calendar_for(self.db, self.semester_id)
        return self._swaps

    def entry_runs_on(self, entry: ScheduleEntry, when: date, period_no: int | None = None) -> bool:
        """這一格(的某一節)when 這一天有沒有上。

        星期要對(含上課日對調)、單雙週的課只在對應的那一週。
        """
        return self.swaps().entry_runs(entry, when, period_no)

    def _assignment(self, assignment_id: int) -> CourseAssignment | None:
        if assignment_id not in self._assignments:
            self._assignments[assignment_id] = self.db.get(CourseAssignment, assignment_id)
        return self._assignments[assignment_id]

    def _held(
        self, iv: Interval, parity: str | None, assignment_id: int, when: date | None,
    ) -> Interval | None:
        if when is None:
            return iv
        key = (iv, parity, assignment_id, when)
        if key not in self._held_memo:
            self._held_memo[key] = self._held_on(iv, parity, assignment_id, when)
        return self._held_memo[key]

    def _held_on(
        self, iv: Interval, parity: str | None, assignment_id: int, when: date,
    ) -> Interval | None:
        """週課表上這一節,when 這一天有沒有上;有上就回那一天的時段。

        換過來的課改成那一天的星期與節次時間。

        沒給日期:只看週課表(`_held` 直接回傳)。那一天沒有對調:和原本一樣,
        單雙週不對就不算,星期留給 overlaps 比。
        """
        sw = self.swaps()
        if not sw.touches(when):
            return iv if runs_in_week(parity, self.week_of(when)) else None
        a = self._assignment(assignment_id)
        if a is None or not sw.runs(a, iv.weekday, when, iv.period_no):
            return None
        wd = when.isoweekday()
        if iv.weekday == wd:
            return iv
        table_id = self._table_of_assignment(assignment_id)
        p = self._period(table_id, wd, iv.period_no) if table_id else None
        return Interval(wd, iv.period_no,
                        p.start_time if p else iv.start, p.end_time if p else iv.end)

    # ── 停課日(v1.7.9):那一節停課的課不算有課 ──
    def suspended(self, assignment_id: int, when: date, period_no: int) -> ClassSuspension | None:
        """這門課在 when 這一天的這一節停課嗎?(每一個班都停課才算,合班還有一班要上就不算)"""
        if self._calendar is None:
            self._calendar = suspension_service.Calendar(
                self.db, self.semester_id, date.min, date.max)
        if not self._calendar:
            return None
        return self._calendar.for_assignment(
            self._assignment(assignment_id), when, period_no)

    def freed_lesson(
        self, teacher_id: int, slot: Interval, when: date,
    ) -> tuple[int, ClassSuspension] | None:
        """這位老師這個時段原本有課、但那一節停課 → (配課, 停課);代課推薦寫出「原本的課停課」。"""
        for iv, parity, assignment_id in self._lesson_map().get(teacher_id, []):
            held = self._held(iv, parity, assignment_id, when)
            if held is not None and held.overlaps(slot):
                off = self.suspended(assignment_id, when, iv.period_no)
                if off is not None:
                    return assignment_id, off
        return None

    # ── 週課表:每位教師的授課時段(牆鐘區間)──
    def _teaching_map(self) -> dict[int, list[tuple[Interval, str | None]]]:
        if self._teaching is None:
            self._teaching = {
                t: [(iv, parity) for iv, parity, _ in lessons]
                for t, lessons in self._lesson_map().items()
            }
        return self._teaching

    def _lesson_map(self) -> dict[int, list[tuple[Interval, str | None, int]]]:
        if self._lessons is not None:
            return self._lessons
        result: dict[int, list[tuple[Interval, str | None, int]]] = {}
        if self.timetable is None:
            self._lessons = result
            return result

        rows = self.db.execute(
            select(
                ScheduleEntry.weekday, ScheduleEntry.period_no, ScheduleEntry.span,
                CourseAssignment.id, AssignmentTeacher.teacher_id, CourseAssignment.week_parity,
            )
            .join(CourseAssignment, ScheduleEntry.course_assignment_id == CourseAssignment.id)
            .join(AssignmentTeacher, AssignmentTeacher.course_assignment_id == CourseAssignment.id)
            .where(ScheduleEntry.timetable_id == self.timetable.id)
        ).all()

        for weekday, period_no, span, a_id, teacher_id, parity in rows:
            table_id = self._table_of_assignment(a_id)
            for k in range(span):
                p = self._period(table_id, weekday, period_no + k) if table_id else None
                result.setdefault(teacher_id, []).append((Interval(
                    weekday, period_no + k,
                    p.start_time if p else None, p.end_time if p else None,
                ), parity, a_id))
        self._lessons = result
        return result

    def lessons_at(self, slot: Interval, when: date) -> list[tuple[int, int]]:
        """when 這一天 slot 時段正在上課的 (教師, 配課);單雙週的課只看那一週,停課的課不算。"""
        return [
            (teacher_id, a_id)
            for teacher_id, lessons in self._lesson_map().items()
            for iv, parity, a_id in lessons
            if (held := self._held(iv, parity, a_id, when)) is not None and held.overlaps(slot)
            and self.suspended(a_id, when, iv.period_no) is None
        ]

    def _table_of_assignment(self, assignment_id: int) -> int | None:
        if assignment_id not in self._assignment_table:
            a = self._assignment(assignment_id)
            if a is None or not a.scheduling_unit.members:
                self._assignment_table[assignment_id] = None
            else:
                table = pt_service.resolve_period_table(
                    self.db, a.scheduling_unit.members[0].class_unit)
                self._assignment_table[assignment_id] = table.id if table else None
        return self._assignment_table[assignment_id]

    def _period(self, table_id: int, weekday: int, period_no: int) -> Period | None:
        if table_id not in self._table_periods:
            rows = self.db.scalars(select(Period).where(Period.period_table_id == table_id))
            self._table_periods[table_id] = {(p.weekday, p.period_no): p for p in rows}
        return self._table_periods[table_id].get((weekday, period_no))

    # ── 當日請假:該教師自己那天那個時段是否也請假 ──
    def on_leave(self, teacher_id: int, when: date, slot: Interval) -> bool:
        return self._on_leave(teacher_id, when, slot)

    def _on_leave(self, teacher_id: int, when: date, slot: Interval) -> bool:
        """該教師在 when 這天的 slot 時段是否請假。

        **必須讀假單本身的日期/時間窗,不是展開的 affected_period。**
        後者只在「有課的節次」才存在——一位老師請整天假、而該節恰好是他的空堂時,
        affected_period 不會涵蓋那一格,但他人確實不在,不能被找來代課。
        """
        key = (teacher_id, when)
        if key not in self._leave_rows:
            self._leave_rows[key] = list(self.db.execute(
                select(LeaveRequest.start_date, LeaveRequest.start_time,
                       LeaveRequest.end_date, LeaveRequest.end_time)
                .where(
                    LeaveRequest.teacher_id == teacher_id,
                    LeaveRequest.status == LeaveStatus.registered.value,
                    LeaveRequest.start_date <= when,
                    LeaveRequest.end_date >= when,
                    # 未請假的調課:人在學校,不算請假(v1.4.5)
                    LeaveRequest.leave_type != LeaveType.swap_only.value,
                )
            ).all())
        for start_date, start_time, end_date, end_time in self._leave_rows[key]:
            # 只有假期頭尾兩天受時間限制,中間整天(與 leaves.expand 同一套語意)
            begin = start_time if when == start_date else None
            finish = end_time if when == end_date else None
            if _window_covers(slot, begin, finish):
                return True
        return False

    def _covering(self, teacher_id: int, when: date) -> tuple[list, list, list]:
        """這位老師這一天已經接手的節次(代課、調課補課、三角調課),一天查一次。"""
        key = (teacher_id, when)
        if key in self._covering_rows:
            return self._covering_rows[key]
        # (a) 身為其他受影響節次的代課/接手者
        rows = list(self.db.execute(
            select(AffectedPeriod.weekday, AffectedPeriod.period_no,
                   AffectedPeriod.start_time, AffectedPeriod.end_time,
                   AffectedPeriod.class_names, AffectedPeriod.subject_name)
            .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
            .where(
                AffectedPeriod.handler_teacher_id == teacher_id,
                AffectedPeriod.status == AffectedStatus.resolved.value,
                LeaveRequest.status == LeaveStatus.registered.value,
                AffectedPeriod.date == when,
            )
        ).all())
        # (b) 身為調課的補課者(swap 的甲方,補在 swap_date)。
        # **補課方是該筆調課「請假的當事人」**,不是 handler(乙);必須以
        # AffectedPeriod→LeaveRequest.teacher_id 比對,否則會把全校在該時段都誤判為已佔用。
        swaps = list(self.db.execute(
            select(Substitution.swap_period_no, Substitution.swap_class_names,
                   Substitution.swap_subject_name)
            .join(AffectedPeriod, Substitution.affected_period_id == AffectedPeriod.id)
            .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
            .where(
                Substitution.swap_date == when,
                LeaveRequest.teacher_id == teacher_id,
                LeaveRequest.status == LeaveStatus.registered.value,
                AffectedPeriod.status != AffectedStatus.cancelled.value,
            )
        ).all())
        # (c) 三角調課的丙:來上乙原本那一節(tri_date,v1.4.20)
        tris = list(self.db.execute(
            select(Substitution.tri_period_no, Substitution.tri_class_names,
                   Substitution.tri_subject_name)
            .join(AffectedPeriod, Substitution.affected_period_id == AffectedPeriod.id)
            .join(LeaveRequest, AffectedPeriod.leave_request_id == LeaveRequest.id)
            .where(
                Substitution.tri_date == when,
                Substitution.tri_teacher_id == teacher_id,
                LeaveRequest.status == LeaveStatus.registered.value,
                AffectedPeriod.status != AffectedStatus.cancelled.value,
            )
        ).all())
        self._covering_rows[key] = (rows, swaps, tris)
        return rows, swaps, tris

    # ── 當日已接手:已被指派代別班/調課到那個時段 ──
    def _already_covering(self, teacher_id: int, when: date, slot: Interval) -> str | None:
        """已經被安排在這個時段去上別班的課 → 去上哪一班(「代 702 國文」);沒有回 None。

        寫出是哪一班(v1.4.21,組長回報「三角調課抓不到某位老師」):只寫「已被安排代其他課」,
        組長不知道要去哪裡找那一筆。
        """
        rows, swaps, tris = self._covering(teacher_id, when)
        for weekday, period_no, start, end, classes, subject in rows:
            if slot.overlaps(Interval(weekday, period_no, start, end)):
                return f"代 {classes} {subject}".strip()
        for swap_period_no, classes, subject in swaps:
            if swap_period_no == slot.period_no:  # 調課補課以節次號記錄
                return f"回 {classes} {subject} 調課補課".replace("  ", " ")
        for tri_period_no, classes, subject in tris:
            if tri_period_no == slot.period_no:
                return f"去 {classes} {subject} 三角調課".replace("  ", " ")
        return None

    # ── 不可排時段:教師時段設定標「不可排」的節次(v1.7.5)──
    def is_unavailable(self, teacher_id: int, slot: Interval) -> bool:
        """這一節是不是這位老師設定的不可排時段(兼課老師那天不在學校等)。"""
        if self._unavailable is None:
            rows = self.db.execute(
                select(TeacherTimeRule.teacher_id, TeacherTimeRule.weekday,
                       TeacherTimeRule.period_no)
                .join(Teacher, Teacher.id == TeacherTimeRule.teacher_id)
                .where(
                    Teacher.semester_id == self.semester_id,
                    TeacherTimeRule.rule_type == TeacherRuleType.unavailable.value,
                )
            ).all()
            self._unavailable = {(t, wd, pno) for t, wd, pno in rows}
        return (teacher_id, slot.weekday, slot.period_no) in self._unavailable

    # ── 對外:某教師某時段能不能用 ──
    def slot_of(self, affected: AffectedPeriod) -> Interval:
        return Interval(affected.weekday, affected.period_no,
                        affected.start_time, affected.end_time)

    def entry_period(
        self, entry: ScheduleEntry, period_no: int | None = None, when: date | None = None,
    ) -> Period | None:
        """課表格位的某一節在其班級節次表裡的那一節(取名稱、類型與起訖時間用)。

        `period_no` 為空取起始節次;連堂格位可指定其中任一節。給了 `when` 而那一天是別的星期
        (上課日對調換過來的課),用那一天的節次;那一天沒有這一節才用原本的。
        """
        table_id = self._table_of_assignment(entry.course_assignment_id)
        if not table_id:
            return None
        no = entry.period_no if period_no is None else period_no
        if when is not None and when.isoweekday() != entry.weekday:
            p = self._period(table_id, when.isoweekday(), no)
            if p is not None:
                return p
        return self._period(table_id, entry.weekday, no)

    def entry_slot(
        self, entry: ScheduleEntry, period_no: int | None = None, when: date | None = None,
    ) -> Interval:
        """課表格位某一節的牆鐘區間;節次表查不到時退化為節次號。給了 `when` 就是那一天的時段。"""
        no = entry.period_no if period_no is None else period_no
        p = self.entry_period(entry, no, when)
        wd = when.isoweekday() if when is not None else entry.weekday
        return Interval(wd, no, p.start_time if p else None, p.end_time if p else None)

    def is_on_leave(self, teacher_id: int, when: date, slot: Interval) -> bool:
        return self._on_leave(teacher_id, when, slot)

    def teaching_at(
        self,
        teacher_id: int,
        slot: Interval,
        when: date | None = None,
        released: Sequence[Interval] = (),
    ) -> Interval | None:
        """該教師在 slot 時段有沒有自己的課;給了日期時,單雙週的課只看那一週、停課的課不算。

        `released`:那一天已經交給別人上的節次(同一筆調課裡的其他節),不算他有課。
        """
        hit = self.lesson_at(teacher_id, slot, when, released)
        return hit[0] if hit else None

    def lesson_at(
        self,
        teacher_id: int,
        slot: Interval,
        when: date | None = None,
        released: Sequence[Interval] = (),
    ) -> tuple[Interval, int] | None:
        """同 `teaching_at`,另外回傳那堂課的配課 id(調課清單要寫出是哪一班、哪一科)。"""
        for iv, parity, assignment_id in self._lesson_map().get(teacher_id, []):
            held = self._held(iv, parity, assignment_id, when)
            if held is None or not held.overlaps(slot):
                continue
            if any(held.overlaps(r) for r in released):
                continue
            if when is not None and self.suspended(assignment_id, when, iv.period_no):
                continue
            return held, assignment_id
        return None

    def conflict_for(
        self,
        teacher_id: int,
        when: date,
        slot: Interval,
        released: Sequence[Interval] = (),
        *,
        time_rules: bool = True,
    ) -> Conflict | None:
        """該教師在 when 這一天的 slot 時段,有沒有不能來的理由(回第一個)。

        `time_rules=False`:不看教師時段設定的不可排(補登已經上過的節次時用)。

        請假排在最前面(v1.7.6):那一節有課、當天又請假的老師,先前只寫「該時段有自己的課」,
        組長以為他人在學校,到處找不到原因。人根本不在,是最該先知道的理由。
        """
        if self._on_leave(teacher_id, when, slot):
            return Conflict("on_leave", "當天也請假")
        if self.teaching_at(teacher_id, slot, when, released) is not None:
            return Conflict("teaching", "該時段有自己的課")
        covering = self._already_covering(teacher_id, when, slot)
        if covering is not None:
            return Conflict("already_covering", f"已被安排{covering}")
        if time_rules and self.is_unavailable(teacher_id, slot):
            return Conflict("unavailable", "這個時段設定不可排")
        return None

    def is_free(self, teacher_id: int, when: date, slot: Interval) -> bool:
        return self.conflict_for(teacher_id, when, slot) is None

    def teaches_on(self, teacher_id: int, weekday: int, when: date | None = None) -> bool:
        """該教師在某星期是否有課——用來判斷『當天已在校』(免多跑一趟)。"""
        if when is not None and self.swaps().touches(when):
            return any(
                self._held(iv, parity, a_id, when) is not None
                for iv, parity, a_id in self._lesson_map().get(teacher_id, [])
            )
        week = self.week_of(when)
        return any(
            iv.weekday == weekday and runs_in_week(parity, week)
            for iv, parity in self._teaching_map().get(teacher_id, [])
        )
