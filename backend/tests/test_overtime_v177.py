"""v1.7.7 超鐘點明細與畢業試算。

規則(組長回覆、使用者 2026-12-04 定案先做這一種):年級由高到低、同一班先標滿——
901 標滿 4 節還差 2 節,有 902 就標 902,沒有才標到 801。「年級高低」比的是離畢業
還有幾年,完全中學的高三與國三都最先標。畢業試算:選定年級畢業後,標在那些班的
超鐘點不再發,其餘照發。
"""

import io

from openpyxl import load_workbook

from app.models.basedata import ClassTrack
from app.services.overtime import overtime_report
from tests.fixtures import Builder
from tests.test_semesters import login

JH = ClassTrack.junior_high.value
SH = ClassTrack.senior_high.value


def _jh(db) -> Builder:
    b = Builder(db, 120, 1, "junior_high")
    for name, grade in (("701", 7), ("801", 8), ("901", 9), ("902", 9)):
        b.klass(name, grade=grade, track=JH)
    b.subject("英語")
    b.subject("數學")
    return b


def _row(report, name):
    return next(t for t in report.teachers if t.name == name)


def _marks(teacher):
    return [(i.class_label, i.subject_name, i.overtime_periods) for i in teacher.items]


def test_higher_grade_first_and_fill_one_class_before_the_next(db):
    b = _jh(db)
    b.teacher("王師", base_periods=6)
    b.assign(subject="英語", teachers=["王師"], periods=4, classes=["701", "801", "901"])
    b.teacher("李師", base_periods=6)
    b.assign(subject="英語", teachers=["李師"], periods=4, classes=["801", "901", "902"])
    sid = b.build().semester_id

    report = overtime_report(db, sid)
    wang = _row(report, "王師")
    assert wang.overtime == 6
    # 沒有 902 的課,901 標滿就往 801 標
    assert _marks(wang) == [("901", "英語", 4), ("801", "英語", 2)]
    # 有 902 就先標 902
    assert _marks(_row(report, "李師")) == [("901", "英語", 4), ("902", "英語", 2)]


def test_same_class_takes_every_subject_before_moving_on(db):
    b = _jh(db)
    b.teacher("王師", base_periods=3)
    b.assign(subject="英語", teachers=["王師"], periods=3, classes=["801", "901"])
    b.assign(subject="數學", teachers=["王師"], periods=1, classes=["901"])
    sid = b.build().semester_id

    assert _marks(_row(overtime_report(db, sid), "王師")) == [
        ("901", "數學", 1), ("901", "英語", 3),
    ]


def test_graduation_removes_only_what_was_marked_on_graduating_classes(db):
    b = _jh(db)
    b.teacher("王師", base_periods=6)
    b.assign(subject="英語", teachers=["王師"], periods=4, classes=["701", "801", "901"])
    sid = b.build().semester_id

    # 預設:每個學制最高的年級畢業
    report = overtime_report(db, sid)
    assert report.graduating == ["junior_high-9"]
    assert [(g.label, g.graduating_default) for g in report.grades] == [
        ("國中 9 年級", True), ("國中 8 年級", False), ("國中 7 年級", False),
    ]
    wang = _row(report, "王師")
    assert (wang.overtime, wang.after_graduation) == (6, 2)
    assert [i.graduating for i in wang.items] == [True, False]

    # 不選任何年級 → 畢業後不變
    assert _row(overtime_report(db, sid, []), "王師").after_graduation == 6
    # 選 8 年級:只扣標在 801 的 2 節
    assert _row(overtime_report(db, sid, ["junior_high-8"]), "王師").after_graduation == 4


def test_complete_school_ranks_by_years_to_graduation_not_grade_number(db):
    b = _jh(db)
    b.klass("101", grade=1, track=SH)
    b.klass("301", grade=3, track=SH)
    b.teacher("王師", base_periods=4)
    # 801(國二)數字比 301(高三)大,但高三先畢業
    b.assign(subject="英語", teachers=["王師"], periods=4, classes=["801", "301"])
    sid = b.build().semester_id

    report = overtime_report(db, sid)
    assert _marks(_row(report, "王師")) == [("301", "英語", 4)]
    assert set(report.graduating) == {"junior_high-9", "senior_high-3"}
    assert _row(report, "王師").after_graduation == 0


def test_group_course_graduates_only_when_every_member_graduates(db):
    b = _jh(db)
    b.group("九年級分組", ["901", "902"])
    b.group("跨年級社團", ["801", "901"])
    b.teacher("王師", base_periods=1)
    b.assign(subject="英語", teachers=["王師"], periods=2, group="九年級分組")
    b.assign(subject="數學", teachers=["王師"], periods=2, group="跨年級社團")
    sid = b.build().semester_id

    wang = _row(overtime_report(db, sid), "王師")
    assert wang.overtime == 3
    # 兩個群組都有九年級,算最先標;同順位照班名、科目排
    assert [(i.class_label, i.overtime_periods, i.graduating) for i in wang.items] == [
        ("跨年級社團(801、901)", 2, False), ("九年級分組(901、902)", 1, True),
    ]
    # 跨年級社團還有 801 要上,只扣九年級分組那 1 節
    assert wang.after_graduation == 2


def test_only_teachers_with_overtime_and_base_hours_are_listed(db):
    b = _jh(db)
    b.teacher("剛好", base_periods=4)
    b.teacher("沒填基本鐘點", base_periods=0)
    b.teacher("超時", base_periods=2)
    b.assign(subject="英語", teachers=["剛好"], periods=4, classes=["901"])
    b.assign(subject="英語", teachers=["沒填基本鐘點"], periods=4, classes=["902"])
    b.assign(subject="數學", teachers=["超時"], periods=4, classes=["801"])
    sid = b.build().semester_id

    assert [t.name for t in overtime_report(db, sid).teachers] == ["超時"]


def test_tutoring_semester_has_no_overtime(db):
    b = Builder(db, 120, 4, "junior_high")
    b.klass("901", grade=9, track=JH)
    b.subject("英語")
    b.teacher("王師", base_periods=2)
    b.assign(subject="英語", teachers=["王師"], periods=6, classes=["901"])
    sid = b.build().semester_id

    report = overtime_report(db, sid)
    assert report.tutoring and report.teachers == []


def test_api_and_excel_export(env):
    client, db = env
    login(client, db)
    b = _jh(db)
    b.teacher("王師", base_periods=6)
    b.assign(subject="英語", teachers=["王師"], periods=4, classes=["701", "801", "901"])
    sid = b.build().semester_id

    r = client.get(f"/api/assignments/overtime?semester_id={sid}")
    assert r.status_code == 200
    body = r.json()
    assert body["graduating"] == ["junior_high-9"]
    assert body["teachers"][0]["after_graduation"] == 2

    # 帶空字串 = 不選任何年級
    r = client.get(f"/api/assignments/overtime?semester_id={sid}&graduating=")
    assert r.json()["graduating"] == []
    assert r.json()["teachers"][0]["after_graduation"] == 6

    r = client.get(
        f"/api/assignments/overtime/export?semester_id={sid}&graduating=junior_high-9"
    )
    assert r.status_code == 200
    assert "filename*=UTF-8''" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["彙總", "明細"]
    summary = list(wb["彙總"].iter_rows(values_only=True))
    # 沒人在課表上標過超鐘點節次(v1.9.9):不列「課表已標」「課表標在」
    assert summary[0][-1] == "畢業後少幾節"
    assert summary[1] == ("王師", 6, 4 * 3, 6, 2, 4)
    assert any(row[0] == "畢業年級:國中 9 年級" for row in summary if row)
    detail = list(wb["明細"].iter_rows(values_only=True))
    assert detail[1:] == [
        ("王師", "901", "英語", 4, 4, "是"), ("王師", "801", "英語", 4, 2, None),
    ]

    assert client.get("/api/assignments/overtime?semester_id=9999").status_code == 404


def test_teacher_role_cannot_read(env):
    client, db = env
    from app.models.user import Role
    login(client, db, roles=(Role.teacher,), username="t")
    b = _jh(db)
    sid = b.build().semester_id
    assert client.get(f"/api/assignments/overtime?semester_id={sid}").status_code == 403
