"""v1.9.10 跑班群組的課調課時,標出「同一批班級的跑班」節次。

組長回報:整個年級的國英數綁成跑班群組,讓資源班學生抽離。這種課跟一般課互換,
抽離的學生會在原班少上一科、又在資源班沒課可上;只能跟同一批班級的跑班互換。
系統不硬擋,只在每個選項標 same_group,畫面預設只列這些。
"""
# 共用 test_substitutions 的 fixture env2(參數名同名是刻意的)
# ruff: noqa: F811

from tests.test_substitutions import env2  # noqa: F401  (fixture)


def _group(w, name: str, classes: list[str]) -> int:
    r = w.client.post(f"/api/scheduling-units{w.q}", json={
        "name": name, "class_ids": [w.klass(c) for c in classes]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _place_group(w, teacher: str, subject: str, gid: int, period_idx: int, weekday: int = 3):
    slots = [p for p in w.client.get(
        f"/api/class-units/{w.klass('701')}/period-table").json()["periods"]
        if p["weekday"] == weekday and p["type"] == "regular"]
    a = w.client.post(f"/api/assignments{w.q}", json={
        "scheduling_unit_id": gid, "subject_id": w.subject(subject),
        "periods_per_week": 1, "teachers": [{"teacher_id": w.teachers[teacher]}],
        "block_rules": [],
    })
    assert a.status_code == 201, a.text
    pno = slots[period_idx]["period_no"]
    r = w.client.post(f"/api/timetables/{w.tt}/entries", json={
        "course_assignment_id": a.json()["id"], "weekday": weekday, "period_no": pno, "span": 1})
    assert r.status_code == 201, r.text
    return pno


def _options(w, affected_id: int, teacher: str) -> dict:
    r = w.client.get(
        f"/api/affected-periods/{affected_id}/swap-options?teacher_id={w.teachers[teacher]}")
    assert r.status_code == 200, r.text
    return r.json()


def test_group_lesson_marks_same_batch_options(env2):
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("李師", ["數學", "自然", "選修"])
    zh = _group(w, "七年級國文", ["701", "702", "資源"])
    ma = _group(w, "七年級數學", ["701", "702", "資源"])
    el = _group(w, "七年級選修", ["701", "702"])          # 班級不一樣
    _place_group(w, "王師", "國文", zh, 0)                 # 週三第一節(請假)
    p_math = _place_group(w, "李師", "數學", ma, 2)
    _, p_sci = w.place("李師", "自然", "701", 3)
    p_el = _place_group(w, "李師", "選修", el, 4)
    w.publish()
    affected = w.leave("王師")

    body = _options(w, affected[0]["id"], "李師")
    assert body["affected_group"] is True
    opts = {(o["date"], o["period_no"]): o for p in body["partners"] for o in p["options"]}
    by_pno = {}
    for (_, pno), o in opts.items():
        by_pno.setdefault(pno, set()).add(o["same_group"])
    assert by_pno[p_math] == {True}          # 同一批班級的跑班
    assert by_pno[p_sci] == {False}          # 一般課
    assert by_pno[p_el] == {False}           # 跑班但班級不一樣
    # 不硬擋:一般課的節次還是列在可以換的清單裡
    assert p_sci in by_pno


def test_single_class_lesson_unchanged(env2):
    w = env2
    w.teacher("王師", ["國文"])
    w.teacher("李師", ["數學"])
    w.place("王師", "國文", "701", 0)
    w.place("李師", "數學", "701", 2)
    w.publish()
    affected = w.leave("王師")
    body = _options(w, affected[0]["id"], "李師")
    assert body["affected_group"] is False
    assert all(not o["same_group"] for p in body["partners"] for o in p["options"])
    assert any(p["options"] for p in body["partners"])
