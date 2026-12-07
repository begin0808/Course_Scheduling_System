"""手動排課的硬約束單格檢查(architecture.md §3.2 H1–H10 的單格版)。

放入/移動一筆配課到某格位時,檢查是否違反硬約束並回傳人話衝突清單。
跨節次表的教師(H2)/場地(H3)衝突以「同星期 + 牆鐘時間區間重疊」判定
(architecture.md D7);同節次表則退化為 period_no 相等(常見情形,零額外成本)。
跑班群組:同群組多筆配課同時排在同一格(H7),批次一起檢查;群組成員班級由
多門課共用(不互相視為 H1 衝突),但彼此的教師/場地仍不可重複。
單雙週(v1.3.0):單週的課和雙週的課永遠不會碰在一起——班級、教師、場地的衝突都
先看兩堂課是不是同一週會上,再比時段。單雙週組的兩筆同一格放入,可以是連堂。
"""

from dataclasses import dataclass
from datetime import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.week_parity import PARITIES, PARITY_SHORT, overlaps
from app.models.assignment import (
    AssignmentTeacher,
    CourseAssignment,
    SchedulingUnitMember,
    SchedulingUnitType,
)
from app.models.basedata import ClassUnit, Room, Subject
from app.models.period import Period, PeriodType
from app.models.timetable import ScheduleEntry, Timetable
from app.services import period_tables as pt_service
from app.services.solver_data import load_config

WEEKDAY_CN = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]


@dataclass
class Conflict:
    code: str  # H1..H10
    message: str


@dataclass
class Placement:
    assignment: CourseAssignment
    weekday: int
    period_no: int
    span: int = 1
    # 本格位實際使用的場地(空=沿用配課場地);手動改教室或引擎逐格指派時帶入
    room_id: int | None = None

    @property
    def effective_room_id(self) -> int | None:
        return self.room_id if self.room_id is not None else self.assignment.room_id


@dataclass
class _Occ:
    weekday: int
    table_id: int
    period_no: int
    start: time | None
    end: time | None
    desc: str
    parity: str | None = None  # 單雙週:這堂課只在單週/雙週上(None = 每週)


def _wd(w: int) -> str:
    return WEEKDAY_CN[w - 1] if 1 <= w <= len(WEEKDAY_CN) else f"星期{w}"


class _Checker:
    def __init__(self, db: Session, timetable: Timetable, daily_subject_cap: int) -> None:
        self.db = db
        self.timetable = timetable
        self.cap = daily_subject_cap
        self._pmap_cache: dict[int, dict[tuple[int, int], Period]] = {}
        self._table_cache: dict[int, int | None] = {}
        self._class_table_cache: dict[int, int | None] = {}
        self._default_table_cache: dict[int, int | None] = {}
        self._room_name_cache: dict[int, str] = {}

    def _room_name(self, room_id: int) -> str:
        if room_id not in self._room_name_cache:
            room = self.db.get(Room, room_id)
            self._room_name_cache[room_id] = room.name if room else str(room_id)
        return self._room_name_cache[room_id]

    def _period_map(self, table_id: int) -> dict[tuple[int, int], Period]:
        if table_id not in self._pmap_cache:
            rows = self.db.scalars(select(Period).where(Period.period_table_id == table_id))
            self._pmap_cache[table_id] = {(p.weekday, p.period_no): p for p in rows}
        return self._pmap_cache[table_id]

    def _default_table_id(self, semester_id: int) -> int | None:
        if semester_id not in self._default_table_cache:
            t = pt_service.semester_default_table(self.db, semester_id)
            self._default_table_cache[semester_id] = t.id if t else None
        return self._default_table_cache[semester_id]

    def _table_for_class(self, class_id: int, semester_id: int, table_id: int | None) -> int | None:
        """等同 resolve_period_table(指定表 → 回退學期預設表),但於單次檢查內快取,
        避免每筆配課都重查一次學期預設表(check-conflict 需 <100ms)。"""
        if class_id not in self._class_table_cache:
            self._class_table_cache[class_id] = (
                table_id if table_id is not None else self._default_table_id(semester_id)
            )
        return self._class_table_cache[class_id]

    def _class_table_id(self, cls: ClassUnit) -> int | None:
        return self._table_for_class(cls.id, cls.semester_id, cls.period_table_id)

    def _table_id(self, a: CourseAssignment) -> int | None:
        if a.id not in self._table_cache:
            members = a.scheduling_unit.members
            cls = members[0].class_unit if members else None
            self._table_cache[a.id] = self._class_table_id(cls) if cls else None
        return self._table_cache[a.id]

    def _classes(self, a: CourseAssignment):
        return [m.class_unit for m in a.scheduling_unit.members]

    def _desc(self, a: CourseAssignment) -> str:
        names = "、".join(m.class_unit.name for m in a.scheduling_unit.members)
        week = f"({PARITY_SHORT[a.week_parity]}週)" if a.week_parity else ""
        return f"{names} 班{a.subject.name}{week}"

    def _slot(self, pmap: dict[tuple[int, int], Period], weekday: int, pno: int) -> str:
        """人話時段標籤:用節次表裡的名稱(早自習/午休/第一節),而非內部 period_no。

        period_no 是含早自習/午休的內部索引(國中範本第一節的 period_no 是 2),
        直接顯示會與教學組長的認知不符。
        """
        p = pmap.get((weekday, pno))
        return f"{_wd(weekday)}{p.name}" if p else f"{_wd(weekday)}第{pno}節"

    @staticmethod
    def _occ_desc(occ: _Occ, table_id: int) -> str:
        """對方那一節的說明;跨節次表時補上它實際的時間。

        跨表是以牆鐘重疊判定的,兩邊的節次名稱對不起來(國小第五節 13:30 會撞到
        國中第六節 14:05)——只寫「第五節已有課」使用者會找不到那堂課在哪裡。
        """
        if occ.table_id != table_id and occ.start and occ.end:
            return f"{occ.desc}({occ.start:%H:%M}–{occ.end:%H:%M})"
        return occ.desc

    def _overlap(
        self, occ: _Occ, weekday: int, table_id: int, pno: int,
        start: time | None, end: time | None, parity: str | None = None,
    ) -> bool:
        if occ.weekday != weekday or not overlaps(occ.parity, parity):
            return False
        if occ.table_id == table_id:
            return occ.period_no == pno  # 同表:節次號相等
        # 跨節次表:牆鐘時間區間重疊(D7)
        if occ.start and occ.end and start and end:
            return start < occ.end and occ.start < end
        # 任一方沒填起訖時間(學校自己新增的節次列,時間預設是空的):無從比較時間,
        # 保守地退回節次號相等。先前這裡回 False,老師會被排到同一時段的兩堂課。
        return occ.period_no == pno

    def _build_occupancy(self, ignore_entry_ids: set[int]):
        """以欄位查詢(非 ORM 實體)建立既有格位的佔用索引。

        check-conflict 是拖曳時的熱路徑(目標 p95 <100ms),逐格 hydrate ORM 物件
        在 60 班規模下代價過高,故此處只取需要的欄位並在 Python 端組裝。
        """
        # 班級:(班, 星期, 節) → 已有的課(說明, 週別);單雙週組那一格會有單週、雙週兩堂
        class_occ: dict[tuple[int, int, int], list[tuple[str, str | None]]] = {}
        teacher_occ: dict[int, list[_Occ]] = {}
        room_occ: dict[int, list[_Occ]] = {}
        # 每日上限:單週、雙週各算一次(每週的課兩週都算)
        subj_count: dict[tuple[int, int, int, str], int] = {}

        rows = self.db.execute(
            select(
                ScheduleEntry.id, ScheduleEntry.weekday, ScheduleEntry.period_no,
                ScheduleEntry.span, CourseAssignment.id, CourseAssignment.subject_id,
                # 格位場地優先,未指定才沿用配課場地
                func.coalesce(ScheduleEntry.room_id, CourseAssignment.room_id),
                CourseAssignment.scheduling_unit_id, Subject.name,
                CourseAssignment.week_parity,
            )
            .join(CourseAssignment, ScheduleEntry.course_assignment_id == CourseAssignment.id)
            .join(Subject, Subject.id == CourseAssignment.subject_id)
            .where(ScheduleEntry.timetable_id == self.timetable.id)
        ).all()
        rows = [r for r in rows if r[0] not in ignore_entry_ids]
        if not rows:
            return class_occ, teacher_occ, room_occ, subj_count

        unit_ids = {r[7] for r in rows}
        a_ids = {r[4] for r in rows}

        # 排課單位 → 成員班級(id, 班名, 節次表)
        classes_by_unit: dict[int, list[tuple[int, str, int | None]]] = {}
        for uid, cid, cname, c_sem, c_table in self.db.execute(
            select(
                SchedulingUnitMember.scheduling_unit_id, ClassUnit.id, ClassUnit.name,
                ClassUnit.semester_id, ClassUnit.period_table_id,
            )
            .join(ClassUnit, ClassUnit.id == SchedulingUnitMember.class_unit_id)
            .where(SchedulingUnitMember.scheduling_unit_id.in_(unit_ids))
        ).all():
            classes_by_unit.setdefault(uid, []).append(
                (cid, cname, self._table_for_class(cid, c_sem, c_table))
            )

        # 配課 → 教師
        teachers_by_a: dict[int, list[int]] = {}
        for aid, tid in self.db.execute(
            select(AssignmentTeacher.course_assignment_id, AssignmentTeacher.teacher_id)
            .where(AssignmentTeacher.course_assignment_id.in_(a_ids))
        ).all():
            teachers_by_a.setdefault(aid, []).append(tid)

        subj_slots: set[tuple[int, int, int, int, str]] = set()
        for row in rows:
            _e_id, wd, pno0, span, a_id, subject_id, room_id, unit_id, subj_name, parity = (
                tuple(row))
            classes = classes_by_unit.get(unit_id, [])
            if not classes:
                continue
            table_id = classes[0][2]
            if table_id is None:
                continue
            pmap = self._period_map(table_id)
            week = f"({PARITY_SHORT[parity]}週)" if parity else ""
            desc = f"{'、'.join(c[1] for c in classes)} 班{subj_name}{week}"
            t_ids = teachers_by_a.get(a_id, [])
            for k in range(span):
                pno = pno0 + k
                p = pmap.get((wd, pno))
                start = p.start_time if p else None
                end = p.end_time if p else None
                occ = _Occ(wd, table_id, pno, start, end, desc, parity)
                for cid, _cname, _ct in classes:
                    class_occ.setdefault((cid, wd, pno), []).append((desc, parity))
                for t_id in t_ids:
                    teacher_occ.setdefault(t_id, []).append(occ)
                if room_id:
                    room_occ.setdefault(room_id, []).append(occ)
            # H10 只計單節:連堂是一次上完的整塊,本來就不受每日上限限制。
            # 以「格位」計而不是以配課計:跑班群組同一格可以有好幾筆同科目的課(英語分組、
            # 兩班對開的兩筆國語),對學生來說那是一節課——自動排課本來就這樣算(使用者回報)。
            if span == 1:
                for cid, _cname, _ct in classes:
                    for w in (parity,) if parity else PARITIES:
                        if (cid, wd, subject_id, pno0, w) in subj_slots:
                            continue
                        subj_slots.add((cid, wd, subject_id, pno0, w))
                        key = (cid, wd, subject_id, w)
                        subj_count[key] = subj_count.get(key, 0) + 1
        return class_occ, teacher_occ, room_occ, subj_count

    def check(self, placements: list[Placement], ignore_entry_ids: set[int]) -> list[Conflict]:
        class_occ, teacher_occ, room_occ, subj_count = self._build_occupancy(ignore_entry_ids)
        conflicts: list[Conflict] = []
        batch_teacher: dict[int, list[_Occ]] = {}
        batch_room: dict[int, list[_Occ]] = {}

        for pl in placements:
            a = pl.assignment
            wd = pl.weekday
            parity = a.week_parity
            table_id = self._table_id(a)
            if table_id is None:
                conflicts.append(Conflict("H5", f"{self._desc(a)} 尚無可用節次表"))
                continue
            pmap = self._period_map(table_id)

            # H5/H6:區塊涵蓋的節次須存在且皆為一般課
            covered: list[tuple[int, time | None, time | None]] = []
            block_ok = True
            for k in range(pl.span):
                pno = pl.period_no + k
                p = pmap.get((wd, pno))
                if p is None or p.type != PeriodType.regular.value:
                    block_ok = False
                    break
                covered.append((pno, p.start_time, p.end_time))
            if not block_ok:
                if pl.span > 1:
                    conflicts.append(Conflict(
                        "H6",
                        f"連堂課排在 {self._slot(pmap, wd, pl.period_no)} 會跨越午休或非上課時段"
                        f"(需連續 {pl.span} 節一般課)",
                    ))
                else:
                    conflicts.append(Conflict(
                        "H5",
                        f"{self._slot(pmap, wd, pl.period_no)} 非一般上課節次,不可排課"))
                continue

            # H1:班級不衝堂(僅比對既有格位;同群組成員班級共用不算衝突)
            for c in self._classes(a):
                for pno, _s, _e in covered:
                    for d, d_parity in class_occ.get((c.id, wd, pno), []):
                        if overlaps(d_parity, parity):
                            conflicts.append(Conflict(
                                "H1", f"班級 {c.name} {self._slot(pmap, wd, pno)} 已有 {d}"))

            # H4 教師不可排時段 + H2 教師不衝堂(含跨表時間重疊、同群組其他門課)
            for at in a.teachers:
                t = at.teacher
                for pno, s, e in covered:
                    label = self._slot(pmap, wd, pno)
                    for rule in t.time_rules:
                        if (rule.rule_type == "unavailable"
                                and rule.weekday == wd and rule.period_no == pno):
                            conflicts.append(Conflict(
                                "H4", f"教師{t.name} {label} 為不可排時段"))
                    for occ in teacher_occ.get(at.teacher_id, []):
                        if self._overlap(occ, wd, table_id, pno, s, e, parity):
                            conflicts.append(Conflict(
                                "H2",
                                f"教師{t.name} {label} 已有 {self._occ_desc(occ, table_id)}"))
                    for occ in batch_teacher.get(at.teacher_id, []):
                        if self._overlap(occ, wd, table_id, pno, s, e, parity):
                            conflicts.append(Conflict(
                                "H2", f"教師{t.name} {label} 與同群組另一門課撞課"))

            # H3 場地不衝堂(以格位實際場地判定,非配課上的預設場地)
            room_id = pl.effective_room_id
            if room_id:
                for pno, s, e in covered:
                    for occ in room_occ.get(room_id, []) + batch_room.get(room_id, []):
                        if self._overlap(occ, wd, table_id, pno, s, e, parity):
                            conflicts.append(Conflict(
                                "H3",
                                f"場地 {self._room_name(room_id)} "
                                f"{self._slot(pmap, wd, pno)} "
                                f"已有 {self._occ_desc(occ, table_id)}"))

            # H10 同班同科目每日上限。連堂(span>1)是一次上完的整塊,不計亦不受限;
            # 但連堂課剩下的單節仍受限——定義以 solver/validator.py 為準。
            if pl.span == 1:
                for c in self._classes(a):
                    existing = max(
                        subj_count.get((c.id, wd, a.subject_id, w), 0)
                        for w in ((parity,) if parity else PARITIES)
                    )
                    if existing + 1 > self.cap:
                        conflicts.append(Conflict(
                            "H10",
                            f"班級 {c.name} {_wd(wd)} 已排「{a.subject.name}」{existing} 節,"
                            f"達每日上限 {self.cap} 節(可在「自動排課」頁的排課規則調整)",
                        ))

            # 累積批次教師/場地佔用(同群組其他門課據此互檢)
            desc = self._desc(a)
            for at in a.teachers:
                for pno, s, e in covered:
                    batch_teacher.setdefault(at.teacher_id, []).append(
                        _Occ(wd, table_id, pno, s, e, desc, parity))
            if room_id:
                for pno, s, e in covered:
                    batch_room.setdefault(room_id, []).append(
                        _Occ(wd, table_id, pno, s, e, desc, parity))

        return conflicts


def placements_for(
    db: Session,
    assignment: CourseAssignment,
    weekday: int,
    period_no: int,
    span: int,
    room_id: int | None = None,
) -> list[Placement]:
    """展開實際要放入的配課:跑班群組 → 群組內全部配課同格、同樣的節數
    (群組各門課的連堂結構本來就要相同;v1.8.3 以前一律寫成單節,分組課拖不出連堂);
    單雙週組 → 單週、雙週兩筆同格(可以是連堂,兩筆的連堂結構相同);單班 → 該配課。

    room_id 為「本次放入的場地」,只套用在被拖曳的那一筆配課上;
    群組內的其他門課各自使用自己的場地(跑班的每組本來就在不同教室)。
    """
    su = assignment.scheduling_unit
    if su.unit_type == SchedulingUnitType.alternate.value:
        sibs = list(
            db.scalars(
                select(CourseAssignment).where(CourseAssignment.scheduling_unit_id == su.id)
                .order_by(CourseAssignment.id)
            )
        )
        return [
            Placement(s, weekday, period_no, span, room_id if s.id == assignment.id else None)
            for s in sibs
        ]
    if su.unit_type == SchedulingUnitType.group.value:
        sibs = list(
            db.scalars(
                select(CourseAssignment).where(CourseAssignment.scheduling_unit_id == su.id)
                .order_by(CourseAssignment.id)   # 順序固定:格位依配課建立的先後寫入
            )
        )
        return [
            Placement(s, weekday, period_no, span, room_id if s.id == assignment.id else None)
            for s in sibs
        ]
    return [Placement(assignment, weekday, period_no, span, room_id)]


def check_conflict(
    db: Session,
    timetable: Timetable,
    assignment: CourseAssignment,
    weekday: int,
    period_no: int,
    span: int = 1,
    ignore_entry_ids: set[int] | None = None,
    room_id: int | None = None,
    daily_subject_cap: int | None = None,
) -> list[Conflict]:
    """檢查將 assignment 放到 (weekday, period_no) 是否違反硬約束。

    移動既有格位時傳 ignore_entry_ids(被搬動的那幾格),使其不與自己相衝。
    room_id 為格位指定場地(空=沿用配課場地)。回傳空清單表示可放。

    H10 的每日上限**必須與自動排課用同一個值**(學期的 constraint_config),
    否則同一張草稿會出現「自動排課排得出來、手動拖曳卻報違規」的雙軌判定。
    未指定時自動讀取該學期設定。
    """
    if daily_subject_cap is None:
        daily_subject_cap = load_config(db, timetable.semester_id).daily_subject_cap
    checker = _Checker(db, timetable, daily_subject_cap)
    placements = placements_for(db, assignment, weekday, period_no, span, room_id)
    return checker.check(placements, ignore_entry_ids or set())


def check_placements(
    db: Session,
    timetable: Timetable,
    placements: list[Placement],
    ignore_entry_ids: set[int],
) -> list[Conflict]:
    """一次檢查好幾格要放的位置(例:導師互換兩節課,v1.9.0)。

    被搬動的格位放進 ignore_entry_ids;每日上限與自動排課用同一個值。
    """
    cap = load_config(db, timetable.semester_id).daily_subject_cap
    return _Checker(db, timetable, cap).check(placements, ignore_entry_ids)
