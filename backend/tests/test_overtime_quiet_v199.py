"""v1.9.9 沒用「課表上指定超鐘點節次」的學期不顯示相關欄位。

學期裡沒人標過任何一格、也沒鎖定 = 學校沒這個慣例:超鐘點明細(畫面與 Excel)不列
「課表已標」「課表標在」,免得組長以為一定要標。標了第一格或鎖定後就照常顯示。
"""
# 共用 v1.9.7 的 fixture w(import 進來給 pytest 用,參數名同名是刻意的)
# ruff: noqa: F811

import io

from openpyxl import load_workbook

from app.services import overtime_slots
from tests.test_overtime_slots_v197 import _put, w  # noqa: F401  (fixture)


def _report(w) -> dict:
    r = w.client.get(f"/api/assignments/overtime{w.q}")
    assert r.status_code == 200, r.text
    return r.json()


def _header(w) -> tuple:
    r = w.client.get(f"/api/assignments/overtime/export{w.q}")
    assert r.status_code == 200, r.text
    return next(load_workbook(io.BytesIO(r.content))["彙總"].iter_rows(values_only=True))


def test_not_in_use_hides_columns(w):
    assert overtime_slots.in_use(w.db, w.sid) is False
    assert _report(w)["marks_in_use"] is False
    assert "課表已標" not in _header(w)


def test_first_mark_shows_columns_and_clearing_hides_again(w):
    _put(w, [(3, w.p2)])
    assert _report(w)["marks_in_use"] is True
    header = _header(w)
    assert "課表已標" in header and "課表標在" in header
    _put(w, [])
    assert _report(w)["marks_in_use"] is False


def test_locked_counts_as_in_use(w):
    w.client.put(f"/api/overtime-slots/lock{w.q}", json={"locked": True})
    assert _report(w)["marks_in_use"] is True
    assert "課表已標" in _header(w)
