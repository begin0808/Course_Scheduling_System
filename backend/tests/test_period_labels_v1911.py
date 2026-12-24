"""v1.9.11 不排課的格子可以自己填名稱(如週三下午「教學研究」)。

組長回報:固定用途的格子只顯示那一列的名稱(「第五節」),沒辦法寫出是教學研究、週會。
名稱(name)整列共用;label 是單一格的用途,只給不排課的格子,一般課存檔時清空。
"""
# 共用 test_mixed_track 的 fixture env2(參數名同名是刻意的)
# ruff: noqa: F811

from app.models.period import PeriodTable
from app.services import timetable_export
from tests.test_mixed_track import env2  # noqa: F401  (fixture)

KEYS = ("weekday", "period_no", "name", "start_time", "end_time", "type")


def _labelled(client, table: dict) -> tuple[list[dict], dict, dict]:
    """週三第一個一般課格子改成固定用途「教學研究」;另一個一般課格子也送 label(應被清掉)。"""
    periods = [{k: p[k] for k in KEYS} for p in table["periods"]]
    regular = [p for p in periods if p["type"] == "regular"]
    wed = next(p for p in regular if p["weekday"] == 3)
    mon = next(p for p in regular if p["weekday"] == 1)
    wed.update(type="reserved", label=" 教學研究 ")
    mon.update(label="不該存")
    r = client.put(f"/api/period-tables/{table['id']}/periods", json=periods)
    assert r.status_code == 200, r.text
    return r.json()["periods"], wed, mon


def _cell(periods: list[dict], ref: dict) -> dict:
    return next(p for p in periods
                if p["weekday"] == ref["weekday"] and p["period_no"] == ref["period_no"])


def test_label_saved_only_on_non_regular_cells(env2):
    client, sem = env2
    saved, wed, mon = _labelled(client, sem["period_tables"][0])
    assert _cell(saved, wed)["label"] == "教學研究"      # 前後空白去掉
    assert _cell(saved, mon)["label"] == ""              # 一般課不存
    # 其他格子預設空白
    assert all(p["label"] == "" for p in saved
               if (p["weekday"], p["period_no"]) != (wed["weekday"], wed["period_no"]))


def test_label_too_long_rejected(env2):
    client, sem = env2
    table = sem["period_tables"][0]
    periods = [{k: p[k] for k in KEYS} for p in table["periods"]]
    periods[0].update(type="reserved", label="字" * 33)
    r = client.put(f"/api/period-tables/{table['id']}/periods", json=periods)
    assert r.status_code == 422


def test_copy_period_table_and_semester_keep_labels(env2):
    client, sem = env2
    src = sem["period_tables"][0]
    _, wed, _ = _labelled(client, src)
    new = client.post(f"/api/semesters/{sem['id']}/period-tables",
                      json={"name": "低年級節次表", "copy_from_id": src["id"]}).json()
    assert _cell(new["periods"], wed)["label"] == "教學研究"

    r = client.post(f"/api/semesters/{sem['id']}/copy",
                    json={"academic_year": 116, "term": 1, "grade_promotion": False})
    assert r.status_code == 201, r.text
    copied = [t for t in r.json()["period_tables"] if t["name"] == src["name"]][0]
    full = client.get(f"/api/period-tables/{copied['id']}").json()
    assert _cell(full["periods"], wed)["label"] == "教學研究"


def test_export_grid_prints_label_in_empty_cell(env2, env):
    client, sem = env2
    _, db = env
    src = sem["period_tables"][0]
    _, wed, _ = _labelled(client, src)
    db.expire_all()
    table = db.get(PeriodTable, src["id"])
    grid = timetable_export._grid_from(table, "701", [], lambda e: [])
    row = next(r for r in grid.rows if r.period_no == wed["period_no"])
    assert row.cells[wed["weekday"] - 1].lines == ("教學研究",)
    assert row.cells[0].lines == ()   # 週一同一節是一般課、沒課:空白
