"""CP-SAT 硬約束建模(architecture.md §3.2 H1–H10)。

**建模概念**

- 排課的最小單位是 *course*:單班配課各自一個;跑班群組整組一個(H7 同進同出)。
- 每個 course 依 `periods_per_week` 與 `block_rule` 拆成若干 **lesson**(節長 1 或連堂長度)。
- 每個 lesson 選一個 **起始節次候選**;候選只涵蓋「連續且皆為一般課」的區段(H5+H6),
  且已剔除任一授課教師不可排的時段(H4 以縮小定義域的方式處理,比加約束便宜)。
- `x[course, lesson, candidate]` 恰選一個 → 週節數守恆(H8)自動成立。
- `occ[course, cell]` 為該 course 是否佔用該格,連結到 x;等式(而非 ≤)同時保證
  同一 course 的兩個 lesson 不會壓在同一格。

H1/H2/H3 皆為「同一資源同時段至多一個」;跨節次表時「同時段」以牆鐘重疊判定(D7)。
場地一律互斥,容量不參與求解(D8)。
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from ortools.sat.python import cp_model

from app.solver.preflight import duplicate_group_teachers
from app.solver.problem import (
    MAX_WEIGHT,
    MORNING_END_MIN,
    AssignmentSpec,
    PeriodTableSpec,
    Problem,
    Slot,
    SolvedEntry,
    SolverConfig,
    UnitSpec,
    slots_overlap,
)
from app.solver.week_parity import PARITIES

logger = logging.getLogger(__name__)

Cell = tuple[int, int]  # (weekday, period_no)
# 軟約束的懲罰項:線性運算式,或常數 0(該項在此問題中無適用對象)
_Penalty = cp_model.LinearExpr | int

# 可放寬為軟約束的硬約束(M3-5 部分排課)。
# H1/H2/H3 不在此列:一位教師不能同時出現在兩間教室、一間教室不能同時容納兩班——
# 那是物理,不是政策。放寬它們只會產生一張沒有人能照著上課的課表。
RELAXABLE_CODES = ("H4", "H9", "H10")

RELAXABLE_NAMES = {
    "H4": "教師不可排時段",
    "H9": "鎖定的格位",
    "H10": "同班同科目每日節數上限",
}


class SolverInputError(Exception):
    """問題描述本身不合法(通常 pre-flight 應先攔下)。"""


@dataclass(frozen=True, slots=True)
class ConstraintTag:
    """一組硬約束的身分,用來在衝突定位時整組關掉。

    scope 刻意取「教學組長改得動的東西」:某位教師的不可排時段、某間場地的互斥、
    全校的每日科目上限——而不是「第 8371 條線性約束」。
    H9/H10 是全校一個開關,scope 即為學期。
    """

    code: str  # H1 / H2 / H3 / H4 / H9 / H10
    scope_type: str  # class / teacher / room / semester
    scope_id: int


@dataclass(frozen=True, slots=True)
class Relaxation:
    """部分排課:放寬選定的硬約束,並允許少數課務未排入。

    懲罰量級刻意拉開:未排入 ≫ 違反被放寬的約束 ≫ 軟約束。
    教學組長勾了「可放寬教師不可排時段」,意思就是「寧可讓老師委屈一節,
    也不要讓這門課排不進去」。
    """

    soft_codes: frozenset[str] = frozenset()
    allow_unplaced: bool = True
    unplaced_penalty: int = 10_000
    violation_penalty: int = 1_000

    def __post_init__(self) -> None:
        unknown = set(self.soft_codes) - set(RELAXABLE_CODES)
        if unknown:
            raise SolverInputError(
                f"這些硬約束不可放寬:{'、'.join(sorted(unknown))}"
                f"(可放寬的只有 {'、'.join(RELAXABLE_CODES)})"
            )
        # 量級必須嚴格遞減,否則 solver 會用「丟掉一節課」去換軟約束的分數。
        # 軟約束端的保證來自 problem.MAX_WEIGHT(見該處說明)。
        if not self.unplaced_penalty > self.violation_penalty > MAX_WEIGHT * 8:
            raise SolverInputError(
                "部分排課的懲罰量級必須是:未排入 > 放寬的硬約束 > 軟約束的最大總和"
            )

    def is_soft(self, code: str) -> bool:
        return code in self.soft_codes


@dataclass(frozen=True, slots=True)
class UnscheduledCourse:
    """部分排課下未能排入的課務。

    **以「排課單位」為一筆,不是以配課為一筆**(M6-3):跑班群組同時段開課,一個時段
    掉下來就是掉一節課;若對群組內每筆成員配課各記一次,「未排 N 節」會灌水成員數倍
    (5 個班的跑班掉 1 節會報成 5 節)。`assignment_ids` 保留群組內所有成員配課,
    供前端與後續處理定位。
    """

    assignment_ids: tuple[int, ...]
    subject_name: str
    class_names: tuple[str, ...]
    periods: int           # 未排入的節數(每個時段只算一次)
    reason: str = ""       # 完全排不下時的原因;solver 主動取捨掉的則留空

@dataclass(frozen=True, slots=True)
class SolveOptions:
    max_seconds: float = 600.0  # 預設 timeout 10 分鐘(architecture.md §3.3)
    workers: int = 8
    random_seed: int = 0


@dataclass(frozen=True, slots=True)
class SolveProgress:
    """每找到一個(更好的)解時回報。"""

    solutions: int
    objective: float
    elapsed: float


@dataclass(frozen=True, slots=True)
class SolveControl:
    """求解過程的觀測與中斷。

    CP-SAT 是 anytime solver:`should_stop()` 回 True 時停止搜尋並保留當下最佳解,
    不是丟棄結果。`on_tick` 由背景執行緒定期呼叫,即使長時間找不到新解也會回報
    (worker 據此送出心跳,前端才不會對著一個已死的工作程序永遠轉圈)。
    """

    on_progress: Callable[[SolveProgress], None] | None = None
    on_tick: Callable[[float], None] | None = None
    should_stop: Callable[[], bool] | None = None
    tick_seconds: float = 2.0


@dataclass(frozen=True, slots=True)
class SolveResult:
    status: str  # optimal / feasible / infeasible / unknown
    entries: tuple[SolvedEntry, ...]
    # 軟約束加權懲罰(越小越好);純硬約束模式為 0。
    # 與 report.SoftReport.total_penalty 尺度不同,見 report.py 說明。
    objective: float
    wall_time: float
    branches: int
    conflicts: int
    # 部分排課模式下未能排入的課務;一般模式恆為空(H8 週節數守恆是硬約束)
    unscheduled: tuple[UnscheduledCourse, ...] = ()

    @property
    def solved(self) -> bool:
        return self.status in ("optimal", "feasible")

    @property
    def unplaced_periods(self) -> int:
        return sum(u.periods for u in self.unscheduled)


@dataclass(frozen=True, slots=True)
class _Candidate:
    weekday: int
    period_no: int
    cells: tuple[Cell, ...]


@dataclass(frozen=True, slots=True)
class _Course:
    key: tuple[str, int]
    unit: UnitSpec
    assignments: tuple[AssignmentSpec, ...]
    table: PeriodTableSpec
    lengths: tuple[int, ...]  # 每個 lesson 的節長
    teacher_ids: frozenset[int]

    @property
    def subject_ids(self) -> frozenset[int]:
        return frozenset(a.subject_id for a in self.assignments)

    def weeks_of_teacher(self, teacher_id: int) -> frozenset[str]:
        """這位教師在這門課占用哪幾週:每週的課兩週都占;單雙週組只占他那一週。"""
        weeks: set[str] = set()
        for a in self.assignments:
            if teacher_id in a.teacher_ids:
                weeks |= {a.week_parity} if a.week_parity else set(PARITIES)
        return frozenset(weeks)


# ── 候選時段 ────────────────────────────────────────────────
def _runs(table: PeriodTableSpec) -> list[list[Slot]]:
    """節次表中「連續的一般課」區段。連堂只能落在同一個區段內(H6 不跨午休)。"""
    runs: list[list[Slot]] = []
    current: list[Slot] = []
    for slot in table.slots:
        if current and current[-1].weekday == slot.weekday and (
            current[-1].period_no + 1 == slot.period_no
        ):
            current.append(slot)
        else:
            if current:
                runs.append(current)
            current = [slot]
    if current:
        runs.append(current)
    return runs


def _candidates(
    table: PeriodTableSpec, length: int, forbidden: frozenset[Cell]
) -> list[_Candidate]:
    out: list[_Candidate] = []
    for run in _runs(table):
        for i in range(len(run) - length + 1):
            cells = tuple(s.key for s in run[i : i + length])
            if any(c in forbidden for c in cells):
                continue  # H4:任一授課教師不可排 → 直接不進定義域
            out.append(_Candidate(run[i].weekday, run[i].period_no, cells))
    return out


def _lengths(a: AssignmentSpec) -> tuple[int, ...]:
    out: list[int] = []
    for b in a.blocks:
        out.extend([b.size] * b.count)
    out.extend([1] * (a.periods_per_week - a.block_periods))
    return tuple(out)


def _build_courses(problem: Problem) -> list[_Course]:
    courses: list[_Course] = []
    for unit in problem.units.values():
        members = [a for a in problem.assignments if a.unit_id == unit.id]
        if not members:
            continue
        table = problem.table_of(members[0])
        if table is None:
            raise SolverInputError(f"排課單位「{unit.name}」的班級沒有節次表")
        # 建群組時會擋節次表不一致,但事後改班級的節次表不會(v1.9.3 起「某些年級幾節不排課」
        # 靠改班級的節次表,更容易遇到)。群組照第一班的節次表排,別班可能被排進自己不排課的節次。
        classes = [problem.classes[cid] for cid in unit.class_ids]
        if len({c.period_table_id for c in classes}) > 1:
            names = "、".join(
                f"{c.name}({problem.tables[c.period_table_id].name})"
                if c.period_table_id in problem.tables else c.name
                for c in classes
            )
            raise SolverInputError(
                f"跑班群組「{unit.name}」的班級用了不同的節次表:{names}。"
                "請到「班級」把這幾班改成同一套節次表"
            )

        if unit.is_bundle:
            shapes = {(a.periods_per_week, a.blocks) for a in members}
            if len(shapes) > 1:
                kind = "單雙週組" if unit.is_alternate else "跑班群組"
                raise SolverInputError(
                    f"{kind}「{unit.name}」的各門課節數/連堂結構不一致,無法同時段開課"
                )
            # 下面把群組的教師合併成集合,重複的人會被當成一次——H2 就看不出他同一節上兩堂
            for tid, count in duplicate_group_teachers(members).items():
                teacher = problem.teachers.get(tid)
                raise SolverInputError(
                    f"跑班群組「{unit.name}」裡,教師{teacher.name if teacher else tid} 有 "
                    f"{count} 筆配課,同一節無法上 {count} 堂課"
                )
            courses.append(_Course(
                key=("unit", unit.id), unit=unit, assignments=tuple(members), table=table,
                lengths=_lengths(members[0]),
                teacher_ids=frozenset(t for a in members for t in a.teacher_ids),
            ))
        else:
            for a in members:
                courses.append(_Course(
                    key=("assignment", a.id), unit=unit, assignments=(a,), table=table,
                    lengths=_lengths(a), teacher_ids=frozenset(a.teacher_ids),
                ))
    return courses


def _candidate_rooms(problem: Problem, a: AssignmentSpec) -> list[int]:
    return [
        r.id
        for r in problem.rooms.values()
        if r.room_type == a.required_room_type
        and (not r.subject_ids or a.subject_id in r.subject_ids)
    ]


class _Model:
    """三種建模模式共用一份程式碼,差別只在「一條硬約束怎麼掛上去」。

    - 一般:全部硬約束照常加入。
    - disabled:指定的幾組硬約束**整組不加**。衝突定位靠反覆重建這樣的模型來
      驗證「關掉這一項是不是就有解了」。刻意不用 CP-SAT 的 assumption 機制:
      assumption literal 會讓 presolve 認不出「N 節課塞進 M 格」的鴿籠結構,
      同一個問題從 0.8 秒證完變成 60 秒證不完(見 conflict_explainer.py 說明)。
    - relax:選定的類別改為高權重懲罰項,並允許 lesson 不排入(部分排課)。
      放寬 H4 時不能預先把不可排時段從候選剔除,改為顯式懲罰 `occ`。
    """

    def __init__(
        self,
        problem: Problem,
        config: SolverConfig,
        *,
        disabled: frozenset[ConstraintTag] = frozenset(),
        relax: Relaxation | None = None,
    ) -> None:
        if disabled and relax is not None:
            raise SolverInputError("衝突定位與部分排課不可同時啟用")
        self.problem = problem
        self.config = config
        self.cap = config.daily_subject_cap
        self.disabled = disabled
        self.relax = relax
        self.m = cp_model.CpModel()
        self.courses = _build_courses(problem)

        self.cands: dict[tuple[int, int], list[_Candidate]] = {}  # (ci, li) → 候選
        self.x: dict[tuple[int, int], list[cp_model.IntVar]] = {}
        self.occ: dict[tuple[int, Cell], cp_model.IntVar] = {}
        self.y: dict[tuple[int, int], cp_model.IntVar] = {}  # (assignment_id, room_id)
        self.drop: dict[tuple[int, int], cp_model.IntVar] = {}  # (ci, li) → 未排入
        # ci → 該課完全無處可排的原因(部分排課下不 raise,列入未排清單並註明,M6-3)
        self.blocked: dict[int, str] = {}
        self.relaxed: list[_Penalty] = []  # 被放寬的硬約束轉成的懲罰項
        # 教師是否在某節次上課;依星期分組並按牆鐘時間排序(算連續授課與空堂用)
        self.teacher_day: dict[int, dict[int, list[tuple[Slot, cp_model.IntVar]]]] = {}
        self.has_objective = False

        self._make_lesson_vars()
        self._make_room_vars()
        self._h1_class()
        self._h2_teacher()
        self._h3_room()
        self._h4_unavailable()
        self._h10_daily_cap()
        self._h9_locked()

        self._make_teacher_busy()
        self._objective()
        self._hints()

    # ── 模式開關 ────────────────────────
    @property
    def _h4_is_soft(self) -> bool:
        """放寬 H4:不可排時段不再剔除候選,改為可被違反的懲罰項。"""
        return self.relax is not None and self.relax.is_soft("H4")

    def _is_soft(self, code: str) -> bool:
        return self.relax is not None and self.relax.is_soft(code)

    def _off(self, code: str, scope_type: str, scope_id: int) -> bool:
        return ConstraintTag(code, scope_type, scope_id) in self.disabled

    # ── 變數 ────────────────────────────
    def _forbidden(self, course: _Course) -> frozenset[Cell]:
        if self._h4_is_soft:
            return frozenset()  # 改由 _h4_unavailable 表達為懲罰
        cells: set[Cell] = set()
        for tid in course.teacher_ids:
            teacher = self.problem.teachers.get(tid)
            if teacher and not self._off("H4", "teacher", tid):
                cells |= set(teacher.unavailable)
        return frozenset(cells)

    def _make_lesson_vars(self) -> None:
        allow_drop = self.relax is not None and self.relax.allow_unplaced
        for ci, course in enumerate(self.courses):
            forbidden = self._forbidden(course)
            covering: dict[Cell, list[cp_model.IntVar]] = {}
            pos_by_length: dict[int, list[tuple[int, cp_model.IntVar]]] = {}

            for li, length in enumerate(course.lengths):
                cands = _candidates(course.table, length, forbidden)
                if not cands:
                    reason = (
                        f"找不到任何可排的 {length} 連堂時段"
                        "(節次表或教師不可排時段過於嚴格)"
                    )
                    if not allow_drop:
                        raise SolverInputError(
                            f"「{course.assignments[0].subject_name}」{reason}"
                        )
                    # 部分排課的承諾就是「排不下的列清單、其他照排」。這門課完全被擋死
                    # (例如協同教學的兩位教師不可排時段剛好蓋滿整週),不能因此讓整鍋
                    # 部分排課失敗——那正是使用者最需要它的時候(M6-3)。
                    self._force_drop(ci, li, reason)
                    continue
                xs = [self.m.new_bool_var(f"x{ci}_{li}_{k}") for k in range(len(cands))]
                if allow_drop:
                    # H8 放寬:排入一格,或整節不排入(計入未排清單)
                    d = self.m.new_bool_var(f"d{ci}_{li}")
                    self.m.add(sum(xs) + d == 1)
                    self.drop[(ci, li)] = d
                else:
                    self.m.add_exactly_one(xs)  # H8:每個 lesson 恰排一次
                self.cands[(ci, li)] = cands
                self.x[(ci, li)] = xs
                for xv, cand in zip(xs, cands, strict=True):
                    for cell in cand.cells:
                        covering.setdefault(cell, []).append(xv)

                pos = self.m.new_int_var(0, len(cands) - 1, f"p{ci}_{li}")
                self.m.add(pos == sum(k * xs[k] for k in range(len(cands))))
                pos_by_length.setdefault(length, []).append((li, pos))

            self._break_symmetry(ci, pos_by_length)

            for slot in course.table.slots:
                o = self.m.new_bool_var(f"o{ci}_{slot.weekday}_{slot.period_no}")
                # 等式:同一 course 的兩個 lesson 不得壓在同一格(sum=2 直接不可行)
                self.m.add(o == sum(covering.get(slot.key, [])))
                self.occ[(ci, slot.key)] = o

    def _force_drop(self, ci: int, li: int, reason: str) -> None:
        """這一節完全無處可排:建一個恆為 1 的 drop 變數,把它送進未排清單。

        不建 x/pos 變數(候選為空,位置變數無意義);占用式(occ)自然不含它。
        懲罰照計(每節 10000),只是變成常數項——不影響最佳化,但讓目標值誠實。
        """
        d = self.m.new_bool_var(f"d{ci}_{li}")
        self.m.add(d == 1)
        self.drop[(ci, li)] = d
        self.cands[(ci, li)] = []
        self.x[(ci, li)] = []
        self.blocked[ci] = reason

    def _break_symmetry(
        self, ci: int, pos_by_length: dict[int, list[tuple[int, cp_model.IntVar]]]
    ) -> None:
        """同長度的 lesson 可互換 → 強制遞增以消除對稱性(候選依時間排序)。

        部分排課下位置變數對「未排入」的 lesson 無意義(恆為 0),故只在兩者都排入時
        比較;並要求未排入的 lesson 一律是後面幾個,否則 n 個 lesson 少排 1 節
        會有 n 種等價寫法。
        """
        for items in pos_by_length.values():
            for (li_a, pa), (li_b, pb) in zip(items, items[1:], strict=False):
                drop_a, drop_b = self.drop.get((ci, li_a)), self.drop.get((ci, li_b))
                if drop_a is None or drop_b is None:
                    self.m.add(pa < pb)
                else:
                    self.m.add(drop_a <= drop_b)
                    self.m.add(pa < pb).only_enforce_if(drop_b.negated())

    def _make_room_vars(self) -> None:
        for course in self.courses:
            for a in course.assignments:
                if a.room_id is not None or not a.required_room_type:
                    continue
                rooms = _candidate_rooms(self.problem, a)
                if not rooms:
                    raise SolverInputError(
                        f"「{a.subject_name}」需要 {a.required_room_type} 類型場地,但學期內沒有"
                    )
                ys = [self.m.new_bool_var(f"y{a.id}_{rid}") for rid in rooms]
                self.m.add_exactly_one(ys)  # 一門課整學期固定一間教室
                for rid, yv in zip(rooms, ys, strict=True):
                    self.y[(a.id, rid)] = yv

    # ── 硬約束 ──────────────────────────
    def _courses_of_class(self, class_id: int) -> list[int]:
        return [
            ci for ci, c in enumerate(self.courses) if class_id in c.unit.class_ids
        ]

    def _h1_class(self) -> None:
        for cls in self.problem.classes.values():
            cis = self._courses_of_class(cls.id)
            if len(cis) < 2 or self._off("H1", "class", cls.id):
                continue
            table = self.problem.tables[cls.period_table_id]
            for slot in table.slots:
                self.m.add_at_most_one(self.occ[(ci, slot.key)] for ci in cis)

    def _resource_at_most_one(
        self, entries: list[tuple[int, Slot, cp_model.IntVar]]
    ) -> None:
        """同一資源(教師/場地)在同時段至多一個佔用。

        entries 為 (table_id, slot, literal)。同表同節次 → 直接互斥;
        跨表則兩兩比對牆鐘重疊(D7)。單一節次表的學校完全走前者,零額外成本。
        """
        by_key: dict[tuple[int, int, int], list[cp_model.IntVar]] = {}
        slot_of: dict[tuple[int, int, int], tuple[int, Slot]] = {}
        for table_id, slot, lit in entries:
            key = (table_id, slot.weekday, slot.period_no)
            by_key.setdefault(key, []).append(lit)
            slot_of[key] = (table_id, slot)

        for lits in by_key.values():
            if len(lits) > 1:
                self.m.add_at_most_one(lits)

        keys = list(by_key)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                ta, sa = slot_of[keys[i]]
                tb, sb = slot_of[keys[j]]
                if ta == tb:
                    continue
                if slots_overlap(sa, sb, same_table=False):
                    self.m.add_at_most_one(by_key[keys[i]] + by_key[keys[j]])

    def _h2_teacher(self) -> None:
        """教師同一時段至多一堂課。

        單雙週組(v1.3.0)的教師只在他那一週有課:單週在 701、雙週在 702 的同一節不算衝堂。
        做法是把「同一時段」分成單週、雙週兩條線各自互斥;每週的課兩條線都占。
        沒有任何單雙週課的教師只建一條線,與 v1.2 完全相同。
        """
        for teacher_id in self.problem.teachers:
            if self._off("H2", "teacher", teacher_id):
                continue
            items: list[tuple[frozenset[str], tuple[int, Slot, cp_model.IntVar]]] = []
            for ci, course in enumerate(self.courses):
                if teacher_id not in course.teacher_ids:
                    continue
                weeks = course.weeks_of_teacher(teacher_id)
                for slot in course.table.slots:
                    items.append((weeks, (course.table.id, slot, self.occ[(ci, slot.key)])))
            self._resource_by_week(items)

    def _resource_by_week(
        self, items: list[tuple[frozenset[str], tuple[int, Slot, cp_model.IntVar]]]
    ) -> None:
        """依週別建互斥:全部都是每週的課(沒有單雙週)時只建一次,與 v1.2 相同。"""
        if not items:
            return
        if all(len(weeks) == len(PARITIES) for weeks, _ in items):
            self._resource_at_most_one([item for _, item in items])
            return
        for week in PARITIES:
            line = [item for weeks, item in items if week in weeks]
            if line:
                self._resource_at_most_one(line)

    def _h4_unavailable(self) -> None:
        """教師不可排時段。

        一般模式已在候選階段剔除(比加約束便宜),整組關掉也只是不剔除;
        只有「放寬 H4」的部分排課才需要把它表達成可以被違反的懲罰項。
        """
        if not self._h4_is_soft or self.relax is None:
            return
        for tid, teacher in self.problem.teachers.items():
            if not teacher.unavailable:
                continue
            lits = [
                self.occ[(ci, cell)]
                for ci, course in enumerate(self.courses)
                if tid in course.teacher_ids
                for cell in teacher.unavailable
                if (ci, cell) in self.occ
            ]
            if lits:
                self.relaxed.append(self.relax.violation_penalty * sum(lits))

    def _h3_room(self) -> None:
        """場地互斥(D8:容量不參與求解)。未綁定場地者由引擎在候選教室中挑一間。"""
        rooms_of_assignment: dict[int, list[int]] = {}
        for a_id, rid in self.y:
            rooms_of_assignment.setdefault(a_id, []).append(rid)

        # 單雙週組的課只在單週或雙週用教室(v1.3.0),所以和教師一樣分兩條線互斥
        by_room: dict[int, list[tuple[frozenset[str], tuple[int, Slot, cp_model.IntVar]]]] = {}
        for ci, course in enumerate(self.courses):
            for a in course.assignments:
                weeks = frozenset({a.week_parity} if a.week_parity else PARITIES)
                for slot in course.table.slots:
                    o = self.occ[(ci, slot.key)]
                    if a.room_id is not None:
                        by_room.setdefault(a.room_id, []).append(
                            (weeks, (course.table.id, slot, o)))
                        continue
                    for rid in rooms_of_assignment.get(a.id, []):
                        yv = self.y[(a.id, rid)]
                        # z = o AND y:這一格是否真的用到這間教室
                        z = self.m.new_bool_var(f"z{a.id}_{rid}_{slot.weekday}_{slot.period_no}")
                        self.m.add(z <= o)
                        self.m.add(z <= yv)
                        self.m.add(z >= o + yv - 1)
                        by_room.setdefault(rid, []).append((weeks, (course.table.id, slot, z)))

        for rid, items in by_room.items():
            if not self._off("H3", "room", rid):
                self._resource_by_week(items)

    def _h10_daily_cap(self) -> None:
        """同班同科目每日單節數上限;連堂是一次上完的整塊,不計入。"""
        if self._off("H10", "semester", self.problem.semester_id):
            return
        soft = self._is_soft("H10")
        for cls in self.problem.classes.values():
            cis = self._courses_of_class(cls.id)
            subjects = {sid for ci in cis for sid in self.courses[ci].subject_ids}
            for subject_id in subjects:
                for weekday in range(1, self.problem.tables[cls.period_table_id].num_weekdays + 1):
                    lits: list[cp_model.IntVar] = []
                    for ci in cis:
                        course = self.courses[ci]
                        if subject_id not in course.subject_ids:
                            continue
                        for li, length in enumerate(course.lengths):
                            if length != 1:
                                continue
                            for xv, cand in zip(
                                self.x[(ci, li)], self.cands[(ci, li)], strict=True
                            ):
                                if cand.weekday == weekday:
                                    lits.append(xv)
                    if len(lits) <= self.cap:
                        continue  # 一天內根本放不了那麼多節,約束恆成立
                    if soft and self.relax is not None:
                        over = self.m.new_int_var(
                            0, len(lits), f"r10_{cls.id}_{subject_id}_{weekday}"
                        )
                        self.m.add(over >= sum(lits) - self.cap)
                        self.relaxed.append(self.relax.violation_penalty * over)
                    else:
                        self.m.add(sum(lits) <= self.cap)

    def _course_of_assignment(self) -> dict[int, int]:
        return {
            a.id: ci
            for ci, course in enumerate(self.courses)
            for a in course.assignments
        }

    def _hints(self) -> None:
        """把來源草稿「未鎖定」的格位餵成求解提示(AddHint)。

        重排時盡量少動已排好的課——教學組長不會想看到整張表被打散。
        提示是軟的:CP-SAT 會把不可行的提示直接丟掉,不影響正確性。
        鎖定的格位已由 _h9_locked 硬性固定,但一併提示可讓 lesson 編號對齊。
        """
        if not self.problem.fixed_entries:
            return
        course_of = self._course_of_assignment()

        # (course, 節長) → 該長度的既有格位,依時間排序;對稱性約束要求 lesson 位置遞增
        by_course_len: dict[tuple[int, int], set[tuple[int, int]]] = {}
        for f in self.problem.fixed_entries:
            ci = course_of.get(f.assignment_id)
            if ci is None:
                continue
            by_course_len.setdefault((ci, f.span), set()).add((f.weekday, f.period_no))

        for (ci, span), cells in by_course_len.items():
            lessons = [li for li, length in enumerate(self.courses[ci].lengths) if length == span]
            for li, cell in zip(lessons, sorted(cells), strict=False):
                cands = self.cands[(ci, li)]
                idx = next(
                    (k for k, c in enumerate(cands) if (c.weekday, c.period_no) == cell), None
                )
                if idx is not None:
                    self.m.add_hint(self.x[(ci, li)][idx], 1)

    def _h9_locked(self) -> None:
        """鎖定的格位必須維持原位。

        不指定「哪一個 lesson」佔住該格(同長度的 lesson 可互換,綁死會與對稱性
        約束打架),只要求「該長度的 lesson 中恰有一個排在這裡」。
        """
        if self._off("H9", "semester", self.problem.semester_id):
            return
        course_of = self._course_of_assignment()
        pinned: set[tuple[int, int, int, int]] = set()
        for f in self.problem.fixed_entries:
            if not f.locked or f.assignment_id not in course_of:
                continue
            ci = course_of[f.assignment_id]
            key = (ci, f.weekday, f.period_no, f.span)
            if key in pinned:
                continue  # 跑班群組:多筆兄弟格位對應同一個 course
            pinned.add(key)

            lits: list[cp_model.IntVar] = []
            for li, length in enumerate(self.courses[ci].lengths):
                if length != f.span:
                    continue
                for xv, cand in zip(self.x[(ci, li)], self.cands[(ci, li)], strict=True):
                    if (cand.weekday, cand.period_no) == (f.weekday, f.period_no):
                        lits.append(xv)
            relax = self.relax if self._is_soft("H9") else None
            if not lits:
                if relax is not None:
                    continue  # 放寬鎖定:這一格本來就排不進去,當作搬走(v1.8.2)
                raise SolverInputError(
                    f"鎖定的格位(配課 {f.assignment_id} 週{f.weekday} 第 {f.period_no} 格,"
                    f"{f.span} 節)不是合法的排課位置"
                )
            if relax is not None:
                # 放寬:允許這一格被搬走,但代價高昂
                moved = self.m.new_bool_var(f"r9_{f.assignment_id}_{f.weekday}_{f.period_no}")
                self.m.add(sum(lits) + moved == 1)
                self.relaxed.append(relax.violation_penalty * moved)
                continue

            self.m.add(sum(lits) == 1)
            if f.room_id is not None and (f.assignment_id, f.room_id) in self.y:
                self.m.add(self.y[(f.assignment_id, f.room_id)] == 1)

    # ── 軟約束(architecture.md §3.2 S1–S8)────────────────
    def _make_teacher_busy(self) -> None:
        """teacher_day[t][weekday] = [(節次, 該教師是否在此上課), …],依牆鐘時間排序。"""
        if not self.config.weights or not any(self.config.weights.values()):
            return  # 只有軟約束用得到;純可行性模型不必建這些變數
        for tid in self.problem.teachers:
            per_cell: dict[tuple[int, int, int], tuple[Slot, list[cp_model.IntVar]]] = {}
            for ci, course in enumerate(self.courses):
                if tid not in course.teacher_ids:
                    continue
                for slot in course.table.slots:
                    key = (course.table.id, slot.weekday, slot.period_no)
                    per_cell.setdefault(key, (slot, []))[1].append(self.occ[(ci, slot.key)])

            by_day: dict[int, list[tuple[Slot, cp_model.IntVar]]] = {}
            for (_table_id, weekday, period_no), (slot, lits) in per_cell.items():
                if len(lits) == 1:
                    busy = lits[0]  # 只教一門課的那一格,占用變數本身就是「是否上課」
                else:
                    busy = self.m.new_bool_var(f"b{tid}_{weekday}_{period_no}")
                    self.m.add(busy == sum(lits))  # H2 已保證至多一個為 1
                by_day.setdefault(weekday, []).append((slot, busy))

            for day in by_day.values():
                day.sort(key=lambda p: (p[0].start_min or 0, p[0].period_no))
            self.teacher_day[tid] = by_day

    def _objective(self) -> None:
        cfg = self.config
        terms: list[_Penalty] = list(self.relaxed)
        if self.relax is not None and self.drop:
            terms.append(self.relax.unplaced_penalty * sum(self.drop.values()))

        def add(code: str, expr: _Penalty) -> None:
            weight = cfg.weight(code)
            if weight:
                terms.append(weight * expr)

        s1_avoid, s1_prefer, unmet_by_teacher = self._s1_preferences()
        add("S1", s1_avoid)
        if cfg.enabled("S1") and s1_prefer is not None:
            terms.append(-cfg.weight("S1") * s1_prefer)  # 偏好達成 = 負懲罰

        add("S2", self._s2_spread())
        add("S3", self._s3_daily_load())
        add("S4", self._s4_gaps())
        add("S5", self._s5_major_in_morning())
        add("S6", self._s6_consecutive())
        add("S7", self._s7_homeroom_first_period())
        add("S8", self._s8_fairness(unmet_by_teacher))

        if terms:
            self.m.minimize(sum(terms))
            self.has_objective = True

    def _s1_preferences(self) -> tuple[_Penalty, _Penalty | None, dict[int, list[cp_model.IntVar]]]:
        """avoid 節次扣分、prefer 節次加分;順帶回傳每位教師的未達成數供 S8 使用。"""
        avoid_terms: list[cp_model.IntVar] = []
        prefer_terms: list[cp_model.IntVar] = []
        unmet: dict[int, list[cp_model.IntVar]] = {}
        for tid, by_day in self.teacher_day.items():
            teacher = self.problem.teachers[tid]
            if not teacher.has_preferences:
                continue
            for day in by_day.values():
                for slot, busy in day:
                    if slot.key in teacher.avoid:
                        avoid_terms.append(busy)
                        unmet.setdefault(tid, []).append(busy)
                    elif slot.key in teacher.prefer:
                        prefer_terms.append(busy)
        return (
            sum(avoid_terms) if avoid_terms else 0,
            sum(prefer_terms) if prefer_terms else None,
            unmet,
        )

    def _s2_spread(self) -> _Penalty:
        """同班同科目同日超過 1 節的部分計為懲罰(連堂不計,本來就是同一天上完)。"""
        extras: list[cp_model.IntVar] = []
        for cls in self.problem.classes.values():
            cis = self._courses_of_class(cls.id)
            table = self.problem.tables[cls.period_table_id]
            subjects = {sid for ci in cis for sid in self.courses[ci].subject_ids}
            for subject_id in subjects:
                for weekday in range(1, table.num_weekdays + 1):
                    lits = self._single_lesson_lits(cis, subject_id, weekday)
                    if len(lits) < 2:
                        continue
                    extra = self.m.new_int_var(
                        0, len(lits) - 1, f"s2_{cls.id}_{subject_id}_{weekday}"
                    )
                    self.m.add(extra >= sum(lits) - 1)
                    extras.append(extra)
        return sum(extras) if extras else 0

    def _single_lesson_lits(
        self, cis: list[int], subject_id: int, weekday: int
    ) -> list[cp_model.IntVar]:
        lits: list[cp_model.IntVar] = []
        for ci in cis:
            course = self.courses[ci]
            if subject_id not in course.subject_ids:
                continue
            for li, length in enumerate(course.lengths):
                if length != 1:
                    continue
                for xv, cand in zip(self.x[(ci, li)], self.cands[(ci, li)], strict=True):
                    if cand.weekday == weekday:
                        lits.append(xv)
        return lits

    def _s3_daily_load(self) -> _Penalty:
        overs: list[cp_model.IntVar] = []
        for tid, by_day in self.teacher_day.items():
            for weekday, day in by_day.items():
                over = self.m.new_int_var(0, len(day), f"s3_{tid}_{weekday}")
                self.m.add(over >= sum(b for _s, b in day) - self.config.teacher_daily_max)
                overs.append(over)
        return sum(overs) if overs else 0

    def _s4_gaps(self) -> _Penalty:
        """零碎空堂 = (最後一節 − 第一節 + 1) − 當日節數。目標函數會把 first/last 壓緊。"""
        gaps: list[cp_model.IntVar] = []
        for tid, by_day in self.teacher_day.items():
            for weekday, day in by_day.items():
                n = len(day)
                if n < 3:  # 少於 3 格不可能出現中間的空堂
                    continue
                first = self.m.new_int_var(0, n - 1, f"f{tid}_{weekday}")
                last = self.m.new_int_var(0, n - 1, f"l{tid}_{weekday}")
                for i, (_slot, busy) in enumerate(day):
                    self.m.add(first <= i).only_enforce_if(busy)
                    self.m.add(last >= i).only_enforce_if(busy)
                gap = self.m.new_int_var(0, n, f"s4_{tid}_{weekday}")
                self.m.add(gap >= last - first + 1 - sum(b for _s, b in day))
                gaps.append(gap)
        return sum(gaps) if gaps else 0

    def _s5_major_in_morning(self) -> _Penalty:
        afternoon: list[cp_model.IntVar] = []
        for ci, course in enumerate(self.courses):
            if not any(a.subject_is_major for a in course.assignments):
                continue
            for slot in course.table.slots:
                if slot.start_min is not None and slot.start_min >= MORNING_END_MIN:
                    afternoon.append(self.occ[(ci, slot.key)])
        return sum(afternoon) if afternoon else 0

    def _s6_consecutive(self) -> _Penalty:
        """任何 (上限+1) 節的連續視窗中,上課節數不得超過上限;超出部分計為懲罰。"""
        window = self.config.teacher_consecutive_max + 1
        excesses: list[cp_model.IntVar] = []
        for tid, by_day in self.teacher_day.items():
            for weekday, day in by_day.items():
                for i in range(len(day) - window + 1):
                    chunk = [b for _s, b in day[i : i + window]]
                    excess = self.m.new_int_var(0, 1, f"s6_{tid}_{weekday}_{i}")
                    self.m.add(excess >= sum(chunk) - self.config.teacher_consecutive_max)
                    excesses.append(excess)
        return sum(excesses) if excesses else 0

    def _s7_homeroom_first_period(self) -> _Penalty:
        misses: list[cp_model.IntVar] = []
        for cls in self.problem.classes.values():
            tid = cls.homeroom_teacher_id
            if tid is None:
                continue
            table = self.problem.tables[cls.period_table_id]
            cis = [
                ci for ci in self._courses_of_class(cls.id)
                if tid in self.courses[ci].teacher_ids
            ]
            if not cis:
                continue  # 導師沒教這個班 → 這條軟約束無從滿足,不列入懲罰
            for weekday in range(1, table.num_weekdays + 1):
                day = table.slots_on(weekday)
                if not day:
                    continue
                lits = [self.occ[(ci, day[0].key)] for ci in cis]
                miss = self.m.new_bool_var(f"s7_{cls.id}_{weekday}")
                self.m.add(miss == 1 - sum(lits))
                misses.append(miss)
        return sum(misses) if misses else 0

    def _s8_fairness(self, unmet: dict[int, list[cp_model.IntVar]]) -> _Penalty:
        """最差者優先:壓低「偏好未達成最多的那位教師」的未達成節數。"""
        if not unmet:
            return 0
        worst = self.m.new_int_var(0, max(len(v) for v in unmet.values()), "s8_worst")
        for lits in unmet.values():
            self.m.add(worst >= sum(lits))
        return worst

    # ── 取解 ────────────────────────────
    def extract(
        self, solver: cp_model.CpSolver
    ) -> tuple[tuple[SolvedEntry, ...], tuple[UnscheduledCourse, ...]]:
        locked = {
            (f.assignment_id, f.weekday, f.period_no, f.span)
            for f in self.problem.fixed_entries
            if f.locked
        }
        rooms_of: dict[int, int] = {}
        for (a_id, rid), yv in self.y.items():
            if solver.value(yv):
                rooms_of[a_id] = rid

        out: list[SolvedEntry] = []
        # 未排節數以「排課單位(ci)」計:跑班群組同時段開課,掉一個時段就是掉一節課,
        # 不是掉「成員班級數」節(M6-3;先前按配課逐筆記,5 班跑班會報成 5 節)
        unplaced: dict[int, int] = {}
        for ci, course in enumerate(self.courses):
            for li, length in enumerate(course.lengths):
                cands = self.cands[(ci, li)]
                xs = self.x[(ci, li)]
                chosen = next(
                    (c for c, xv in zip(cands, xs, strict=True) if solver.value(xv)), None
                )
                if chosen is None:  # 部分排課:這一節沒排進去
                    unplaced[ci] = unplaced.get(ci, 0) + length
                    continue
                span = len(chosen.cells)
                for a in course.assignments:
                    room_id = a.room_id if a.room_id is not None else rooms_of.get(a.id)
                    key = (a.id, chosen.weekday, chosen.period_no, span)
                    out.append(SolvedEntry(
                        assignment_id=a.id, weekday=chosen.weekday,
                        period_no=chosen.period_no, span=span, room_id=room_id,
                        locked=key in locked,
                    ))
        out.sort(key=lambda e: (e.weekday, e.period_no, e.assignment_id))
        return tuple(out), self._unscheduled(unplaced)

    def _unscheduled(self, unplaced: dict[int, int]) -> tuple[UnscheduledCourse, ...]:
        """把「哪個排課單位少排幾節」翻成人看得懂的清單(每個單位一筆)。"""
        out = []
        for ci, periods in unplaced.items():
            course = self.courses[ci]
            class_names = sorted(
                self.problem.classes[cid].name for cid in course.unit.class_ids
            )
            # 跑班群組是「多門選修同時段開」,一筆 _Course 含多門課;只印第一門會誤導
            subjects = sorted({a.subject_name for a in course.assignments})
            out.append(UnscheduledCourse(
                assignment_ids=tuple(a.id for a in course.assignments),
                subject_name="、".join(subjects),
                class_names=tuple(class_names),
                periods=periods,
                reason=self.blocked.get(ci, ""),
            ))
        out.sort(key=lambda u: (-u.periods, u.subject_name, u.assignment_ids))
        return tuple(out)


_STATUS = {
    cp_model.OPTIMAL: "optimal",
    cp_model.FEASIBLE: "feasible",
    cp_model.INFEASIBLE: "infeasible",
    cp_model.MODEL_INVALID: "invalid",
    cp_model.UNKNOWN: "unknown",
}


def solve(
    problem: Problem,
    options: SolveOptions | None = None,
    *,
    config: SolverConfig | None = None,
    control: SolveControl | None = None,
    relax: Relaxation | None = None,
) -> SolveResult:
    """求解一份完整課表:硬約束必須全滿足,軟約束以加權目標最小化。

    CP-SAT 是 anytime solver——逾時或被要求提前結束時,仍回傳當下最佳解
    (status=feasible)。config 給 `SolverConfig.hard_only()` 即退化為純可行性問題。
    control 提供進度回報與中斷(M3-4 的 worker 據此送心跳、實作「提前結束」)。

    給定 `relax` 即進入**部分排課**:放寬選定的硬約束、允許少數課務未排入,
    因此永遠有解(最差是整張表空著)。未排入的課務列在 `result.unscheduled`。
    """
    options = options or SolveOptions()
    config = config or SolverConfig()
    built = _Model(problem, config, relax=relax)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = options.max_seconds
    solver.parameters.num_workers = options.workers
    solver.parameters.random_seed = options.random_seed

    callback = None
    if control and (control.on_progress or control.should_stop):
        callback = _SolutionCallback(control, built.has_objective)

    watcher = _Watcher(solver, control) if control else None
    if watcher:
        watcher.start()
    try:
        status = solver.solve(built.m, callback) if callback else solver.solve(built.m)
    finally:
        if watcher:
            watcher.stop()

    entries: tuple[SolvedEntry, ...] = ()
    unscheduled: tuple[UnscheduledCourse, ...] = ()
    objective = 0.0
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        entries, unscheduled = built.extract(solver)
        objective = solver.objective_value if built.has_objective else 0.0

    return SolveResult(
        status=_STATUS.get(status, "unknown"),
        entries=entries,
        objective=objective,
        wall_time=solver.wall_time,
        branches=solver.num_branches,
        conflicts=solver.num_conflicts,
        unscheduled=unscheduled,
    )


# ── 無解衝突定位(M3-5)──────────────────────────────────────
def check_feasibility(
    problem: Problem,
    *,
    config: SolverConfig | None = None,
    disabled: frozenset[ConstraintTag] = frozenset(),
    max_seconds: float = 10.0,
    workers: int = 8,
) -> str:
    """關掉 `disabled` 這幾組硬約束後,課表排得出來嗎?

    回傳 feasible / infeasible / unknown。不建目標函數——衝突定位只問可行性,
    軟約束只會拖慢證明無解的速度。

    建模階段就攔下的情形(例:某門課完全找不到可排時段)本身就是「排不出來」,
    視為 infeasible 而不是錯誤——但**訊息一定要留下來**:不記的話,未來任何建模 bug
    都會偽裝成「這份資料無解」,查都無從查起(M6-3 順手修的 Backlog 項)。
    """
    config = (config or SolverConfig()).without_soft()
    try:
        built = _Model(problem, config, disabled=disabled)
    except SolverInputError as exc:
        logger.info("可行性探測於建模階段判定無解:%s", exc)
        return "infeasible"

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_seconds
    solver.parameters.num_workers = workers
    status = solver.solve(built.m)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return "feasible"
    if status == cp_model.INFEASIBLE:
        return "infeasible"
    return "unknown"


class _SolutionCallback(cp_model.CpSolverSolutionCallback):
    def __init__(self, control: SolveControl, has_objective: bool) -> None:
        super().__init__()
        self._control = control
        self._has_objective = has_objective
        self._count = 0

    def on_solution_callback(self) -> None:
        self._count += 1
        if self._control.on_progress:
            self._control.on_progress(SolveProgress(
                solutions=self._count,
                objective=self.objective_value if self._has_objective else 0.0,
                elapsed=self.wall_time,
            ))
        if self._control.should_stop and self._control.should_stop():
            self.stop_search()  # 保留當下最佳解,不是丟棄


class _Watcher:
    """背景執行緒:定期送出心跳,並在被要求停止時中斷搜尋。

    只靠 solution callback 不夠——長時間找不到新解時它完全不會被呼叫,
    前端就無從分辨「還在算」與「worker 已經死了」。
    """

    def __init__(self, solver: cp_model.CpSolver, control: SolveControl) -> None:
        self._solver = solver
        self._control = control
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        if self._control.on_tick or self._control.should_stop:
            self._thread.start()

    def stop(self) -> None:
        self._done.set()
        if self._thread.is_alive():
            self._thread.join(timeout=self._control.tick_seconds + 1)

    def _run(self) -> None:
        started = time.monotonic()
        while not self._done.wait(self._control.tick_seconds):
            if self._control.on_tick:
                self._control.on_tick(time.monotonic() - started)
            if self._control.should_stop and self._control.should_stop():
                self._solver.stop_search()
                return
