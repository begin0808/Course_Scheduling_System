"""v1.9.21 空堂查詢:選一個日期,列出每一節有哪些老師有空;不必先有假單。"""

from datetime import timedelta

from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import AFTER_SEM, SAT, WED
from tests.test_substitutions import _World, env2  # noqa: F401 - env2 為 fixture
from tests.test_suspensions_v1419 import _suspend


def _query(w: _World, day=WED):
    r = w.client.get(f"/api/free-teachers?semester_id={w.sid}&date={day.isoformat()}")
    assert r.status_code == 200, r.json()
    return r.json()


def _first(w: _World, day=WED):
    p = _query(w, day)["sections"][0]["periods"][0]
    return ({t["name"]: t for t in p["free"]}, {t["name"]: t["reason"] for t in p["busy"]})


def _school(w: _World):
    w.teacher("王師", ["國文"])
    w.teacher("陳師", ["國文"])
    w.teacher("林師", ["英語"])
    w.place("王師", "國文", "801", 0)
    w.place("陳師", "國文", "802", 1)
    w.publish()


def test_lists_free_and_busy_without_any_leave(env2):  # noqa: F811
    w = env2
    _school(w)
    report = _query(w)
    assert report["message"] == ""
    assert len(report["sections"]) == 1
    assert report["sections"][0]["table_name"] == ""   # 只有一套節次表,不必寫名稱
    first, second = report["sections"][0]["periods"][:2]
    assert first["name"] == "第一節"
    assert [t["name"] for t in first["free"]] == ["陳師", "林師"]
    assert first["busy"] == [
        {"teacher_id": w.teachers["王師"], "name": "王師", "reason": "該時段有自己的課"}]
    assert [t["name"] for t in second["free"]] == ["王師", "林師"]

    free, _ = _first(w)
    assert free["陳師"]["subjects"] == ["國文"]
    assert free["陳師"]["at_school"] is True      # 當天有別的課
    assert free["林師"]["at_school"] is False


def test_leave_and_cover_make_a_teacher_busy(env2):  # noqa: F811
    w = env2
    _school(w)
    affected = w.leave("王師")
    _, busy = _first(w)
    assert busy == {"王師": "當天也請假"}
    code, body = w.assign(affected[0]["id"], type="substitute",
                          handler_teacher_id=w.teachers["陳師"])
    assert code == 200, body
    free, busy = _first(w)
    assert set(free) == {"林師"}
    assert busy["陳師"].startswith("已被安排代 801")
    # 下一週不受影響
    free, busy = _first(w, WED + timedelta(days=7))
    assert set(free) == {"陳師", "林師"}


def test_same_answer_as_the_recommendation(env2):  # noqa: F811
    w = env2
    _school(w)
    free, _ = _first(w)
    affected = w.leave("王師")
    rec = w.recommend(affected[0]["id"])
    assert {c["teacher_name"] for c in rec["candidates"]} == set(free)


def test_suspended_lesson_counts_as_free(env2):  # noqa: F811
    w = env2
    _school(w)
    _suspend(w, classes=["801"], lo=1, hi=1, reason="戶外教學")
    free, _ = _first(w)
    assert free["王師"]["note"] == "原本的課停課(戶外教學)"


def test_explains_when_there_is_nothing_to_show(env2):  # noqa: F811
    w = env2
    w.teacher("王師", ["國文"])
    w.place("王師", "國文", "801", 0)
    assert "還沒有發布課表" in _query(w)["message"]
    w.publish()
    assert "沒有上課節次" in _query(w, SAT)["message"]
    assert "起訖日期" in _query(w, AFTER_SEM)["message"]


def test_scheduler_and_director_only(env2):  # noqa: F811
    w = env2
    _school(w)
    url = f"/api/free-teachers?semester_id={w.sid}&date={WED.isoformat()}"
    for name, role, code in (("boss", Role.director, 200), ("t", Role.teacher, 403)):
        make_user(w.db, name, PW, roles=[role])
        w.client.post("/api/auth/login", json={"username": name, "password": PW})
        assert w.client.get(url).status_code == code
