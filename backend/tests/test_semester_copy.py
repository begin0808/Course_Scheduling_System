"""開新學期複製測試。對應 M1-5 驗收標準。"""

import pytest

from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW


@pytest.fixture
def populated(env):
    """已登入教學組長 + 一個含完整基礎資料的來源學期。回傳 (client, source_id)。"""
    client, db = env
    make_user(db, "s", PW, roles=[Role.scheduler])
    client.post("/api/auth/login", json={"username": "s", "password": PW})
    sem = client.post(
        "/api/semesters", json={"academic_year": 115, "term": 1, "template_key": "junior_high"}
    ).json()
    sid = sem["id"]
    # 科目已由範本帶入;再加教師(含科目+時段規則)、場地、班級
    subs = client.get(f"/api/subjects?semester_id={sid}").json()
    t = client.post(
        f"/api/teachers?semester_id={sid}",
        json={"name": "王老師", "base_periods": 20, "subject_ids": [subs[0]["id"]]},
    ).json()
    client.put(
        f"/api/teachers/{t['id']}/time-rules",
        json=[{"weekday": 1, "period_no": 2, "rule_type": "unavailable"}],
    )
    client.post(f"/api/rooms?semester_id={sid}", json={"name": "理化教室", "room_type": "special"})
    for grade in (1, 2, 3):
        client.post(
            f"/api/class-units?semester_id={sid}",
            json={"grade": grade, "name": f"{grade}年甲", "track": "junior_high",
                  "homeroom_teacher_id": t["id"]},
        )
    return client, sid


def _copy(client, sid, **kwargs):
    body = {"academic_year": 116, "term": 1, **kwargs}
    return client.post(f"/api/semesters/{sid}/copy", json=body)


def test_copy_all_and_counts(populated):
    client, sid = populated
    r = _copy(client, sid, grade_promotion=False)
    assert r.status_code == 201
    new = r.json()
    nid = new["id"]
    assert new["label"] == "116 學年度第 1 學期"
    # 各實體數量一致
    assert len(client.get(f"/api/subjects?semester_id={nid}").json()) == \
        len(client.get(f"/api/subjects?semester_id={sid}").json())
    assert len(client.get(f"/api/teachers?semester_id={nid}").json()) == 1
    assert len(client.get(f"/api/rooms?semester_id={nid}").json()) == 1
    assert len(client.get(f"/api/class-units?semester_id={nid}").json()) == 3
    assert len(new["period_tables"]) == 1


def test_copy_is_independent(populated):
    """驗收:改來源學期教師不影響新學期。"""
    client, sid = populated
    nid = _copy(client, sid, grade_promotion=False).json()["id"]
    src_teacher = client.get(f"/api/teachers?semester_id={sid}").json()[0]
    # 改來源教師姓名
    client.patch(f"/api/teachers/{src_teacher['id']}", json={"name": "改名了"})
    # 新學期教師不受影響
    new_teacher = client.get(f"/api/teachers?semester_id={nid}").json()[0]
    assert new_teacher["name"] == "王老師"
    assert new_teacher["id"] != src_teacher["id"]


def test_grade_promotion_and_graduation(populated):
    """驗收:年級進位正確,畢業年級(國中三年級)移除。"""
    client, sid = populated
    nid = _copy(client, sid, grade_promotion=True).json()["id"]
    classes = client.get(f"/api/class-units?semester_id={nid}").json()
    grades = sorted(c["grade"] for c in classes)
    # 原 1,2,3 → 進位 2,3,(4 畢業移除)
    assert grades == [2, 3]


def test_no_promotion_keeps_grades(populated):
    client, sid = populated
    nid = _copy(client, sid, grade_promotion=False).json()["id"]
    grades = sorted(c["grade"] for c in client.get(f"/api/class-units?semester_id={nid}").json())
    assert grades == [1, 2, 3]


def test_teacher_subjects_and_rules_copied(populated):
    client, sid = populated
    nid = _copy(client, sid, grade_promotion=False).json()["id"]
    nt = client.get(f"/api/teachers?semester_id={nid}").json()[0]
    assert len(nt["subjects"]) == 1
    rules = client.get(f"/api/teachers/{nt['id']}/time-rules").json()
    assert len(rules) == 1 and rules[0]["rule_type"] == "unavailable"


def test_class_relations_remapped_to_new_semester(populated):
    """複製後班級的導師/節次表指向新學期的實體,非來源學期。"""
    client, sid = populated
    nid = _copy(client, sid, grade_promotion=False).json()["id"]
    new_teacher_ids = {t["id"] for t in client.get(f"/api/teachers?semester_id={nid}").json()}
    for c in client.get(f"/api/class-units?semester_id={nid}").json():
        assert c["homeroom_teacher_id"] in new_teacher_ids


def test_selective_copy_subjects_only(populated):
    client, sid = populated
    r = _copy(client, sid, subjects=True, teachers=False, rooms=False, classes=False,
              period_tables=False, grade_promotion=False)
    nid = r.json()["id"]
    assert len(client.get(f"/api/subjects?semester_id={nid}").json()) > 0
    assert client.get(f"/api/teachers?semester_id={nid}").json() == []
    assert client.get(f"/api/class-units?semester_id={nid}").json() == []


def test_copy_to_existing_target_409(populated):
    client, sid = populated
    assert _copy(client, sid, grade_promotion=False).status_code == 201
    assert _copy(client, sid, grade_promotion=False).status_code == 409  # 116/1 已存在


# ── M6-4:起訖日與排課偏好設定要跟著複製 ─────────────────────
def test_copy_carries_the_new_semester_dates(populated):
    """新學期的起訖日由呼叫端明確給(不能沿用來源:那是上學期的日期)。

    漏了它,請假展開、今日看板、代課的「已上過」判定全部失準,而且畫面上看不出哪裡不對。
    """
    client, sid = populated
    r = _copy(client, sid, grade_promotion=False,
              start_date="2027-02-01", end_date="2027-06-30")
    assert r.status_code == 201
    new = r.json()
    assert new["start_date"] == "2027-02-01"
    assert new["end_date"] == "2027-06-30"


def test_copy_rejects_reversed_dates(populated):
    client, sid = populated
    r = _copy(client, sid, grade_promotion=False,
              start_date="2027-06-30", end_date="2027-02-01")
    assert r.status_code == 422


def test_copy_carries_the_constraint_config(populated):
    """軟約束權重跟著走:不帶的話新學期悄悄回到預設值,上學期調好的偏好就白調了。"""
    client, sid = populated
    client.put(f"/api/solver/config?semester_id={sid}",
               json={"daily_subject_cap": 3, "weights": {"S2": 40}})
    source_cfg = client.get(f"/api/solver/config?semester_id={sid}").json()

    nid = _copy(client, sid, grade_promotion=False).json()["id"]
    new_cfg = client.get(f"/api/solver/config?semester_id={nid}").json()

    assert new_cfg["daily_subject_cap"] == 3
    assert new_cfg["weights"]["S2"] == 40
    assert new_cfg["weights"] == source_cfg["weights"]


def test_copy_can_skip_the_constraint_config(populated):
    """明確不勾選時,新學期回到預設值(而不是靜默地總是如此)。"""
    client, sid = populated
    client.put(f"/api/solver/config?semester_id={sid}",
               json={"daily_subject_cap": 3, "weights": {"S2": 40}})

    nid = _copy(client, sid, grade_promotion=False, constraint_config=False).json()["id"]
    cfg = client.get(f"/api/solver/config?semester_id={nid}").json()
    assert cfg["daily_subject_cap"] == 2  # 預設值
    assert cfg["weights"]["S2"] != 40


# ── v1.9.4:同學年第 1 學期 → 第 2 學期,配課與課表一起帶 ─────────────────


@pytest.fixture
def scheduled(populated):
    """來源學期再加上配課(單班、跑班群組、單雙週組)與一份已發布課表。

    回傳 (client, sid, info):info 記下來源的教師/場地 id,供比對新學期已換成新 id。
    """
    client, sid = populated
    subs = client.get(f"/api/subjects?semester_id={sid}").json()
    teacher = client.get(f"/api/teachers?semester_id={sid}").json()[0]
    t2 = client.post(
        f"/api/teachers?semester_id={sid}", json={"name": "李老師", "base_periods": 20}
    ).json()
    room = client.get(f"/api/rooms?semester_id={sid}").json()[0]
    classes = {c["grade"]: c for c in client.get(f"/api/class-units?semester_id={sid}").json()}
    c1, c2 = classes[1], classes[2]
    # 單班:2 節連堂,指定場地並綁死
    single = client.post(f"/api/assignments?semester_id={sid}", json={
        "class_id": c1["id"], "subject_id": subs[0]["id"], "periods_per_week": 2,
        "teachers": [{"teacher_id": teacher["id"]}],
        "block_rules": [{"block_size": 2, "count_per_week": 1}],
        "room_id": room["id"], "lock_room": True,
    }).json()
    # 跑班群組:兩組同一節
    group = client.post(
        f"/api/scheduling-units?semester_id={sid}",
        json={"name": "英語分組", "class_ids": [c1["id"], c2["id"]]},
    ).json()
    g1 = client.post(f"/api/assignments?semester_id={sid}", json={
        "scheduling_unit_id": group["id"], "subject_id": subs[1]["id"], "periods_per_week": 1,
        "teachers": [{"teacher_id": teacher["id"]}],
    }).json()
    g2 = client.post(f"/api/assignments?semester_id={sid}", json={
        "scheduling_unit_id": group["id"], "subject_id": subs[2]["id"], "periods_per_week": 1,
        "teachers": [{"teacher_id": t2["id"]}],
    }).json()
    # 單雙週組:單週、雙週各一筆
    alt = client.post(
        f"/api/alternate-units?semester_id={sid}", json={"class_id": c2["id"]}
    ).json()
    for parity, subj, tid in (("odd", subs[3], teacher["id"]), ("even", subs[4], t2["id"])):
        r = client.post(f"/api/assignments?semester_id={sid}", json={
            "scheduling_unit_id": alt["id"], "subject_id": subj["id"], "periods_per_week": 1,
            "teachers": [{"teacher_id": tid}], "week_parity": parity,
        })
        assert r.status_code == 201, r.text
    for a in (single, g1, g2):
        assert "id" in a, a

    tt = client.post(f"/api/timetables?semester_id={sid}", json={"name": "草稿A"}).json()
    r = client.post(f"/api/timetables/{tt['id']}/entries", json={
        "course_assignment_id": single["id"], "weekday": 2, "period_no": 2, "span": 2,
    })
    assert r.status_code == 201, r.text
    entry_id = next(
        e["id"] for e in r.json()["entries"] if e["course_assignment_id"] == single["id"]
    )
    client.post(f"/api/timetables/{tt['id']}/entries/{entry_id}/lock")
    r = client.post(f"/api/timetables/{tt['id']}/entries", json={
        "course_assignment_id": g1["id"], "weekday": 3, "period_no": 4,
    })
    assert r.status_code == 201, r.text
    r = client.post(f"/api/timetables/{tt['id']}/publish?force=true")
    assert r.status_code == 200, r.text
    # 發布後再改來源草稿不該影響:複製的是「已發布」那份
    client.post(f"/api/timetables?semester_id={sid}", json={"name": "草稿B"})
    info = {"teacher_ids": {teacher["id"], t2["id"]}, "room_id": room["id"],
            "entries": r.json()["entries"]}
    return client, sid, info


def _copy_term2(client, sid, **kwargs):
    body = {"academic_year": 115, "term": 2, "grade_promotion": False,
            "assignments": True, "timetable": True, **kwargs}
    return client.post(f"/api/semesters/{sid}/copy", json=body)


def test_term2_copy_brings_assignments(scheduled):
    client, sid, info = scheduled
    r = _copy_term2(client, sid)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    src = client.get(f"/api/assignments?semester_id={sid}").json()
    new = client.get(f"/api/assignments?semester_id={nid}").json()
    assert len(new) == len(src) == 5

    def shape(a):
        return (a["scheduling_unit"]["unit_type"], a["scheduling_unit"]["name"],
                tuple(sorted(c["name"] for c in a["scheduling_unit"]["classes"])),
                a["subject"]["name"], a["periods_per_week"], a["week_parity"],
                tuple(t["name"] for t in a["teachers"]),
                tuple((b["block_size"], b["count_per_week"]) for b in a["block_rules"]),
                a["lock_room"], a["room_id"] is not None)
    assert sorted(map(shape, new)) == sorted(map(shape, src))

    # 全部指向新學期的班級、教師、場地,不是來源學期的
    new_class_ids = {c["id"] for c in client.get(f"/api/class-units?semester_id={nid}").json()}
    new_room_ids = {x["id"] for x in client.get(f"/api/rooms?semester_id={nid}").json()}
    for a in new:
        assert a["semester_id"] == nid
        assert {c["id"] for c in a["scheduling_unit"]["classes"]} <= new_class_ids
        assert not {t["teacher_id"] for t in a["teachers"]} & info["teacher_ids"]
        if a["room_id"] is not None:
            assert a["room_id"] in new_room_ids
    # 跑班群組、單雙週組各一個
    assert [u["name"] for u in client.get(f"/api/scheduling-units?semester_id={nid}").json()] \
        == ["英語分組"]
    assert len(client.get(f"/api/alternate-units?semester_id={nid}").json()) == 1


def test_term2_copy_brings_published_timetable_as_draft(scheduled):
    client, sid, info = scheduled
    nid = _copy_term2(client, sid).json()["id"]
    tts = client.get(f"/api/timetables?semester_id={nid}").json()
    assert len(tts) == 1
    assert tts[0]["status"] == "draft"
    assert tts[0]["name"] == "第1學期課表"
    tt = client.get(f"/api/timetables/{tts[0]['id']}").json()

    def slot(e):
        return (e["subject"], e["weekday"], e["period_no"], e["span"], e["locked"],
                tuple(e["classes"]), tuple(e["teachers"]), e["room"])
    assert sorted(map(slot, tt["entries"])) == sorted(map(slot, info["entries"]))
    new_ids = {a["id"] for a in client.get(f"/api/assignments?semester_id={nid}").json()}
    assert {e["course_assignment_id"] for e in tt["entries"]} <= new_ids
    assert any(e["locked"] for e in tt["entries"])


def test_term2_copy_without_timetable(scheduled):
    client, sid, _ = scheduled
    nid = _copy_term2(client, sid, timetable=False).json()["id"]
    assert len(client.get(f"/api/assignments?semester_id={nid}").json()) == 5
    assert client.get(f"/api/timetables?semester_id={nid}").json() == []


def test_copy_default_leaves_assignments_behind(scheduled):
    """沒勾的話照舊只複製基礎資料(舊版 API 呼叫不受影響)。"""
    client, sid, _ = scheduled
    r = client.post(f"/api/semesters/{sid}/copy",
                    json={"academic_year": 115, "term": 2, "grade_promotion": False})
    nid = r.json()["id"]
    assert client.get(f"/api/assignments?semester_id={nid}").json() == []
    assert client.get(f"/api/timetables?semester_id={nid}").json() == []


def test_term2_copy_with_no_published_timetable(populated):
    """來源學期還沒發布課表:配課照樣複製,課表就不建。"""
    client, sid = populated
    r = _copy_term2(client, sid)
    assert r.status_code == 201, r.text
    assert client.get(f"/api/timetables?semester_id={r.json()['id']}").json() == []


@pytest.mark.parametrize("extra, msg", [
    ({"grade_promotion": True}, "年級進位"),
    ({"classes": False}, "班級、科目、教師"),
    ({"teachers": False}, "班級、科目、教師"),
    ({"assignments": False}, "配課也要一起複製"),
    ({"period_tables": False}, "節次表"),
])
def test_term2_copy_rejects_inconsistent_options(scheduled, extra, msg):
    client, sid, _ = scheduled
    r = _copy_term2(client, sid, **extra)
    assert r.status_code == 400
    assert msg in r.json()["detail"]


def _copy_next_year(client, sid, **kwargs):
    """換學年、年級不進位(v1.9.17):班級當成固定的位置,配課整份沿用。"""
    return _copy_term2(client, sid, academic_year=116, term=1, **kwargs)


def test_next_year_copy_brings_assignments_and_groups(scheduled):
    client, sid, info = scheduled
    r = _copy_next_year(client, sid)
    assert r.status_code == 201, r.text
    nid = r.json()["id"]

    def grades(i):
        return sorted(
            (c["grade"], c["name"])
            for c in client.get(f"/api/class-units?semester_id={i}").json()
        )
    assert grades(nid) == grades(sid)  # 沒有升級、最高年級也沒有少掉

    def shape(a):
        return (a["scheduling_unit"]["unit_type"], a["scheduling_unit"]["name"],
                tuple(sorted(c["name"] for c in a["scheduling_unit"]["classes"])),
                a["subject"]["name"], a["periods_per_week"], a["week_parity"],
                tuple(t["name"] for t in a["teachers"]),
                tuple((b["block_size"], b["count_per_week"]) for b in a["block_rules"]))
    src = client.get(f"/api/assignments?semester_id={sid}").json()
    new = client.get(f"/api/assignments?semester_id={nid}").json()
    assert len(new) == 5
    assert sorted(map(shape, new)) == sorted(map(shape, src))
    assert not {t["teacher_id"] for a in new for t in a["teachers"]} & info["teacher_ids"]
    assert [u["name"] for u in client.get(f"/api/scheduling-units?semester_id={nid}").json()] \
        == ["英語分組"]
    assert len(client.get(f"/api/alternate-units?semester_id={nid}").json()) == 1


def test_next_year_copy_names_the_draft_with_the_year(scheduled):
    """換學年的草稿寫出學年度,不然看起來像新學年自己的課表。"""
    client, sid, info = scheduled
    nid = _copy_next_year(client, sid).json()["id"]
    tts = client.get(f"/api/timetables?semester_id={nid}").json()
    assert [(t["name"], t["status"]) for t in tts] == [("115學年度第1學期課表", "draft")]
    entries = client.get(f"/api/timetables/{tts[0]['id']}").json()["entries"]
    assert len(entries) == len(info["entries"])


def test_next_year_copy_still_rejects_promotion(scheduled):
    client, sid, _ = scheduled
    r = _copy_next_year(client, sid, grade_promotion=True)
    assert r.status_code == 400
    assert "關掉年級進位" in r.json()["detail"]
