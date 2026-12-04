"""停課空出來的老師(v1.7.9)。

D 組長:「如果有年級活動,遺留下來的課務,可以計算出來,排監考的時候或是需要督課的時候使用嗎?」
- 停課那一節的課不算「有課」:代課推薦會列出這位老師(寫「原本的課停課」),併班名單不列他。
- 每一筆停課可以看「空出來的老師」:每一節誰空出來、每人幾節,可匯出 Excel。
"""

import io
from datetime import timedelta

from openpyxl import load_workbook

from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import WED
from tests.test_homeroom_cover import _homeroom
from tests.test_substitutions import _World, env2  # noqa: F401 - env2 為 fixture
from tests.test_suspensions_v1419 import _suspend

THU = WED + timedelta(days=1)


def _freed(w: _World, sid: int) -> dict:
    r = w.client.get(f"/api/suspensions/{sid}/freed-teachers")
    assert r.status_code == 200, r.json()
    return r.json()


def test_teacher_of_a_suspended_class_can_substitute(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["國文"])
    w.place("王師", "國文", "801", 0)   # 王師週三第 1 節 801(請假)
    w.place("陳師", "國文", "901", 0)   # 陳師同一節在 901 上課
    w.publish()
    affected = w.leave("王師")

    rec = w.recommend(affected[0]["id"])
    assert "陳師" in [b["teacher_name"] for b in rec["blocked"]]

    _suspend(w, classes=["901"], lo=1, hi=1, reason="戶外教學")
    rec = w.recommend(affected[0]["id"])
    chen = next(c for c in rec["candidates"] if c["teacher_name"] == "陳師")
    assert "原本的課停課(戶外教學)" in chen["reasons"]
    assert "當天已在校" in chen["reasons"]
    # 指派也過得了(與推薦同一套判斷)
    code, body = w.assign(affected[0]["id"], type="substitute",
                          handler_teacher_id=w.teachers["陳師"])
    assert code == 200, body


def test_merge_list_leaves_out_a_suspended_lesson(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["數學"])
    w.teacher("林師", ["英語"])
    w.place("王師", "國文", "801", 0)
    w.place("陳師", "數學", "802", 0)
    w.place("林師", "英語", "901", 0)
    w.publish()
    affected = w.leave("王師")
    _suspend(w, classes=["901"], lo=1, hi=1)
    r = w.client.get(f"/api/affected-periods/{affected[0]['id']}/merge-options").json()
    assert [o["teacher_name"] for o in r["options"]] == ["陳師"]


def test_freed_teachers_per_period_and_per_teacher(env2):  # noqa: F811
    w = env2
    w.teacher("陳師", ["國文"])
    w.teacher("林師", ["英語"])
    _homeroom(w, "901", "林師", grade=9)
    w.place("陳師", "國文", "901", 0)               # 第 1 節:空出來
    w.place("陳師", "國文", "901", 1)               # 第 2 節:空出來
    w.place("陳師", "國文", "902", 2)               # 第 3 節:902 照常上課
    w.place("林師", "英語", "901", 2)               # 第 3 節:停課範圍外
    w.place("林師", "英語", "901", 1, weekday=4)    # 週四:日期範圍外
    w.publish()
    s = _suspend(w, classes=["901"], lo=1, hi=3, reason="戶外教學")["item"]

    body = _freed(w, s["id"])
    assert body["published"] is True
    got = [(x["teacher_name"], x["period_name"], x["class_names"], x["homeroom"])
           for x in body["lessons"]]
    assert ("陳師", "第一節", "901", False) in got
    assert ("陳師", "第二節", "901", False) in got
    assert ("林師", "第三節", "901", True) in got
    assert all(x["class_names"] != "902" for x in body["lessons"])
    assert all(x["date"] == WED.isoformat() for x in body["lessons"])
    per = {t["teacher_name"]: (t["periods"], t["homeroom"]) for t in body["teachers"]}
    assert per["陳師"] == (2, False)
    assert per["林師"] == (1, True)
    # 依節次排序(同一節再依老師)
    assert [x["period_name"] for x in body["lessons"]] == sorted(
        [x["period_name"] for x in body["lessons"]],
        key=["第一節", "第二節", "第三節"].index)


def test_teacher_on_leave_is_marked_and_not_counted(env2):  # noqa: F811
    w = env2
    w.teacher("陳師", ["國文"])
    w.place("陳師", "國文", "901", 0)
    w.place("陳師", "國文", "902", 3)
    w.publish()
    s = _suspend(w, classes=["901"], lo=1, hi=1)["item"]
    w.leave("陳師")
    body = _freed(w, s["id"])
    assert [(x["teacher_name"], x["on_leave"]) for x in body["lessons"]] == [("陳師", True)]
    assert body["teachers"][0]["periods"] == 0


def test_export_and_permissions(env2):  # noqa: F811
    w = env2
    w.teacher("陳師", ["國文"])
    w.place("陳師", "國文", "901", 0)
    s0 = _suspend(w, classes=["901"])["item"]
    assert _freed(w, s0["id"]) == {"published": False, "lessons": [], "teachers": []}
    w.publish()

    r = w.client.get(f"/api/suspensions/{s0['id']}/freed-teachers/export")
    assert r.status_code == 200
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["依節次", "依老師"]
    rows = list(wb["依老師"].iter_rows(values_only=True))
    assert rows[1][0] == "陳師" and rows[1][1] == 1
    assert w.client.get("/api/suspensions/999999/freed-teachers").status_code == 404

    make_user(w.db, "t", PW, roles=[Role.teacher])
    w.client.post("/api/auth/login", json={"username": "t", "password": PW})
    assert w.client.get(f"/api/suspensions/{s0['id']}/freed-teachers").status_code == 403
