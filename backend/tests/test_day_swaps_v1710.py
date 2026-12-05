"""上課日對調(v1.7.10)。

組長:「學校課務有時候可能因為有活動,這禮拜三的課務和星期五的課務全天對調或是半天對調,
有辦法這樣調整嗎?」
- 對調那兩天,請假列的、代課推薦看的、調課能換的、週課表與巡堂表畫的,都是換過之後的課。
- 存檔前可以先檢查:哪些老師同一節要上兩堂、換過來的課落在不可排時段、那兩天已經登記的調代課。
"""

from datetime import timedelta

from app.models.period import Period
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import WED
from tests.test_substitutions import _World, env2  # noqa: F401 - env2 為 fixture
from tests.test_teacher_unavailable_subs import _rule

FRI = WED + timedelta(days=2)
SAT = WED + timedelta(days=3)


def _swap(w: _World, a=WED, b=FRI, *, part="all_day", classes=None, reason="運動會",
          expect=201) -> dict:
    body = {"date_a": a.isoformat(), "date_b": b.isoformat(), "part": part,
            "whole_school": classes is None,
            "class_ids": [w.classes[c] for c in (classes or [])], "reason": reason}
    r = w.client.post(f"/api/day-swaps{w.q}", json=body)
    assert r.status_code == expect, r.json()
    return r.json()


def _check(w: _World, a=WED, b=FRI, *, part="all_day", classes=None) -> dict:
    body = {"date_a": a.isoformat(), "date_b": b.isoformat(), "part": part,
            "whole_school": classes is None,
            "class_ids": [w.classes[c] for c in (classes or [])]}
    r = w.client.post(f"/api/day-swaps/check{w.q}", json=body)
    assert r.status_code == 200, r.json()
    return r.json()


def _afternoon_idx(w: _World) -> int:
    """週三第一個下午的節次是第幾個一般課節次。"""
    return next(i for i, p in enumerate(w.wed) if p["start_time"] >= "12:00")


def test_leave_on_a_swapped_day_lists_the_other_days_lessons(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.place("王師", "國文", "801", 0, weekday=5)    # 週五第一節 801
    w.place("王師", "國文", "802", 1)               # 週三第二節 802
    w.publish()
    saved = _swap(w)
    assert saved["item"]["text"].endswith("整天對調")
    assert saved["item"]["target_text"] == "全校"

    on_wed = w.leave("王師", WED)
    assert [(p["class_names"], p["period_name"]) for p in on_wed] == [
        ("801", w.wed[0]["name"])]
    assert on_wed[0]["date"] == WED.isoformat()
    on_fri = w.leave("王師", FRI)
    assert [p["class_names"] for p in on_fri] == ["802"]


def test_half_day_swaps_only_that_half(env2):  # noqa: F811
    w = env2
    pm = _afternoon_idx(w)
    w.teacher("王師", ["國文"])
    w.place("王師", "國文", "801", 0, weekday=5)    # 週五上午 → 換到週三
    w.place("王師", "國文", "802", pm, weekday=5)   # 週五下午 → 留在週五
    w.place("王師", "國文", "803", 0)               # 週三上午 → 換到週五
    w.place("王師", "國文", "804", pm)              # 週三下午 → 留在週三
    w.publish()
    _swap(w, part="morning")
    assert sorted(p["class_names"] for p in w.leave("王師", WED)) == ["801", "804"]
    assert sorted(p["class_names"] for p in w.leave("王師", FRI)) == ["802", "803"]


def test_recommendation_week_view_and_swap_follow_the_swap(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["國文"])
    w.place("王師", "國文", "801", 0, weekday=5)    # 王師週五第一節(對調後在週三)
    w.place("陳師", "國文", "802", 0)               # 陳師週三第一節(對調後在週五)
    w.publish()
    _swap(w)
    affected = w.leave("王師", WED)
    assert len(affected) == 1
    rec = w.recommend(affected[0]["id"])
    assert "陳師" in [c["teacher_name"] for c in rec["candidates"]]
    assert "陳師" not in [b["teacher_name"] for b in rec["blocked"]]

    # 週課表:801 週三第一節是王師的國文,表頭寫對調
    week = w.client.get(
        f"/api/published/week{w.q}&view=class&target_id={w.classes['801']}"
        f"&on={WED.isoformat()}").json()
    cell = next(c for c in week["cells"] if c["date"] == WED.isoformat() and c["ordinal"] == 1)
    assert cell["subject"] == "國文" and "王師" in cell["teacher"]
    assert not [c for c in week["cells"] if c["date"] == FRI.isoformat()]
    notes = {n["date"]: n["text"] for n in week["notes"]}
    assert "整天對調" in notes[WED.isoformat()] and "(五)" in notes[WED.isoformat()]
    assert "(三)" in notes[FRI.isoformat()]

    # 調課:陳師的課對調後在週五,補課日期選週五才對
    tt = w.client.get(f"/api/timetables/{w.tt}").json()
    chen_entry = next(e["id"] for e in tt["entries"] if e["weekday"] == 3)
    code, body = w.assign(affected[0]["id"], type="swap", handler_teacher_id=w.teachers["陳師"],
                          swap_entry_id=chen_entry, swap_date=WED.isoformat())
    assert code == 409 and "上課日對調" in body["detail"]
    code, body = w.assign(affected[0]["id"], type="swap", handler_teacher_id=w.teachers["陳師"],
                          swap_entry_id=chen_entry, swap_date=FRI.isoformat())
    assert code == 200, body


def test_check_lists_teachers_who_cannot_come(env2):  # noqa: F811
    w = env2
    w.teacher("林師", ["英語"])
    w.teacher("張師", ["數學"])
    w.teacher("王師", ["國文"])
    w.place("林師", "英語", "801", 2, weekday=5)   # 801 只換這班 → 週三第三節
    w.place("林師", "英語", "802", 2)              # 802 沒換 → 週三第三節照上 → 撞
    w.place("張師", "數學", "801", 3, weekday=5)   # 換到週三第四節,張師週三那節不在學校
    w.place("王師", "國文", "801", 0)              # 801 週三第一節,已經登記請假
    w.publish()
    _rule(w, "張師", w.wed[3]["period_no"])
    w.leave("王師", WED)

    got = _check(w, classes=["801"])
    assert got["published"] is True
    text = "\n".join(got["problems"])
    assert "林師" in text and "同時要上" in text and "801 英語" in text and "802 英語" in text
    assert "張師" in text and "不可排" in text
    assert any("王師" in c and "801" in c for c in got["conflicts"])
    # 檢查不存檔
    assert w.client.get(f"/api/day-swaps{w.q}").json() == []

    saved = _swap(w, classes=["801"])
    assert saved["item"]["target_text"] == "801"
    assert saved["problems"] == got["problems"]


def test_lessons_with_nowhere_to_go_are_listed(env2):  # noqa: F811
    """週三比週五少一節:週五最後一節的課換不過去,檢查會列出,請假也不會列到它。"""
    w = env2
    w.teacher("王師", ["國文"])
    last = len(w.wed) - 1
    w.place("王師", "國文", "801", last, weekday=5)
    w.publish()
    table_id = w.client.get(f"/api/class-units/{w.classes['801']}/period-table").json()["id"]
    w.db.query(Period).filter_by(
        period_table_id=table_id, weekday=3, period_no=w.wed[last]["period_no"]).delete()
    w.db.commit()

    problems = _check(w)["problems"]
    assert len(problems) == 1 and "沒地方上" in problems[0] and "801 國文" in problems[0]
    _swap(w)
    assert w.leave("王師", WED) == []
    assert w.leave("王師", FRI) == []


def test_validation_overlap_and_permissions(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.place("王師", "國文", "801", 0)
    w.publish()
    _swap(w, WED, WED, expect=400)
    _swap(w, WED, SAT, expect=400)                 # 週六不上課
    first = _swap(w, part="morning")["item"]
    _swap(w, part="afternoon")                      # 上午、下午各一筆可以
    r = w.client.post(f"/api/day-swaps{w.q}", json={
        "date_a": WED.isoformat(), "date_b": (FRI + timedelta(days=5)).isoformat(),
        "part": "all_day", "whole_school": True, "class_ids": []})
    assert r.status_code == 400 and "重疊" in r.json()["detail"]
    # 修改自己不算重疊
    r = w.client.put(f"/api/day-swaps/{first['id']}", json={
        "date_a": WED.isoformat(), "date_b": FRI.isoformat(), "part": "morning",
        "whole_school": True, "class_ids": [], "reason": "改說明"})
    assert r.status_code == 200 and r.json()["item"]["reason"] == "改說明"
    assert len(w.client.get(f"/api/day-swaps{w.q}").json()) == 2
    assert w.client.delete(f"/api/day-swaps/{first['id']}").status_code == 204
    assert w.client.delete(f"/api/day-swaps/{first['id']}").status_code == 404

    make_user(w.db, "t", PW, roles=[Role.teacher])
    w.client.post("/api/auth/login", json={"username": "t", "password": PW})
    assert len(w.client.get(f"/api/day-swaps{w.q}").json()) == 1
    r = w.client.post(f"/api/day-swaps{w.q}", json={
        "date_a": WED.isoformat(), "date_b": FRI.isoformat()})
    assert r.status_code == 403
