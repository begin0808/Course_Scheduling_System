"""v1.8.2:連堂規則「4連堂×1、2連堂×1」+ 鎖定的單節。

組長回報:排課工作台排好 6 節、全部鎖定,自動排課卻失敗。工作台以前只看第一條連堂規則,
4 連堂排好後剩下的 2 節變成單節卡片,只能拖兩個單節進去;求解器這門課沒有單節,
鎖定的單節對不上任何一塊。
"""

from sqlalchemy import select

from app.models.assignment import BlockRule, CourseAssignment
from app.models.basedata import ClassTrack
from app.models.timetable import ScheduleEntry, Timetable
from app.services.solver_data import load_problem
from app.solver.conflict_explainer import explain
from app.solver.model_builder import Relaxation, SolveOptions, _runs, solve
from app.solver.problem import SolverConfig
from app.solver.validator import validate
from tests.fixtures import Builder

FAST = SolveOptions(max_seconds=30.0, workers=4, random_seed=1)
HARD = SolverConfig.hard_only()


def _world(db):
    b = Builder(db, 141, 1, "junior_high")
    b.subject("自然")
    b.subject("國文")
    b.teacher("謝老師", base_periods=20)
    b.teacher("國文師", base_periods=20)
    b.klass("701", grade=7, track=ClassTrack.junior_high.value)
    (science,) = b.assign(subject="自然", teachers=["謝老師"], periods=6, classes=["701"],
                          blocks=(4, 1))
    science.block_rules.append(BlockRule(block_size=2, count_per_week=1))
    b.assign(subject="國文", teachers=["國文師"], periods=5, classes=["701"])
    fx = b.build()
    problem = load_problem(db, fx.semester_id)
    spec = next(a for a in problem.assignments if a.id == science.id)
    table = problem.table_of(spec)
    assert table is not None
    runs = [r for r in _runs(table) if len(r) >= 4]
    return fx, science, runs


def _draft(db, fx, science, cells: list[tuple[int, int, int]]) -> Timetable:
    """cells:(星期, 節次, 節數),全部鎖定。"""
    tt = Timetable(semester_id=fx.semester_id, name="草稿A")
    db.add(tt)
    db.flush()
    db.add_all(
        ScheduleEntry(timetable_id=tt.id, course_assignment_id=science.id, weekday=wd,
                      period_no=p, span=span, locked=True)
        for wd, p, span in cells
    )
    db.commit()
    return tt


def test_two_adjacent_locked_singles_become_the_two_period_block(db):
    fx, science, runs = _world(db)
    four, two = runs[0], runs[1]
    assert four[0].weekday != two[0].weekday or four[0].period_no != two[0].period_no
    tt = _draft(db, fx, science, [
        (four[0].weekday, four[0].period_no, 4),
        (two[0].weekday, two[0].period_no, 1),
        (two[1].weekday, two[1].period_no, 1),
    ])

    problem = load_problem(db, fx.semester_id, tt)
    spans = sorted((f.span, f.weekday, f.period_no) for f in problem.fixed_entries)
    assert spans == [(2, two[0].weekday, two[0].period_no),
                     (4, four[0].weekday, four[0].period_no)]

    result = solve(problem, FAST, config=HARD)
    assert result.solved, result.status
    assert not validate(problem, result.entries)
    placed = {(e.weekday, e.period_no, e.span)
              for e in result.entries if e.assignment_id == science.id}
    assert placed == {(four[0].weekday, four[0].period_no, 4),
                      (two[0].weekday, two[0].period_no, 2)}


def test_singles_that_are_not_next_to_each_other_are_named(db):
    """不相鄰的兩個單節湊不成 2 連堂:說明要寫出是哪兩格、配課規定什麼。"""
    fx, science, runs = _world(db)
    four, other = runs[0], runs[1]
    tt = _draft(db, fx, science, [
        (four[0].weekday, four[0].period_no, 4),
        (other[0].weekday, other[0].period_no, 1),
        (other[2].weekday, other[2].period_no, 1),
    ])
    problem = load_problem(db, fx.semester_id, tt)
    assert sum(1 for f in problem.fixed_entries if f.span == 1) == 2

    report = explain(problem, max_seconds=30.0)
    assert report.status == "infeasible"
    h9 = next(c for c in report.causes if c.code == "H9")
    assert "701「自然」" in h9.message
    assert "是單節" in h9.message
    assert "4連堂×1、2連堂×1" in h9.message
    assert h9.detail["unmatched"] == 2

    # 「改用部分排課(放寬鎖定的格位)」不可以因為這兩格直接報錯
    result = solve(problem, FAST, config=HARD,
                   relax=Relaxation(soft_codes=frozenset({"H9"})))
    assert result.solved, result.status


def test_other_courses_with_unmatched_locks_are_counted(db):
    """兩門課的鎖定都對不上時,說明先寫第一門,並註明另外還有幾門。"""
    fx, science, runs = _world(db)
    chinese = db.scalar(
        select(CourseAssignment).where(
            CourseAssignment.semester_id == fx.semester_id, CourseAssignment.id != science.id
        )
    )
    chinese.block_rules.append(BlockRule(block_size=2, count_per_week=2))
    chinese.periods_per_week = 4
    four, other, third = runs[0], runs[1], runs[2]
    tt = _draft(db, fx, science, [
        (four[0].weekday, four[0].period_no, 4),
        (other[0].weekday, other[0].period_no, 1),
        (other[2].weekday, other[2].period_no, 1),
    ])
    db.add_all(
        ScheduleEntry(timetable_id=tt.id, course_assignment_id=chinese.id, weekday=r.weekday,
                      period_no=r.period_no, span=1, locked=True)
        for r in (third[0], third[2])
    )
    db.commit()
    report = explain(load_problem(db, fx.semester_id, tt), max_seconds=30.0)
    h9 = next(c for c in report.causes if c.code == "H9")
    assert "(另有 1 門課也是)" in h9.message
    assert h9.detail["unmatched"] == 4
