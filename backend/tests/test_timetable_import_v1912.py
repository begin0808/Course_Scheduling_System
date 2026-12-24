"""v1.9.12 匯入已排好的課表(學期中才導入的學校)。

一節一列:班級、星期、節次、科目、教師、場地。匯成一份草稿、全部鎖定,配課自動產生。
國中範本節次表:第 1 列是早自習,「第一節」是 period_no 2,所以節次填 1 要對到 period_no 2。
"""
# 共用 test_mixed_track 的 fixture env2(參數名同名是刻意的)
# ruff: noqa: F811

from sqlalchemy import select

from app.models.assignment import CourseAssignment
from app.models.timetable import ScheduleEntry, Timetable
from tests.test_import import upload
from tests.test_mixed_track import env2  # noqa: F401  (fixture)


def _seed(client, sid):
    for name in ("701", "702"):
        client.post(f"/api/class-units?semester_id={sid}",
                    json={"grade": 7, "name": name, "track": "junior_high"})
    for name in ("國文", "數學"):
        client.post(f"/api/subjects?semester_id={sid}", json={"name": name})
    for name in ("王師", "李師"):
        client.post(f"/api/teachers?semester_id={sid}", json={"name": name, "base_periods": 20})
    client.post(f"/api/rooms?semester_id={sid}", json={"name": "自然教室", "room_type": "special"})


def _assignments(db, sid) -> dict[tuple[str, str], int]:
    db.expire_all()
    out = {}
    for a in db.scalars(select(CourseAssignment).where(CourseAssignment.semester_id == sid)):
        out[(a.scheduling_unit.name, a.subject.name)] = a.periods_per_week
    return out


def _entries(db, tt_name: str) -> list[ScheduleEntry]:
    db.expire_all()
    tt = db.scalar(select(Timetable).where(Timetable.name == tt_name))
    assert tt is not None and tt.status == "draft"
    return list(db.scalars(select(ScheduleEntry).where(ScheduleEntry.timetable_id == tt.id)))


def test_template_download(env2):
    client, _ = env2
    r = client.get("/api/import/templates/timetable")
    assert r.status_code == 200 and len(r.content) > 0


def test_import_creates_locked_draft_and_assignments(env2, env):
    client, sem = env2
    _, db = env
    sid = sem["id"]
    _seed(client, sid)
    rows = [
        ["701", "一", 1, "國文", "王師", "自然教室"],
        ["701", "週一", "第二節", "數學", "李師"],
        ["701", "星期二", "第1節", "國文", "王師"],
        ["702", 1, 2, "國文", "王師"],
    ]
    r = upload(client, "timetable", sid, rows)
    body = r.json()
    assert body["errors"] == [], body
    assert body["imported"] == 4
    assert any("已建立草稿「匯入課表」" in n and "新增配課 3 筆" in n for n in body["notes"])

    entries = _entries(db, "匯入課表")
    cells = {(e.assignment.scheduling_unit.name, e.weekday, e.period_no) for e in entries}
    assert cells == {("701", 1, 2), ("701", 1, 3), ("701", 2, 2), ("702", 1, 3)}
    assert all(e.locked and e.span == 1 for e in entries)
    room = [e for e in entries if e.room_id is not None]
    assert len(room) == 1 and room[0].room.name == "自然教室"
    assert _assignments(db, sid) == {("701", "國文"): 2, ("701", "數學"): 1, ("702", "國文"): 1}


def test_errors_write_nothing(env2, env):
    client, sem = env2
    _, db = env
    sid = sem["id"]
    _seed(client, sid)
    rows = [
        ["701", "一", 1, "國文", "王師"],
        ["801", "一", 2, "國文", "王師"],        # 第 5 列:沒有這班
        ["701", "一", 3, "國文", "陳師"],        # 第 6 列:沒有這位老師
        ["701", "一", "午休", "國文", "王師"],    # 第 7 列:午休不能排課
        ["701", "八", 1, "國文", "王師"],        # 第 8 列:星期看不懂
        ["701", "一", 20, "國文", "王師"],       # 第 9 列:沒有第 20 節
    ]
    body = upload(client, "timetable", sid, rows).json()
    assert body["imported"] == 0
    errs = "\n".join(body["errors"])
    for idx in (5, 6, 7, 8, 9):
        assert f"第 {idx} 列" in errs
    assert "第 4 列" not in errs
    db.expire_all()
    assert db.scalars(select(Timetable)).all() == []
    assert _assignments(db, sid) == {}


def test_group_cells_and_teacher_clash_are_skipped(env2, env):
    client, sem = env2
    _, db = env
    sid = sem["id"]
    _seed(client, sid)
    rows = [
        ["701", "一", 1, "國文", "王師"],
        ["701", "一", 1, "國文", "王師"],        # 和上一列一模一樣:只算一次
        ["701", "二", 1, "國文", "王師"],
        ["701", "二", 1, "數學", "李師"],        # 同一班同一節兩筆:跑班或分組,兩筆都略過
        ["702", "一", 1, "數學", "王師"],        # 王師同一時段已在 701:這一節不排
    ]
    body = upload(client, "timetable", sid, rows).json()
    assert body["errors"] == [], body
    assert body["imported"] == 1
    notes = "\n".join(body["notes"])
    assert "第 5 列和第 4 列重複" in notes
    assert "701 週二第一節有 2 筆課(國文、數學)" in notes
    assert "第 8 列 702 週一第一節「數學」沒排進去:王師老師同一時段已經在 701 上課" in notes
    # 撞堂的那一節配課照算(工作台會出現一節還沒排);跑班那一節不算
    assert _assignments(db, sid) == {("701", "國文"): 1, ("702", "數學"): 1}
    assert len(_entries(db, "匯入課表")) == 1


def test_reuses_existing_assignment_and_names_second_draft(env2, env):
    client, sem = env2
    _, db = env
    sid = sem["id"]
    _seed(client, sid)
    cls = {c["name"]: c["id"] for c in client.get(f"/api/class-units?semester_id={sid}").json()}
    subj = {s["name"]: s["id"] for s in client.get(f"/api/subjects?semester_id={sid}").json()}
    tch = {t["name"]: t["id"] for t in client.get(f"/api/teachers?semester_id={sid}").json()}
    r = client.post(f"/api/assignments?semester_id={sid}", json={
        "class_id": cls["701"], "subject_id": subj["國文"], "periods_per_week": 1,
        "teachers": [{"teacher_id": tch["王師"]}], "block_rules": [],
    })
    assert r.status_code in (200, 201), r.text
    rows = [["701", "一", 1, "國文", "王師"], ["701", "二", 1, "國文", "王師"]]
    body = upload(client, "timetable", sid, rows).json()
    assert body["errors"] == [], body
    notes = "\n".join(body["notes"])
    assert "新增配課 0 筆,沿用既有配課 1 筆" in notes
    assert "701「國文」的配課原本每週 1 節,課表上有 2 節,已改成 2 節" in notes
    assert _assignments(db, sid) == {("701", "國文"): 2}

    body = upload(client, "timetable", sid, rows).json()
    assert any("已建立草稿「匯入課表 2」" in n for n in body["notes"])
    assert len(_entries(db, "匯入課表 2")) == 2
