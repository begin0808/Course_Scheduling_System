"""代課、調課也看教師時段設定的「不可排」(v1.7.5)。

學校回饋:兼課老師占全校 2/3,很多人某幾天根本不在學校。先前「不可排」只有排課看,
代課推薦會把當天不在學校的兼課老師也列成可以代,調課也可能把老師換進他不可排的那一節。
補登已經上過的節次不看這個設定:那時老師人已經來上過了。
"""

from app.core import clock
from tests.dates import WED, WED2
from tests.test_m4_hardening import AFTER
from tests.test_substitutions import _entry, _find_entry, env2  # noqa: F401 - env2 為 fixture

REASON = "這個時段設定不可排"


def _rule(w, teacher: str, period_no: int, rule_type: str = "unavailable", weekday: int = 3):
    r = w.client.put(f"/api/teachers/{w.teachers[teacher]}/time-rules", json=[
        {"weekday": weekday, "period_no": period_no, "rule_type": rule_type}])
    assert r.status_code == 200, r.json()


def _world(w):
    """王師週三第一節 701 國文請假;陳師、林師那節都空堂。"""
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["國文"])
    w.teacher("林師", ["國文"])
    w.place("王師", "國文", "701", 0)
    w.publish()
    return w.wed[0]["period_no"]


def test_unavailable_teacher_is_blocked_with_reason(env2):  # noqa: F811
    w = env2
    first = _world(w)
    _rule(w, "陳師", first)                 # 陳師週三第一節不在學校
    _rule(w, "林師", w.wed[1]["period_no"])  # 林師不可排的是別節,不受影響
    affected = w.leave("王師")

    rec = w.recommend(affected[0]["id"])
    names = [c["teacher_name"] for c in rec["candidates"]]
    assert "陳師" not in names and "林師" in names, names
    assert {"teacher_id": w.teachers["陳師"], "teacher_name": "陳師",
            "reason": REASON} in rec["blocked"]


def test_avoid_rule_does_not_block(env2):  # noqa: F811
    """「盡量避開」只是排課的偏好,代課照樣可以找他。"""
    w = env2
    first = _world(w)
    _rule(w, "陳師", first, rule_type="avoid")
    affected = w.leave("王師")

    rec = w.recommend(affected[0]["id"])
    assert "陳師" in [c["teacher_name"] for c in rec["candidates"]]


def test_assigning_an_unavailable_teacher_is_rejected(env2):  # noqa: F811
    w = env2
    first = _world(w)
    _rule(w, "陳師", first)
    affected_id = w.leave("王師")[0]["id"]

    code, body = w.assign(affected_id, type="substitute", handler_teacher_id=w.teachers["陳師"])
    assert code == 409
    assert "陳師" in body["detail"] and REASON in body["detail"]


def test_swap_partner_unavailable_at_absent_slot(env2):  # noqa: F811
    """乙不可排甲請假那一節 → 調課清單寫出原因,硬送也擋下。"""
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["數學"])
    w.place("王師", "國文", "701", 0)        # 甲:週三第一節(被請假)
    _entry(w, "陳師", "數學", "701", 1)      # 乙:同班週三第二節
    w.publish()
    _rule(w, "陳師", w.wed[0]["period_no"])
    affected_id = w.leave("王師")[0]["id"]

    body = w.client.get(f"/api/affected-periods/{affected_id}/swap-options").json()
    chen = next(p for p in body["partners"] if p["teacher_name"] == "陳師")
    assert REASON in chen["blocked_reason"], chen

    code, res = w.assign(
        affected_id, type="swap", handler_teacher_id=w.teachers["陳師"],
        swap_entry_id=_find_entry(w, "陳師"), swap_date=WED2.isoformat())
    assert code == 409
    assert REASON in res["detail"]


def test_swap_makeup_slot_unavailable_for_absent_teacher(env2):  # noqa: F811
    """甲回來補課的那一節是甲自己的不可排時段 → 不能換。"""
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["數學"])
    w.place("王師", "國文", "701", 0)        # 甲:週三第一節(被請假)
    _entry(w, "陳師", "數學", "701", 1)      # 乙:週三第二節 → 甲要回來補的那節
    w.publish()
    _rule(w, "王師", w.wed[1]["period_no"])  # 王師週三第二節不在學校
    affected_id = w.leave("王師")[0]["id"]

    code, res = w.assign(
        affected_id, type="swap", handler_teacher_id=w.teachers["陳師"],
        swap_entry_id=_find_entry(w, "陳師"), swap_date=WED2.isoformat())
    assert code == 409
    assert "王師" in res["detail"] and REASON in res["detail"]


def test_backfill_ignores_unavailable_rule(env2, monkeypatch):  # noqa: F811
    """補登已經上過的節次:老師那天確實來上了,不因時段設定擋下。"""
    w = env2
    first = _world(w)
    _rule(w, "陳師", first)
    monkeypatch.setattr(clock, "school_now", lambda: AFTER)
    r = w.client.post(f"/api/leaves{w.q}", json={
        "teacher_id": w.teachers["王師"], "leave_type": "official",
        "start_date": WED.isoformat(), "end_date": WED.isoformat()})
    assert r.status_code == 201, r.json()
    affected_id = r.json()["affected_periods"][0]["id"]

    rec = w.recommend(affected_id)
    assert "陳師" in [c["teacher_name"] for c in rec["candidates"]]
    code, body = w.assign(affected_id, type="substitute", handler_teacher_id=w.teachers["陳師"])
    assert code == 200, body
