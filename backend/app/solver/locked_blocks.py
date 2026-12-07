"""鎖定的單節與連堂規則對不上(v1.8.2)。

配課設「4連堂×1、2連堂×1」時,這門課只有一塊 4 節、一塊 2 節,沒有單節。
排課工作台以前只看第一條連堂規則,4 連堂排好後剩下的 2 節變成單節卡片,
組長只好拖兩個單節進去再鎖定;求解器找不到長度 1 的 lesson,自動排課一定失敗。

- `merge_locked_singles`:同一筆配課、同一天、相鄰而且都鎖定的單節,
  湊成還沒有被鎖定的連堂(不跨午休)。已經存在的草稿不用重排就能用。
- `unmatched_locked`:合併後仍然多出來的鎖定格位,給衝突說明寫出是哪幾格。
"""

from collections import Counter
from dataclasses import replace

from app.solver.problem import AssignmentSpec, FixedEntry, PeriodTableSpec, Problem


def lesson_lengths(a: AssignmentSpec) -> Counter[int]:
    """這筆配課每週有幾塊幾節:{4: 1, 2: 1} 或 {1: 3, 2: 1}。"""
    out: Counter[int] = Counter()
    for b in a.blocks:
        out[b.size] += b.count
    singles = a.periods_per_week - a.block_periods
    if singles > 0:
        out[1] += singles
    return out


def _runs(entries: list[FixedEntry], table: PeriodTableSpec | None) -> list[list[FixedEntry]]:
    """依時間排好的單節,切成「同一天、節次相連、都是一般課」的段落。"""
    runs: list[list[FixedEntry]] = []
    for f in sorted(entries, key=lambda e: (e.weekday, e.period_no)):
        prev = runs[-1][-1] if runs else None
        joined = (
            prev is not None
            and prev.weekday == f.weekday
            and prev.period_no + 1 == f.period_no
            and table is not None
            and table.slot(f.weekday, f.period_no) is not None
            and table.slot(prev.weekday, prev.period_no) is not None
        )
        if joined:
            runs[-1].append(f)
        else:
            runs.append([f])
    return runs


def _merge_one(
    a: AssignmentSpec, locked: list[FixedEntry], table: PeriodTableSpec | None
) -> list[FixedEntry]:
    need = lesson_lengths(a)
    have = Counter(f.span for f in locked)
    singles = [f for f in locked if f.span == 1]
    extra = len(singles) - need[1]
    missing = {size: need[size] - have[size] for size in need if size > 1}
    if extra <= 0 or not any(n > 0 for n in missing.values()):
        return locked

    merged: list[FixedEntry] = [f for f in locked if f.span != 1]
    for run in _runs(singles, table):
        i = 0
        while i < len(run):
            size = next(
                (s for s in sorted(missing, reverse=True)
                 if missing[s] > 0 and s <= len(run) - i and s <= extra),
                None,
            )
            if size is None:
                merged.append(run[i])
                i += 1
                continue
            head = run[i]
            # 場地取第一節的;同一塊連堂本來就在同一間
            merged.append(replace(head, span=size))
            missing[size] -= 1
            extra -= size
            i += size
    return merged


def merge_locked_singles(problem: Problem) -> Problem:
    """把相鄰的鎖定單節合成配課需要、卻還沒有鎖定的連堂。沒有可合的就原樣回傳。"""
    if not any(f.locked and f.span == 1 for f in problem.fixed_entries):
        return problem
    by_id = {a.id: a for a in problem.assignments}
    locked_by_a: dict[int, list[FixedEntry]] = {}
    for f in problem.fixed_entries:
        if f.locked and f.assignment_id in by_id:
            locked_by_a.setdefault(f.assignment_id, []).append(f)

    out: list[FixedEntry] = [
        f for f in problem.fixed_entries if not (f.locked and f.assignment_id in by_id)
    ]
    changed = False
    for a_id, locked in locked_by_a.items():
        a = by_id[a_id]
        merged = _merge_one(a, locked, problem.table_of(a)) if a.blocks else locked
        changed = changed or len(merged) != len(locked)
        out.extend(merged)
    if not changed:
        return problem
    out.sort(key=lambda f: (f.assignment_id, f.weekday, f.period_no))
    return replace(problem, fixed_entries=tuple(out))


def unmatched_locked(problem: Problem) -> list[FixedEntry]:
    """鎖定的格位比配課的那種長度還多(例:配課沒有單節,卻鎖了單節)。"""
    by_id = {a.id: a for a in problem.assignments}
    seen: dict[tuple[int, int], int] = {}
    out: list[FixedEntry] = []
    for f in sorted(problem.fixed_entries, key=lambda e: (e.assignment_id, e.weekday, e.period_no)):
        a = by_id.get(f.assignment_id)
        if not f.locked or a is None:
            continue
        key = (a.id, f.span)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > lesson_lengths(a)[f.span]:
            out.append(f)
    return out


def describe_lengths(a: AssignmentSpec) -> str:
    """「4連堂×1、2連堂×1」,有單節時加「單節×2」。"""
    need = lesson_lengths(a)
    parts = [f"{size}連堂×{need[size]}" for size in sorted(need, reverse=True) if size > 1]
    if need[1]:
        parts.append(f"單節×{need[1]}")
    return "、".join(parts) or "沒有節數"
