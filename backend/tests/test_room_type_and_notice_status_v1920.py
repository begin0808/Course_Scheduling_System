"""v1.9.20(LINE 群組兩位老師):

1. 配課的場地類型填了「普通教室」,自動排課就會挑一間教室 → 可以一次清除多筆。
2. 老師確認了「再次提醒」,看板上原來那則還是未讀 → 同一件事的通知一起更新;
   看板標出沒有帳號的老師;鈴鐺提示其他學期的未讀。
"""

from datetime import timedelta

import pytest

from app.core import clock
from app.models.basedata import Teacher
from app.models.notification import Notification, NotificationType
from app.models.semester import Semester
from app.models.user import Role
from app.services import notifications as ns
from tests.conftest import make_user
from tests.creds import PW


def _login(client, username):
    client.post("/api/auth/logout")
    assert client.post(
        "/api/auth/login", json={"username": username, "password": PW}
    ).status_code == 200


@pytest.fixture
def school(env):
    """教學組長 + 兩個學期;甲師有帳號,乙師沒有。"""
    client, db = env
    make_user(db, "s", PW, roles=[Role.scheduler])
    _login(client, "s")
    s1, s2 = (
        client.post("/api/semesters", json={
            "academic_year": 115, "term": term, "template_key": "junior_high"}).json()["id"]
        for term in (1, 2)
    )
    user = make_user(db, "jia", PW, roles=[Role.teacher])
    jia = Teacher(semester_id=s1, name="甲師", user_id=user.id)
    yi = Teacher(semester_id=s1, name="乙師")
    jia2 = Teacher(semester_id=s2, name="甲師", user_id=user.id)
    db.add_all([jia, yi, jia2])
    db.commit()
    return client, db, s1, s2, jia, yi, jia2


def _notify(db, semester_id, teacher, body="10/7 第一節", title="代課通知"):
    n = ns.notify(db, semester_id=semester_id, teacher_id=teacher.id,
                  type=NotificationType.substitution_assigned, title=title, body=body)
    db.commit()
    return n.id


def _board(client, sid, **params):
    rows = client.get("/api/notifications", params={"semester_id": sid, **params}).json()
    return {r["id"]: r for r in rows}


# ── 再次提醒與原通知 ─────────────────────────────────────────
@pytest.mark.parametrize("which", ["reminder", "original"])
def test_acknowledging_either_one_updates_both(school, which):
    client, db, s1, _s2, jia, _yi, _ = school
    original = _notify(db, s1, jia)
    other = _notify(db, s1, jia, body="10/8 第二節")
    reminder = client.post(f"/api/notifications/{original}/remind").json()["id"]

    _login(client, "jia")
    target = {"reminder": reminder, "original": original}[which]
    assert client.post(f"/api/notifications/{target}/acknowledge").status_code == 200
    mine = client.get(f"/api/notifications/mine?semester_id={s1}").json()
    assert mine["unread"] == 1  # 只剩另一件事

    _login(client, "s")
    board = _board(client, s1)
    assert board[original]["acknowledged_at"] and board[reminder]["acknowledged_at"]
    assert board[other]["read_at"] is None
    assert set(_board(client, s1, unacknowledged_only=True)) == {other}


def test_reading_the_reminder_marks_the_original_read_only(school):
    client, db, s1, _s2, jia, _yi, _ = school
    original = _notify(db, s1, jia)
    reminder = client.post(f"/api/notifications/{original}/remind").json()["id"]
    _login(client, "jia")
    client.post(f"/api/notifications/{reminder}/read")
    _login(client, "s")
    row = _board(client, s1)[original]
    assert row["read_at"] and row["acknowledged_at"] is None


def test_same_content_for_another_teacher_is_untouched(school):
    client, db, s1, _s2, jia, yi, _ = school
    mine, theirs = _notify(db, s1, jia), _notify(db, s1, yi)
    _login(client, "jia")
    client.post(f"/api/notifications/{mine}/acknowledge")
    _login(client, "s")
    assert _board(client, s1)[theirs]["acknowledged_at"] is None


def test_reminding_a_reminder_keeps_one_prefix(school):
    client, db, s1, _s2, jia, _yi, _ = school
    first = client.post(f"/api/notifications/{_notify(db, s1, jia)}/remind").json()
    second = client.post(f"/api/notifications/{first['id']}/remind").json()
    assert first["title"] == second["title"] == "【再次提醒】代課通知"


def test_board_repairs_reminders_acknowledged_before_upgrade(school):
    """舊版只更新提醒那一則:看板要看得出原通知已確認。之後又指派的同一節不算已確認。"""
    client, db, s1, _s2, jia, _yi, _ = school
    original = _notify(db, s1, jia)
    reminder = client.post(f"/api/notifications/{original}/remind").json()["id"]
    row = db.get(Notification, reminder)
    row.read_at = row.acknowledged_at = clock.school_now()
    db.commit()
    again = _notify(db, s1, jia)

    board = _board(client, s1)
    assert board[original]["acknowledged_at"] is not None
    assert board[again]["acknowledged_at"] is None and board[again]["read_at"] is None


# ── 看板:帳號狀態 ───────────────────────────────────────────
def test_board_shows_account_status(school):
    client, db, s1, _s2, jia, yi, _ = school
    a, b = _notify(db, s1, jia), _notify(db, s1, yi)
    board = _board(client, s1)
    assert (board[a]["account"], board[b]["account"]) == ("ok", "none")
    jia.user.is_active = False
    db.commit()
    assert _board(client, s1)[a]["account"] == "disabled"


# ── 鈴鐺:其他學期的未讀 ─────────────────────────────────────
def test_bell_reports_unread_in_other_semesters(school):
    client, db, s1, s2, jia, yi, jia2 = school
    _notify(db, s2, jia2)
    _notify(db, s2, jia2, body="10/8 第二節")
    _notify(db, s1, yi)  # 別人的不算
    _login(client, "jia")

    data = client.get(f"/api/notifications/mine?semester_id={s1}").json()
    assert data["unread"] == 0
    assert [(o["semester_id"], o["unread"]) for o in data["others"]] == [(s2, 2)]
    assert "115" in data["others"][0]["label"]
    # 換到那個學期看,就不再列在「其他」
    there = client.get(f"/api/notifications/mine?semester_id={s2}").json()
    assert (there["unread"], there["others"]) == (2, [])


@pytest.mark.parametrize(("days", "shown"), [(0, True), (-1, False)])
def test_ended_semesters_are_not_reported(school, days, shown):
    client, db, s1, s2, _jia, _yi, jia2 = school
    _notify(db, s2, jia2)
    sem = db.get(Semester, s2)
    sem.end_date = clock.school_today() + timedelta(days=days)
    sem.start_date = sem.end_date - timedelta(days=100)
    db.commit()
    _login(client, "jia")
    data = client.get(f"/api/notifications/mine?semester_id={s1}").json()
    assert bool(data["others"]) is shown


# ── 配課:批次清除場地類型 ───────────────────────────────────
@pytest.fixture
def courses(school):
    client, _db, s1, s2, *_ = school

    def make(sid, name, room_type, room_id=None):
        cls = client.post(f"/api/class-units?semester_id={sid}", json={
            "grade": 7, "name": f"班{name}", "track": "junior_high"}).json()["id"]
        sub = client.post(f"/api/subjects?semester_id={sid}", json={"name": name}).json()["id"]
        t = client.post(f"/api/teachers?semester_id={sid}", json={"name": f"師{name}"}).json()["id"]
        r = client.post(f"/api/assignments?semester_id={sid}", json={
            "class_id": cls, "subject_id": sub, "periods_per_week": 2,
            "teachers": [{"teacher_id": t}], "block_rules": [],
            "required_room_type": room_type, "room_id": room_id})
        assert r.status_code == 201, r.json()
        return r.json()["id"]

    return client, s1, s2, make


def _types(client, sid):
    return {a["id"]: a["required_room_type"]
            for a in client.get(f"/api/assignments?semester_id={sid}").json()}


def test_clear_room_type_only_touches_selected_in_this_semester(courses):
    client, s1, s2, make = courses
    a, b, c = make(s1, "國文", "normal"), make(s1, "英文", "normal"), make(s1, "數學", None)
    elsewhere = make(s2, "國文", "normal")

    r = client.post(f"/api/assignments/clear-room-type?semester_id={s1}",
                    json={"assignment_ids": [a, c, elsewhere]})
    assert r.json() == {"cleared": 1}  # 本來就空的、別學期的不算
    assert _types(client, s1) == {a: None, b: "normal", c: None}
    assert _types(client, s2) == {elsewhere: "normal"}


def test_clear_room_type_keeps_the_assigned_room(courses):
    client, s1, _s2, make = courses
    room = client.post(f"/api/rooms?semester_id={s1}",
                       json={"name": "體育館", "room_type": "special"}).json()["id"]
    a = make(s1, "體育", "special", room)
    client.post(f"/api/assignments/clear-room-type?semester_id={s1}", json={"assignment_ids": [a]})
    row = client.get(f"/api/assignments/{a}").json()
    assert (row["required_room_type"], row["room_id"]) == (None, room)


def test_clear_room_type_needs_scheduler(courses):
    client, s1, _s2, make = courses
    a = make(s1, "國文", "normal")
    _login(client, "jia")
    r = client.post(f"/api/assignments/clear-room-type?semester_id={s1}",
                    json={"assignment_ids": [a]})
    assert r.status_code == 403
