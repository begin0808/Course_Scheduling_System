"""v1.9.15 教師、科目、場地、班級的排列順序。

先前清單照電腦字碼排:「二甲、二乙、二丙」會排成「二丙、二乙、二甲」,教師名單也看不出規則。
現在四類資料各有「排序」:新增時接在最後(Excel 匯入照檔案順序),組長可以自己改;
升級時既有資料依甲乙丙、一二三、1 2 3 的自然順序編號。
"""

import importlib.util
from pathlib import Path

import pytest

from app.core.ordering import natural_key
from app.models.basedata import ClassUnit, Teacher
from app.models.semester import Semester
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW


def test_natural_key_orders_stems_and_numbers():
    names = ["二丙", "二甲", "三年十二班", "二乙", "1年10班", "一乙", "三年二班", "1年2班", "一甲"]
    assert sorted(names, key=natural_key) == [
        "一甲", "一乙", "1年2班", "1年10班", "二甲", "二乙", "二丙", "三年二班", "三年十二班"]
    assert sorted(["903", "910", "901"], key=natural_key) == ["901", "903", "910"]


def test_migration_uses_the_same_natural_order():
    """遷移裡複製了一份 natural_key(遷移要固定),兩份要排出一樣的結果。"""
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0029_sort_order.py"
    spec = importlib.util.spec_from_file_location("m0029", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    names = ["二丙", "甲", "十一班", "九班", "703", "701", "王小明", "李小華", "1年2班", "二甲"]
    assert sorted(names, key=mod._natural_key) == sorted(names, key=natural_key)


@pytest.fixture
def school(env):
    client, db = env
    make_user(db, "s", PW, roles=[Role.scheduler])
    client.post("/api/auth/login", json={"username": "s", "password": PW})
    sid = client.post("/api/semesters", json={
        "academic_year": 115, "term": 1, "template_key": "elementary"}).json()["id"]
    return client, db, sid


def _names(client, path, sid):
    return [x["name"] for x in client.get(f"/api/{path}?semester_id={sid}").json()]


def test_new_rows_follow_creation_order_and_can_be_moved(school):
    client, _db, sid = school
    for name in ("陳小美", "王小明", "李小華"):
        client.post(f"/api/teachers?semester_id={sid}", json={"name": name})
    assert _names(client, "teachers", sid) == ["陳小美", "王小明", "李小華"]

    li = client.get(f"/api/teachers?semester_id={sid}").json()[2]
    assert li["sort_order"] == 3
    r = client.patch(f"/api/teachers/{li['id']}", json={"name": "李小華", "sort_order": 0})
    assert r.status_code == 200, r.json()
    assert _names(client, "teachers", sid) == ["李小華", "陳小美", "王小明"]

    # 修改時沒給排序就不變
    wang = client.get(f"/api/teachers?semester_id={sid}").json()[2]
    client.patch(f"/api/teachers/{wang['id']}", json={"name": "王小明", "base_periods": 18})
    assert _names(client, "teachers", sid)[2] == "王小明"


def test_classes_group_by_grade_then_order(school):
    client, _db, sid = school
    for grade, name in ((2, "二甲"), (1, "一甲"), (2, "二乙"), (1, "一乙")):
        client.post(f"/api/class-units?semester_id={sid}",
                    json={"grade": grade, "name": name, "track": "elementary"})
    assert _names(client, "class-units", sid) == ["一甲", "一乙", "二甲", "二乙"]


def test_rows_added_in_one_flush_keep_their_order(db):
    """Excel 匯入一次加好幾列:照加入的順序編號,接在既有資料後面。"""
    sem = Semester(academic_year=115, term=1)
    db.add(sem)
    db.flush()
    db.add(Teacher(semester_id=sem.id, name="甲師", sort_order=7))
    db.flush()
    for name in ("丙師", "乙師", "丁師"):
        db.add(Teacher(semester_id=sem.id, name=name))
    db.add(ClassUnit(semester_id=sem.id, grade=1, name="一甲", track="elementary"))
    db.flush()
    got = {t.name: t.sort_order for t in db.query(Teacher).all()}
    assert got == {"甲師": 7, "丙師": 8, "乙師": 9, "丁師": 10}
    assert db.query(ClassUnit).one().sort_order == 1


def test_subjects_from_template_keep_template_order_and_copy_keeps_order(school):
    client, _db, sid = school
    subjects = client.get(f"/api/subjects?semester_id={sid}").json()
    assert [s["sort_order"] for s in subjects] == list(range(1, len(subjects) + 1))
    last = subjects[-1]
    client.patch(f"/api/subjects/{last['id']}", json={"name": last["name"], "sort_order": 0})
    first_name = last["name"]

    r = client.post(f"/api/semesters/{sid}/copy", json={
        "academic_year": 116, "term": 1, "grade_promotion": False})
    assert r.status_code == 201, r.json()
    assert _names(client, "subjects", r.json()["id"])[0] == first_name


def test_reorder_endpoint_moves_only_the_given_rows(school):
    client, _db, sid = school
    for name in ("甲師", "乙師", "丙師", "丁師"):
        client.post(f"/api/teachers?semester_id={sid}", json={"name": name})
    t = {x["name"]: x["id"] for x in client.get(f"/api/teachers?semester_id={sid}").json()}

    # 篩選後只看到乙、丁兩位,把丁移到乙前面:其他人位置不動
    r = client.put("/api/sort-order", json={"kind": "teachers", "ids": [t["丁師"], t["乙師"]]})
    assert r.status_code == 204, r.text
    assert _names(client, "teachers", sid) == ["甲師", "丁師", "丙師", "乙師"]
    orders = [x["sort_order"] for x in client.get(f"/api/teachers?semester_id={sid}").json()]
    assert orders == [1, 2, 3, 4]

    # 整份送來:照送來的順序
    ids = [t["丙師"], t["甲師"], t["乙師"], t["丁師"]]
    assert client.put("/api/sort-order", json={"kind": "teachers", "ids": ids}).status_code == 204
    assert _names(client, "teachers", sid) == ["丙師", "甲師", "乙師", "丁師"]

    bad = client.put("/api/sort-order", json={"kind": "teachers", "ids": [t["甲師"], 999999]})
    assert bad.status_code == 400
    dup = client.put("/api/sort-order", json={"kind": "teachers", "ids": [t["甲師"], t["甲師"]]})
    assert dup.status_code == 400


def test_reorder_classes_stays_within_grade(school):
    client, _db, sid = school
    for grade, name in ((1, "一甲"), (1, "一乙"), (2, "二甲")):
        client.post(f"/api/class-units?semester_id={sid}",
                    json={"grade": grade, "name": name, "track": "elementary"})
    c = {x["name"]: x["id"] for x in client.get(f"/api/class-units?semester_id={sid}").json()}
    r = client.put("/api/sort-order", json={"kind": "class-units", "ids": [c["一乙"], c["一甲"]]})
    assert r.status_code == 204
    assert _names(client, "class-units", sid) == ["一乙", "一甲", "二甲"]
