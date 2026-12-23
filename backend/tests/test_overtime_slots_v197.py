"""v1.9.7 課表上指定超鐘點節次。

學校慣例(FB 老師提問):課表排定後,由超鐘點老師指定週課表的哪幾節是固定超鐘點,
課表上標「(超)」。組長在課表查詢的教師課表逐格標記;匯出教師課表那幾格加註「(超)」。
標記跟著學期與老師的時段存,重新發布後那一格沒有他的課就不算、不印。
"""

import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.models.assignment import CourseAssignment
from app.models.basedata import Teacher
from app.models.timetable import ScheduleEntry
from app.models.user import Role
from app.services.overtime import overtime_report
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import SEM_END, SEM_START
from tests.test_substitutions import _World


@pytest.fixture
def w(env):
    client, db = env
    make_user(db, "s", PW, roles=[Role.scheduler])
    client.post("/api/auth/login", json={"username": "s", "password": PW})
    sid = client.post("/api/semesters", json={
        "academic_year": 115, "term": 1, "template_key": "junior_high",
        "start_date": SEM_START.isoformat(), "end_date": SEM_END.isoformat(),
    }).json()["id"]
    world = _World(client, db, sid)
    tid = world.teacher("王師", ["國文"])
    _, world.p1 = world.place("王師", "國文", "701", 0)   # 週三第一節
    _, world.p2 = world.place("王師", "國文", "702", 1)   # 週三第二節
    world.publish()
    # 配 2 節、應授 1 節 → 超鐘點 1 節
    t = db.get(Teacher, tid)
    t.base_periods = 1
    db.commit()
    world.tid = tid
    return world


def _put(w, slots):
    return w.client.put(
        f"/api/overtime-slots/{w.tid}{w.q}",
        json={"slots": [{"weekday": d, "period_no": p} for d, p in slots]},
    )


def _mine(w):
    rows = w.client.get(f"/api/overtime-slots{w.q}").json()
    return next(r for r in rows if r["teacher_id"] == w.tid)


def _cells(resp) -> str:
    assert resp.status_code == 200, resp.text
    wb = load_workbook(io.BytesIO(resp.content))
    return "\n".join(str(v) for ws in wb for row in ws.iter_rows(values_only=True)
                     for v in row if v)


def test_overtime_teacher_listed_before_any_mark(w):
    row = _mine(w)
    assert row["overtime"] == 1
    assert row["marked"] == 0
    assert row["slots"] == [] and row["stale"] == []


def test_mark_a_cell_and_it_counts(w):
    r = _put(w, [(3, w.p2)])
    assert r.status_code == 200, r.text
    assert r.json()["marked"] == 1
    row = _mine(w)
    assert row["slots"] == [{"weekday": 3, "period_no": w.p2}]
    assert row["marked"] == 1
    # 送空清單 = 全部取消
    assert _put(w, []).json()["marked"] == 0
    assert _mine(w)["slots"] == []


def test_marking_more_than_overtime_is_allowed_but_counted(w):
    r = _put(w, [(3, w.p1), (3, w.p2)])
    assert r.status_code == 200
    assert r.json()["marked"] == 2 and r.json()["overtime"] == 1


def test_cell_without_this_teachers_class_is_rejected(w):
    r = _put(w, [(3, w.p2 + 1)])
    assert r.status_code == 400
    assert "不是王師老師的課" in r.json()["detail"]
    assert _mine(w)["slots"] == []


def test_teacher_export_marks_cell_and_class_export_does_not(w):
    _put(w, [(3, w.p2)])
    teacher = _cells(w.client.get(
        f"/api/export/timetable{w.q}&view=teacher&target_id={w.tid}&fmt=xlsx"))
    assert "國文（超）" in teacher
    assert teacher.count("（超）") == 1
    klass = _cells(w.client.get(
        f"/api/export/timetable{w.q}&view=class&target_id={w.classes['702']}&fmt=xlsx"))
    assert "（超）" not in klass
    # 全校教師總表也有
    school = _cells(w.client.get(f"/api/export/school.xlsx{w.q}&view=teacher"))
    assert "國文（超）" in school


def test_mark_left_behind_after_class_moves_is_stale(w):
    _put(w, [(3, w.p2)])
    # 重新發布後那一節沒有王師的課(這裡直接把那一格搬到週四模擬)
    e = w.db.scalar(select(ScheduleEntry).where(ScheduleEntry.period_no == w.p2,
                                                ScheduleEntry.weekday == 3))
    e.weekday = 4
    w.db.commit()
    row = _mine(w)
    assert row["slots"] == []
    assert row["stale"] == [{"weekday": 3, "period_no": w.p2}]
    assert row["marked"] == 0
    teacher = _cells(w.client.get(
        f"/api/export/timetable{w.q}&view=teacher&target_id={w.tid}&fmt=xlsx"))
    assert "（超）" not in teacher
    # 再標一次就換成新的那一格,舊的清掉
    assert _put(w, [(4, w.p2)]).json()["stale"] == []


def test_alternate_week_class_counts_half(w):
    a = w.db.scalars(select(CourseAssignment)).all()
    for x in a:
        x.week_parity = "odd"
    w.db.commit()
    assert _put(w, [(3, w.p1)]).json()["marked"] == 0.5


def test_roles(w, env):
    client, db = env
    make_user(db, "d", PW, roles=[Role.director])
    make_user(db, "t", PW, roles=[Role.teacher])
    _put(w, [(3, w.p2)])

    client.post("/api/auth/login", json={"username": "d", "password": PW})
    row = _mine(w)
    assert row["overtime"] == 1 and row["marked"] == 1
    assert _put(w, []).status_code == 403

    client.post("/api/auth/login", json={"username": "t", "password": PW})
    row = _mine(w)
    # 老師看得到哪幾格是「超」,看不到別人的超鐘點節數
    assert row["slots"] == [{"weekday": 3, "period_no": w.p2}]
    assert row["overtime"] is None and row["marked"] is None
    assert _put(w, []).status_code == 403


def test_no_published_timetable(env):
    client, db = env
    make_user(db, "s", PW, roles=[Role.scheduler])
    client.post("/api/auth/login", json={"username": "s", "password": PW})
    sid = client.post("/api/semesters", json={
        "academic_year": 115, "term": 1, "template_key": "junior_high",
        "start_date": SEM_START.isoformat(), "end_date": SEM_END.isoformat(),
    }).json()["id"]
    w = _World(client, db, sid)
    tid = w.teacher("王師", ["國文"])
    r = client.put(f"/api/overtime-slots/{tid}?semester_id={sid}",
                   json={"slots": [{"weekday": 3, "period_no": 1}]})
    assert r.status_code == 400
    assert "還沒有發布課表" in r.json()["detail"]


def test_overtime_report_shows_marked_cells(w):
    _put(w, [(3, w.p2)])
    wang = next(t for t in overtime_report(w.db, w.sid).teachers if t.name == "王師")
    assert wang.marked == 1
    assert len(wang.marked_slots) == 1 and wang.marked_slots[0].startswith("週三")
    r = w.client.get(f"/api/assignments/overtime/export{w.q}")
    assert wang.marked_slots[0] in _cells(r)
