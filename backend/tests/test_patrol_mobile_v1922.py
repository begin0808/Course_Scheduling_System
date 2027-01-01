"""v1.9.22:用手機/平板巡堂,存在系統裡供日後查詢。

使用者定案:
- 學校開放才有,**預設關閉**;教學組長開放、指定巡堂人員。
- 一般老師看不到紀錄;被指定的巡堂人員只看得到自己填的。
- 存當時的科目與老師,課表之後改了,舊紀錄不跟著變。
"""

from datetime import datetime, time, timedelta

import pytest

from app.api import patrol as patrol_api
from app.models.audit import AuditLog
from app.models.patrol import PatrolRecord
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import AFTER_SEM, SAT, SEM_END, SEM_START, WED
from tests.test_patrol_sheets import _group, _group_course, _place_group
from tests.test_substitutions import _World

TEACHING, LEARNING = ["融入媒體教學", "雙語教學", "正常教學"], ["態度積極", "秩序良好", "未能專心"]


def _login(client, name):
    assert client.post("/api/auth/login",
                       json={"username": name, "password": PW}).status_code == 200


@pytest.fixture
def w(env, monkeypatch):
    """現在是 WED 08:30(第一節)。王師 701 第一節國文、李師 701 第二節數學;702 沒有課。"""
    client, db = env
    monkeypatch.setattr(patrol_api, "school_now",
                        lambda: datetime.combine(WED, time(8, 30)))
    monkeypatch.setattr(patrol_api, "school_today", lambda: WED)
    make_user(db, "s", PW, roles=[Role.scheduler])
    make_user(db, "boss", PW, roles=[Role.director])
    make_user(db, "principal", PW, roles=[Role.teacher])
    make_user(db, "t", PW, roles=[Role.teacher])
    _login(client, "s")
    sid = client.post("/api/semesters", json={
        "academic_year": 115, "term": 1, "template_key": "junior_high",
        "start_date": SEM_START.isoformat(), "end_date": SEM_END.isoformat(),
    }).json()["id"]
    world = _World(client, db, sid)
    world.teacher("王師", ["國文"])
    world.teacher("李師", ["數學"])
    world.teacher("陳師", ["國文"])
    world.place("王師", "國文", "701", 0)
    world.place("李師", "數學", "701", 1)
    world.klass("702")
    return world


def _open(w, *names, enabled=True, teaching=(), learning=()):
    """以組長身分開放並指定巡堂人員。"""
    _login(w.client, "s")
    assert w.client.put("/api/patrol/enabled", json={"enabled": enabled}).status_code == 200
    setup = w.client.get("/api/patrol/setup").json()
    people = {c["username"]: c["id"] for c in setup["candidates"]}
    r = w.client.put("/api/patrol/setup", json={
        "teaching_options": list(teaching), "learning_options": list(learning),
        "user_ids": [people[n] for n in names]})
    assert r.status_code == 200, r.json()
    return r.json()


def _round(w, **params):
    r = w.client.get("/api/patrol/round", params={"semester_id": w.sid, **params})
    assert r.status_code == 200, r.json()
    return r.json()


def _save(w, target, period=0, day=WED, **body):
    return w.client.post(f"/api/patrol/records{w.q}", json={
        "date": day.isoformat(), "period_no": w.wed[period]["period_no"], "target": target, **body})


def _records(w, **params):
    r = w.client.get("/api/patrol/records", params={"semester_id": w.sid, **params})
    assert r.status_code == 200, r.json()
    return r.json()["records"]


def _cells(body, period=0):
    return {c["name"] + (f"/{c['subject']}" if c["is_group"] else ""): c
            for c in body["sections"][0]["periods"][period]["cells"]}


def test_closed_by_default(w):
    w.publish()
    c701 = f"c{w.classes['701']}"
    assert w.client.get("/api/patrol/access").json() == {
        "enabled": False, "can_view_all": True, "can_setup": True, "can_patrol": False}
    assert _save(w, c701, teaching=["正常教學"]).status_code == 403
    assert _round(w)["sections"]      # 沒開放,組長仍可看這一節並列印

    _login(w.client, "t")
    assert w.client.get("/api/patrol/access").json() == {
        "enabled": False, "can_view_all": False, "can_setup": False, "can_patrol": False}
    for url in ("round", "records"):
        assert w.client.get(f"/api/patrol/{url}{w.q}").status_code == 403
    assert w.db.query(PatrolRecord).count() == 0


def test_only_scheduler_can_set_up(w):
    for name in ("boss", "t"):
        _login(w.client, name)
        assert w.client.get("/api/patrol/setup").status_code == 403
        assert w.client.put("/api/patrol/enabled", json={"enabled": True}).status_code == 403
        assert w.client.put("/api/patrol/setup", json={
            "teaching_options": [], "learning_options": [], "user_ids": []}).status_code == 403
    setup = _open(w, "principal")
    assert setup["enabled"] is True
    assert (setup["teaching_options"], setup["learning_options"]) == (TEACHING, LEARNING)
    # 組長、主任本來就能巡堂,不列在可指定的名單
    assert {c["username"] for c in setup["candidates"]} == {"principal", "t"}
    assert w.db.query(AuditLog).filter(AuditLog.action == "update_patrol_setup").count() == 1


def test_designated_person_patrols_and_sees_only_own(w):
    w.publish()
    _open(w, "principal")
    c701 = f"c{w.classes['701']}"
    assert _save(w, c701, teaching=["雙語教學"]).status_code == 200      # 組長自己也填一筆

    _login(w.client, "principal")
    assert w.client.get("/api/patrol/access").json() == {
        "enabled": True, "can_view_all": False, "can_setup": False, "can_patrol": True}
    body = _round(w)
    assert body["sections"][0]["current"] == w.wed[0]["period_no"]
    assert body["records"] == []                     # 組長填的不會出現
    assert _cells(body)["702"]["subject"] == ""
    r = _save(w, c701, teaching=["正常教學", "融入媒體教學"], learning=["秩序良好"],
              remark=" 分組討論 ")
    assert r.status_code == 200, r.json()
    saved = r.json()
    assert (saved["subject"], saved["teacher"], saved["period_name"], saved["target_name"]) == (
        "國文", "王師", "第一節", "701")
    assert saved["teaching"] == ["融入媒體教學", "正常教學"]      # 依選項順序
    assert saved["remark"] == "分組討論"
    assert [x["id"] for x in _round(w)["records"]] == [saved["id"]]
    assert [x["id"] for x in _records(w)] == [saved["id"]]

    _login(w.client, "boss")
    assert len(_records(w)) == 2                     # 教務主任看全部
    _login(w.client, "t")
    assert w.client.get(f"/api/patrol/records{w.q}").status_code == 403   # 沒被指定的老師看不到


def test_saving_again_edits_the_same_record_and_keeps_the_snapshot(w):
    """再點同一班是修改;科目、老師維持當時的樣子,之後請假代課也不變。"""
    w.publish()
    _open(w)
    c701 = f"c{w.classes['701']}"
    first = _save(w, c701, teaching=["正常教學"]).json()
    affected = w.leave("王師")
    w.assign(affected[0]["id"], type="substitute", handler_teacher_id=w.teachers["陳師"])
    again = _save(w, c701, learning=["未能專心"]).json()
    assert again["id"] == first["id"]
    assert (again["teacher"], again["teaching"], again["learning"]) == ("王師", [], ["未能專心"])
    assert len(_records(w)) == 1


def test_substitute_is_recorded(w):
    w.publish()
    _open(w)
    affected = w.leave("王師")
    w.assign(affected[0]["id"], type="substitute", handler_teacher_id=w.teachers["陳師"])
    r = _save(w, f"c{w.classes['701']}", teaching=["正常教學"]).json()
    assert (r["teacher"], r["note"]) == ("陳師", "代課")


def test_bad_input_is_refused(w):
    w.publish()
    _open(w)
    c701, c702 = f"c{w.classes['701']}", f"c{w.classes['702']}"
    for r, text in [
        (_save(w, c701), "至少選一項"),
        (_save(w, c701, remark="   "), "至少選一項"),
        (_save(w, c701, teaching=["不存在"]), "重新整理"),
        (_save(w, c702, teaching=["正常教學"]), "沒有課"),
        (_save(w, "c999999", teaching=["正常教學"]), "沒有課"),
        (_save(w, c701, day=WED + timedelta(days=7), teaching=["正常教學"]), "還沒到"),
    ]:
        assert r.status_code == 400, r.json()
        assert text in r.json()["detail"]
    assert w.db.query(PatrolRecord).count() == 0


def test_can_fill_in_a_past_day(w):
    """走廊收不到訊號時先記在紙上,回來再補。"""
    w.publish()
    _open(w)
    last = WED - timedelta(days=7)
    assert _save(w, f"c{w.classes['701']}", day=last, teaching=["正常教學"]).status_code == 200
    body = _round(w, date=last.isoformat())
    assert body["sections"][0]["current"] is None and len(body["records"]) == 1
    assert _records(w) == []                         # 預設只列今天
    assert len(_records(w, date_from=last.isoformat())) == 1


def test_big_group_is_patrolled_one_club_at_a_time(w):
    """社團打散班級:那幾班改列成一組一格,各存各的。"""
    unit = _group(w, "社團", ["701", "702"])
    ids = []
    for i, club in enumerate(["羽球社", "桌球社", "棒球社", "漫畫社"]):
        w.teacher(f"師{i}", [club])
        ids.append(_group_course(w, unit, club, f"師{i}"))
    _place_group(w, ids[0], 5)
    w.publish()
    _open(w)
    cells = _cells(_round(w), 5)
    assert set(cells) == {"900", "社團/羽球社", "社團/桌球社", "社團/棒球社", "社團/漫畫社"}
    r = _save(w, f"a{ids[1]}", period=5, learning=["態度積極"])
    assert r.status_code == 200, r.json()
    assert (r.json()["target_name"], r.json()["subject"], r.json()["teacher"]) == (
        "社團", "桌球社", "師1")
    assert _save(w, f"c{w.classes['701']}", period=5, teaching=["正常教學"]).status_code == 400


def test_search_and_order(w):
    w.place("陳師", "國文", "702", 0)
    w.publish()
    _open(w)
    c701, c702 = f"c{w.classes['701']}", f"c{w.classes['702']}"
    _save(w, c701, period=1, teaching=["正常教學"])
    _save(w, c702, teaching=["正常教學"])
    _save(w, c701, teaching=["正常教學"])
    key = [(r["period_name"], r["target_name"]) for r in _records(w)]
    assert key == [("第一節", "701"), ("第一節", "702"), ("第二節", "701")]
    assert [r["teacher"] for r in _records(w, q="李師")] == ["李師"]
    assert len(_records(w, q="701")) == 2
    assert len(_records(w, q="701 國文")) == 1       # 兩個詞都要符合
    assert _records(w, q="%") == []                  # 萬用字元當一般文字
    r = w.client.get("/api/patrol/records", params={
        "semester_id": w.sid, "date_from": SAT.isoformat(), "date_to": WED.isoformat()})
    assert r.status_code == 400


def test_custom_options(w):
    w.publish()
    setup = _open(w, teaching=["優", " 良 ", "優", ""], learning=["佳"])
    assert (setup["teaching_options"], setup["learning_options"]) == (["優", "良"], ["佳"])
    c701 = f"c{w.classes['701']}"
    assert _save(w, c701, teaching=["良"]).status_code == 200
    # 選項改掉後,舊紀錄保留原本的文字,也還能修改
    _open(w, teaching=["甲", "乙"])
    assert _records(w)[0]["teaching"] == ["良"]
    assert _save(w, c701, teaching=["良"], remark="補充").status_code == 200
    bad = {"learning_options": [], "user_ids": []}
    for options in (["長" * 21], [str(i) for i in range(11)]):
        assert w.client.put("/api/patrol/setup",
                            json={"teaching_options": options, **bad}).status_code == 422
    assert w.client.put("/api/patrol/setup", json={
        "teaching_options": [], "learning_options": [], "user_ids": [99999]}).status_code == 400


def test_delete(w):
    w.publish()
    _open(w, "principal", "t")
    c701 = f"c{w.classes['701']}"
    _login(w.client, "principal")
    mine = _save(w, c701, teaching=["正常教學"]).json()["id"]
    _login(w.client, "t")
    assert w.client.delete(f"/api/patrol/records/{mine}").status_code == 404   # 別人的
    _login(w.client, "boss")
    assert w.client.delete(f"/api/patrol/records/{mine}").status_code == 404
    _login(w.client, "principal")
    assert w.client.delete(f"/api/patrol/records/{mine}").status_code == 204
    other = _save(w, c701, teaching=["正常教學"]).json()["id"]
    _login(w.client, "s")
    assert w.client.delete(f"/api/patrol/records/{other}").status_code == 204
    assert w.db.query(AuditLog).filter(AuditLog.action == "delete_patrol_record").count() == 2


def test_closing_keeps_records_for_the_office(w):
    w.publish()
    _open(w, "principal")
    _login(w.client, "principal")
    assert _save(w, f"c{w.classes['701']}", teaching=["正常教學"]).status_code == 200
    _open(w, "principal", enabled=False)
    assert len(_records(w)) == 1
    _login(w.client, "principal")
    assert w.client.get(f"/api/patrol/records{w.q}").status_code == 403
    assert _save(w, f"c{w.classes['701']}", teaching=["正常教學"]).status_code == 403


def test_days_without_lessons_say_why(w):
    assert "還沒有發布課表" in _round(w)["message"]
    w.publish()
    assert "沒有課" in _round(w, date=SAT.isoformat())["message"]
    assert "起訖日期" in _round(w, date=AFTER_SEM.isoformat())["message"]
    r = w.client.post(f"/api/suspensions{w.q}", json={
        "start_date": WED.isoformat(), "end_date": WED.isoformat(), "whole_school": True,
        "all_day": True, "reason": "校慶補假"})
    assert r.status_code == 201, r.json()
    assert "停課" in _round(w)["message"]
