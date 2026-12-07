"""三角調課、互調太慢(v1.8.1,錄操作示範影片時發現)。

示範站只有 8 位老師、3 個班,三角調課卻要 16 秒、互調 11 秒:搜尋範圍裡只要有一天是
上課日對調(或停課),「這一節那天有沒有上」每問一次都重新讀配課與班級,同一次搜尋問上千次。
現在同一個 `Availability` 裡問過的不再查資料庫;結果與先前完全相同(示範站逐字比對過)。
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import event

from app.models.leave import AffectedPeriod
from app.services import swap_options
from app.services.availability import Availability
from tests.dates import WED
from tests.test_day_swaps_v1710 import _swap
from tests.test_timetable_week import w  # noqa: F401 - w 為 fixture
from tests.test_triangle_swap_v1420 import _triangles, _world

NEXT_WED = WED + timedelta(days=7)
NEXT_FRI = WED + timedelta(days=9)


@contextmanager
def _queries(db) -> Iterator[list[int]]:
    """數這段期間送了幾次 SQL。"""
    n = [0]
    engine = db.get_bind()

    def on(*_args, **_kw):
        n[0] += 1

    event.listen(engine, "before_cursor_execute", on)
    try:
        yield n
    finally:
        event.remove(engine, "before_cursor_execute", on)


def test_asking_again_on_a_day_swap_day_hits_no_database(w):  # noqa: F811
    aid = _world(w)
    _swap(w, NEXT_WED, NEXT_FRI)      # 搜尋範圍(本週與下週)裡有一天對調
    av = Availability(w.db, w.sid)
    slot = av.slot_of(w.db.get(AffectedPeriod, aid))
    teachers = list(w.teachers.values())
    for tid in teachers:                # 先問一次:該查的都查了
        av.conflict_for(tid, NEXT_WED, slot)
        av.lesson_at(tid, slot, NEXT_FRI)

    with _queries(w.db) as n:
        for _ in range(20):
            for tid in teachers:
                av.conflict_for(tid, NEXT_WED, slot)
                av.lesson_at(tid, slot, NEXT_FRI)
    assert n[0] == 0


def test_triangle_search_with_a_day_swap_lists_the_same_options(w):  # noqa: F811
    """快取不改結果:有對調時列出的組合,和 API 每次重新建構時一樣。"""
    aid = _world(w)
    _swap(w, NEXT_WED, NEXT_FRI)
    body = _triangles(w, aid)
    assert body["total"] > 0

    affected = w.db.get(AffectedPeriod, aid)
    av = Availability(w.db, w.sid)
    first = swap_options.triangle_search(w.db, affected, availability=av)
    again = swap_options.triangle_search(w.db, affected, availability=av)
    key = [(o.partner_id, o.mid.date, o.mid.period_no, o.third_id, o.makeup.date,
            o.makeup.period_no) for o in first.options]
    assert key == [(o.partner_id, o.mid.date, o.mid.period_no, o.third_id, o.makeup.date,
                    o.makeup.period_no) for o in again.options]
    assert first.total == again.total == body["total"]
