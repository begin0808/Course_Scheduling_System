"""v1.9.8 鎖定超鐘點節次與最後修改紀錄。

組長確認大家都標好後,把整個學期的標記鎖定:鎖定後不能改(避免誤點、學期中改來改去),
要改先解鎖;鎖定、解鎖寫操作紀錄。每位老師的標記附最後修改時間與修改人。
"""
# 共用 v1.9.7 的 fixture w(import 進來給 pytest 用,參數名同名是刻意的)
# ruff: noqa: F811

from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.test_overtime_slots_v197 import _mine, _put, w  # noqa: F401  (fixture)


def _lock(w, locked: bool):
    return w.client.put(f"/api/overtime-slots/lock{w.q}", json={"locked": locked})


def test_not_locked_by_default(w):
    r = w.client.get(f"/api/overtime-slots/lock{w.q}")
    assert r.status_code == 200, r.text
    assert r.json() == {"locked": False, "locked_at": None, "locked_by": None}


def test_lock_blocks_changes_until_unlocked(w):
    assert _put(w, [(3, w.p2)]).status_code == 200
    r = _lock(w, True)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["locked"] is True and body["locked_at"] and body["locked_by"] == "s"
    assert w.client.get(f"/api/overtime-slots/lock{w.q}").json()["locked"] is True

    r = _put(w, [(3, w.p1)])
    assert r.status_code == 409
    assert "鎖定" in r.json()["detail"] and "先解鎖" in r.json()["detail"]
    assert _mine(w)["slots"] == [{"weekday": 3, "period_no": w.p2}]  # 沒被改

    assert _lock(w, False).json()["locked"] is False
    assert _put(w, [(3, w.p1)]).status_code == 200


def test_lock_twice_keeps_first_time_and_logs_once(w):
    first = _lock(w, True).json()
    again = _lock(w, True).json()
    assert again["locked_at"] == first["locked_at"]
    _lock(w, False)
    _lock(w, False)
    actions = [a.action for a in w.db.scalars(
        select(AuditLog).where(AuditLog.target_type == "semester").order_by(AuditLog.id))]
    assert actions == ["lock_overtime_slots", "unlock_overtime_slots"]


def test_last_change_time_and_name(w):
    assert _mine(w)["updated_at"] is None and _mine(w)["updated_by"] is None
    r = _put(w, [(3, w.p2)])
    assert r.json()["updated_by"] == "s" and r.json()["updated_at"]
    row = _mine(w)
    assert row["updated_by"] == "s" and row["updated_at"]


def test_last_change_uses_display_name(w, env):
    client, db = env
    u = make_user(db, "boss", PW, roles=[Role.scheduler])
    u.display_name = "陳組長"
    db.commit()
    client.post("/api/auth/login", json={"username": "boss", "password": PW})
    _put(w, [(3, w.p1)])
    assert _mine(w)["updated_by"] == "陳組長"
    assert _lock(w, True).json()["locked_by"] == "陳組長"
    r = _put(w, [])
    assert "陳組長" in r.json()["detail"]


def test_only_editors_can_lock(w, env):
    client, db = env
    make_user(db, "d", PW, roles=[Role.director])
    make_user(db, "t", PW, roles=[Role.teacher])
    for who in ("d", "t"):
        client.post("/api/auth/login", json={"username": who, "password": PW})
        assert client.get(f"/api/overtime-slots/lock{w.q}").status_code == 200
        assert _lock(w, True).status_code == 403


def test_lock_is_per_semester(w):
    other = w.client.post("/api/semesters", json={
        "academic_year": 115, "term": 2, "template_key": "junior_high",
    }).json()["id"]
    _lock(w, True)
    r = w.client.get(f"/api/overtime-slots/lock?semester_id={other}")
    assert r.json()["locked"] is False


def test_unknown_semester_404(w):
    assert w.client.get("/api/overtime-slots/lock?semester_id=9999").status_code == 404
    assert w.client.put("/api/overtime-slots/lock?semester_id=9999",
                        json={"locked": True}).status_code == 404
