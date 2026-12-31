"""v1.9.21:老師請假時填寫自己找好的代課老師。

使用者定案:
- 學校決定要不要開放,**預設關閉**;沒開放的學校老師看不到、也送不出去。
- 老師填的只是人選:不指派、不通知,教學組確認後才指派。
"""

from app.models.leave import LeaveRequest
from app.models.notification import Notification
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import WED
from tests.test_leaves import _bind_account, _leave, school  # noqa: F401

URL = "/api/leave-settings/own-substitute"
DAY = {"start_date": WED.isoformat(), "end_date": WED.isoformat()}


def _login(client, name):
    assert client.post("/api/auth/login",
                       json={"username": name, "password": PW}).status_code == 200


def _teacher(client, sid, name, **extra):
    r = client.post(f"/api/teachers?semester_id={sid}",
                    json={"name": name, "base_periods": 20, **extra})
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def _open(client, enabled=True):
    r = client.put(URL, json={"enabled": enabled})
    assert r.status_code == 200, r.json()
    assert r.json() == {"enabled": enabled}


def _my_leave(client, sid, **proposed):
    return client.post(f"/api/leaves?semester_id={sid}", json={
        "leave_type": "personal", **DAY, "proposed": proposed})


def test_closed_by_default(school):  # noqa: F811
    client, db, sid, tid = school
    chen = _teacher(client, sid, "陳師")
    _bind_account(client, db, tid, "wang")
    _login(client, "wang")

    assert client.get(URL).json() == {"enabled": False}
    assert client.get(f"{URL}/teachers?semester_id={sid}").status_code == 403
    r = _my_leave(client, sid, teacher_id=chen)
    assert r.status_code == 400
    assert "沒有開放" in r.json()["detail"]
    assert db.query(LeaveRequest).count() == 0  # 整張假單都不成立,不會只丟掉人選
    # 一般請假不受影響
    r = client.post(f"/api/leaves?semester_id={sid}", json={"leave_type": "sick", **DAY})
    assert r.status_code == 201
    assert r.json()["proposed_name"] == ""


def test_only_scheduler_can_switch(school):  # noqa: F811
    client, db, _sid, _tid = school
    make_user(db, "boss", PW, roles=[Role.director])
    make_user(db, "t", PW, roles=[Role.teacher])
    for name in ("boss", "t"):
        _login(client, name)
        assert client.put(URL, json={"enabled": True}).status_code == 403
    _login(client, "s")
    _open(client)
    assert client.get(URL).json() == {"enabled": True}


def test_teacher_proposes_and_scheduler_confirms(school):  # noqa: F811
    client, db, sid, tid = school
    chen = _teacher(client, sid, "陳師", is_external=True)
    _teacher(client, sid, "離職師", is_active=False)
    _open(client)
    _bind_account(client, db, tid, "wang")
    _login(client, "wang")

    names = client.get(f"{URL}/teachers?semester_id={sid}").json()
    assert {n["name"] for n in names} == {"陳師"}  # 自己和離職的不列
    assert set(names[0]) == {"id", "name"}  # 只給姓名,不給電話、Email

    r = _my_leave(client, sid, teacher_id=chen, note="已當面談好")
    assert r.status_code == 201, r.json()
    body = r.json()
    assert (body["proposed_teacher_id"], body["proposed_name"]) == (chen, "陳師")
    assert body["proposed_note"] == "已當面談好"
    assert body["proposed_busy"] == []
    # 只是人選:每一節仍待處理,代課老師沒有收到任何通知
    assert body["pending_count"] == 5
    assert all(p["handler_teacher_id"] is None for p in body["affected_periods"])
    assert db.query(Notification).filter_by(teacher_id=chen).count() == 0
    # 老師自己不能指派
    batch = f"/api/leaves/{body['id']}/substitutions/batch"
    assert client.post(batch, json={"handler_teacher_id": chen}).status_code == 403

    _login(client, "s")
    seen = client.get(f"/api/leaves/{body['id']}").json()
    assert seen["proposed_name"] == "陳師"
    r = client.post(batch, json={"handler_teacher_id": chen, "funding_source": "自費代課"})
    assert r.status_code == 200, r.json()
    assert r.json()["assigned"] == 5
    assert db.query(Notification).filter_by(teacher_id=chen).count() > 0


def test_person_not_in_the_list(school):  # noqa: F811
    client, db, sid, tid = school
    _open(client)
    _bind_account(client, db, tid, "wang")
    _login(client, "wang")
    before = client.get(f"{URL}/teachers?semester_id={sid}").json()

    assert _my_leave(client, sid, name="   ").status_code == 400
    r = _my_leave(client, sid, name=" 外面的師 ", note="文件明天交")
    assert r.status_code == 201, r.json()
    assert r.json()["proposed_teacher_id"] is None
    assert r.json()["proposed_name"] == "外面的師"
    # 不會因此多出一位教師
    assert client.get(f"{URL}/teachers?semester_id={sid}").json() == before


def test_rejects_self_and_unknown(school):  # noqa: F811
    client, db, sid, tid = school
    _open(client)
    gone = _teacher(client, sid, "離職師", is_active=False)
    for bad in (tid, gone, 999999):
        r = _leave(client, sid, tid, **DAY, proposed={"teacher_id": bad})
        assert r.status_code == 400, bad
    assert db.query(LeaveRequest).count() == 0


def test_tells_the_teacher_which_periods_do_not_work(school):  # noqa: F811
    client, _db, sid, tid = school
    chen = _teacher(client, sid, "陳師")
    _open(client)
    # 陳師當天早上也請假
    assert _leave(client, sid, chen, **DAY, end_time="09:10").status_code == 201
    r = _leave(client, sid, tid, **DAY, proposed={"teacher_id": chen})
    assert r.status_code == 201, r.json()
    busy = r.json()["proposed_busy"]
    assert busy and busy[0]["period_name"] == "第一節"
    assert len(busy) < 5
    assert set(busy[0]) == {"date", "period_name"}  # 不說是因為對方請假


def test_closing_keeps_what_was_filled(school):  # noqa: F811
    client, _db, sid, tid = school
    chen = _teacher(client, sid, "陳師")
    _open(client)
    leave = _leave(client, sid, tid, **DAY, proposed={"teacher_id": chen}).json()
    _open(client, False)
    assert client.get(f"/api/leaves/{leave['id']}").json()["proposed_name"] == "陳師"
