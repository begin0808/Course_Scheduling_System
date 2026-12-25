"""v1.9.14 假單調代課總表:一張假單印一張 A4,給教務處留存。

列印頁只靠這支 API 拿資料:校名、學期,加上整張假單(受影響的每一節、處置、
代課計費方式、調課補課日期)。教師只能印自己的假單。
"""

from tests.creds import PW
from tests.dates import WED
from tests.test_leaves import _bind_account, _leave, school  # noqa: F401


def test_summary_has_school_semester_and_dispositions(school):  # noqa: F811
    client, db, sid, tid = school
    chen = client.post(f"/api/teachers?semester_id={sid}",
                       json={"name": "陳師", "base_periods": 20}).json()
    leave = _leave(client, sid, tid, start_date=WED.isoformat(),
                   end_date=WED.isoformat(), reason="研習").json()
    first = leave["affected_periods"][0]
    r = client.put(f"/api/affected-periods/{first['id']}/substitution", json={
        "type": "substitute", "handler_teacher_id": chen["id"],
        "counts_toward_hours": True, "funding_source": "公費代課"})
    assert r.status_code == 200, r.json()

    r = client.get(f"/api/leaves/{leave['id']}/summary")
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["school_name"]
    assert "115" in body["semester_label"]
    got = body["leave"]
    assert got["teacher_name"] == "王師"
    assert got["reason"] == "研習"
    assert len(got["affected_periods"]) == 5
    p = got["affected_periods"][0]
    assert p["sub_type"] == "substitute"
    assert p["handler_name"] == "陳師"
    assert p["funding_source"] == "公費代課"
    assert [x["status"] for x in got["affected_periods"][1:]] == ["pending"] * 4


def test_teacher_prints_only_own_leave(school):  # noqa: F811
    client, db, sid, tid = school
    chen = client.post(f"/api/teachers?semester_id={sid}",
                       json={"name": "陳師", "base_periods": 20}).json()
    other = _leave(client, sid, chen["id"], start_date=WED.isoformat(),
                   end_date=WED.isoformat()).json()
    mine = _leave(client, sid, tid, start_date=WED.isoformat(),
                  end_date=WED.isoformat()).json()
    _bind_account(client, db, tid, "wang")
    client.post("/api/auth/login", json={"username": "wang", "password": PW})

    assert client.get(f"/api/leaves/{mine['id']}/summary").status_code == 200
    assert client.get(f"/api/leaves/{other['id']}/summary").status_code == 403
    assert client.get("/api/leaves/999999/summary").status_code == 404
