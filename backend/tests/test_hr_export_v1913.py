"""v1.9.13 匯出國教署人資網配課表。

科目加「人資網對應」(類別/領域/科目/子科目,只能選國教署選單裡的字;空白就依名稱自動猜),
配課頁匯出的 Excel 欄位和國教署範例檔一樣,另附「請確認」頁。
"""
# 共用 test_mixed_track 的 fixture env2(參數名同名是刻意的)
# ruff: noqa: F811

import io

from openpyxl import load_workbook

from app.models.basedata import ClassTrack
from app.services import hr_export
from tests.test_mixed_track import env2  # noqa: F401  (fixture)

JH = ClassTrack.junior_high.value
EL = ClassTrack.elementary.value


def _class(client, sid, name, grade, track="junior_high"):
    r = client.post(f"/api/class-units?semester_id={sid}",
                    json={"grade": grade, "name": name, "track": track})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _subject(client, sid, name, **hr):
    r = client.post(f"/api/subjects?semester_id={sid}", json={"name": name, **hr})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _teacher(client, sid, name):
    r = client.post(f"/api/teachers?semester_id={sid}", json={"name": name, "base_periods": 20})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _assign(client, sid, subject_id, teachers, periods, **target):
    body = {
        "subject_id": subject_id, "periods_per_week": periods,
        "teachers": [{"teacher_id": t, "is_lead": i == 0} for i, t in enumerate(teachers)],
        **target,
    }
    r = client.post(f"/api/assignments?semester_id={sid}", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _export(client, sid):
    r = client.get(f"/api/assignments/hr-export?semester_id={sid}")
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    main = wb.worksheets[0]
    rows = [list(row) for row in main.iter_rows(min_row=2, values_only=True)]
    notes = [f"{a}|{b}" for a, b in wb["請確認"].iter_rows(min_row=2, values_only=True) if a]
    return main, rows, notes


# ── 自動對應 ──────────────────────────
def test_guess_common_names():
    g = hr_export.guess
    assert g("國文").path == "領域學習|語文領域|國語文"
    assert g("國語").path == "領域學習|語文領域|國語文"
    assert g("英語").path == "領域學習|語文領域|英語文"
    assert g("公民").path == "領域學習|社會領域|公民與社會"
    assert g("歷史").path == "領域學習|社會領域|歷史"
    assert g("自然").path == "領域學習|自然科學領域|自然科學"
    assert g("社團活動").path == "彈性學習|社團活動與技藝課程|社團活動"
    assert g("學習策略").path == "彈性學習|特殊需求領域|學習策略"
    assert g("閩南語").sub_subject == "閩南語文閩南語"
    assert g("數學 (七)").path == "領域學習|數學領域|數學"
    assert g("閱讀素養", "彈性學習").path.startswith("彈性學習|統整性主題")
    assert g("閱讀素養") is None
    assert g("跆拳道") is None


def test_resolve_per_level():
    m = hr_export.guess("健康教育")
    assert hr_export.resolve(m, JH).values == ("領域學習", "健康與體育領域", "健康教育", "")
    r = hr_export.resolve(m, EL)  # 國小沒有健康教育,改寫成健康與體育
    assert r.values[2] == "健康與體育" and not r.problem and "改寫" in r.adjusted
    r = hr_export.resolve(hr_export.guess("歷史"), EL)  # 國小社會領域只有「社會」
    assert r.values == ("領域學習", "社會領域", "社會", "") and "改寫" in r.adjusted
    # 本土語文:國中叫「本土語文/臺灣手語」,國小叫「本土語文/臺灣手語/新住民語文」
    tw = hr_export.guess("台語")
    assert hr_export.resolve(tw, JH).values[2] == "本土語文/臺灣手語"
    assert hr_export.resolve(tw, EL).values[2] == "本土語文/臺灣手語/新住民語文"
    assert hr_export.resolve(tw, EL).values[3] == "閩南語文閩南語"
    # 客語沒有子科目 → 要補
    assert "子科目" in hr_export.resolve(hr_export.guess("客語"), JH).problem
    # 國小沒有科技領域
    assert hr_export.resolve(hr_export.guess("資訊"), EL).problem
    assert "還沒設定" in hr_export.resolve(None, JH).problem


def test_class_number_and_grade():
    assert hr_export.class_number("701", 7) == 1
    assert hr_export.class_number("912", 9) == 12
    assert hr_export.class_number("101", 1) == 1
    assert hr_export.class_number("3年2班", 3) == 2
    assert hr_export.class_number("七年十一班", 7) == 11
    assert hr_export.class_number("資源班", 7) is None
    assert hr_export.grade_text(JH, 7) == "七年級"
    assert hr_export.grade_text(JH, 2) == "八年級"
    assert hr_export.grade_text(EL, 6) == "六年級"
    assert hr_export.grade_text(EL, 7) is None


# ── 科目頁 ────────────────────────────
def test_subject_hr_mapping_saved_validated_and_copied(env2):
    client, sem = env2
    sid = sem["id"]
    s = _subject(client, sid, "本土語(測試)", hr_category="領域學習", hr_domain="語文領域",
                 hr_subject="本土語文/臺灣手語", hr_sub_subject="客語文四縣腔")
    got = next(x for x in client.get(f"/api/subjects?semester_id={sid}").json() if x["id"] == s)
    assert got["hr_sub_subject"] == "客語文四縣腔"

    # 不在選單裡、本土語文沒選語言別 → 擋
    bad = {"name": "X", "hr_category": "領域學習", "hr_domain": "語文領域", "hr_subject": "國文"}
    assert client.post(f"/api/subjects?semester_id={sid}", json=bad).status_code == 400
    bad = {"name": "X", "hr_category": "領域學習", "hr_domain": "語文領域",
           "hr_subject": "本土語文/臺灣手語"}
    assert client.patch(f"/api/subjects/{s}", json=bad).status_code == 400

    # 全部空白 = 清掉(回到自動猜)
    r = client.patch(f"/api/subjects/{s}", json={"name": "本土語(測試)", "hr_category": ""})
    assert r.status_code == 200 and r.json()["hr_category"] is None

    # 選單與自動猜
    s2 = _subject(client, sid, "公民")
    body = client.get(f"/api/subjects/hr-options?semester_id={sid}").json()
    assert body["guesses"][str(s2)] == "領域學習|社會領域|公民與社會"
    cats = {o["value"]: o for o in body["options"]}
    assert set(cats) == {"領域學習", "彈性學習", "特殊類型班級課程", "實驗課程"}
    doms = {d["label"] for d in cats["領域學習"]["children"]}
    assert "生活課程(國小)" in doms and "科技領域(國中)" in doms

    # 複製學期會一起帶過去
    client.patch(f"/api/subjects/{s}", json={
        "name": "本土語(測試)", "hr_category": "領域學習", "hr_domain": "語文領域",
        "hr_subject": "本土語文/臺灣手語", "hr_sub_subject": "閩南語文閩南語"})
    new = client.post(f"/api/semesters/{sid}/copy",
                      json={"academic_year": 116, "term": 1, "grade_promotion": False})
    assert new.status_code == 201, new.text
    copied = [x for x in client.get(f"/api/subjects?semester_id={new.json()['id']}").json()
              if x["name"] == "本土語(測試)"]
    assert copied and copied[0]["hr_sub_subject"] == "閩南語文閩南語"


# ── 匯出 ──────────────────────────────
def test_export_matches_official_columns_and_rows(env2):
    client, sem = env2
    sid = sem["id"]
    c701 = _class(client, sid, "701", 7)
    c702 = _class(client, sid, "702", 7)
    c801 = _class(client, sid, "8年3班", 8)
    _class(client, sid, "高一甲", 10, track="senior_high")  # 高中不匯出
    chinese = _subject(client, sid, "國文(測)")
    reading = _subject(client, sid, "閱讀素養")  # 猜不到
    wang = _teacher(client, sid, "王小明")
    lee = _teacher(client, sid, "李小華")
    _assign(client, sid, chinese, [wang], 5, class_id=c701)
    _assign(client, sid, chinese, [wang, lee], 5, class_id=c702)  # 協同
    _assign(client, sid, reading, [lee], 1, class_id=c801)

    main, rows, notes = _export(client, sid)
    assert main.title == "配課表匯入範例檔"
    header = [c.value for c in main[1]]
    assert header == [
        "年級", "班級", "類別", "領域", "科目", "子科目\n語言別語系", "總節數", "教師姓名",
        "身分證字號/居留證號\n(若有教師同名同姓則必填身分證)",
    ]
    assert ["七年級", "第01班", "領域學習", "語文領域", "國語文", None, 5, "王小明", None] in rows
    assert ["七年級", "第02班", "領域學習", "語文領域", "國語文", None, 5, "王小明", None] in rows
    assert ["七年級", "第02班", "領域學習", "語文領域", "國語文", None, 5, "李小華", None] in rows
    assert ["八年級", "第03班", None, None, None, None, 1, "李小華", None] in rows
    assert len(rows) == 4
    # 猜不到的那列標黃色
    yellow = [r for r in main.iter_rows(min_row=2) if r[0].fill.fgColor.rgb.endswith("FFF2CC")]
    assert len(yellow) == 1 and yellow[0][1].value == "第03班"

    joined = "\n".join(notes)
    assert "國文(測) → 領域學習 ／ 語文領域 ／ 國語文" in joined
    assert "閱讀素養(國中):還沒設定人資網對應" in joined
    assert "協同教學|702 國文(測)(王小明、李小華)" in joined


def test_export_groups_parity_same_names_and_mixed_levels(env2):
    client, sem = env2
    sid = sem["id"]
    c701 = _class(client, sid, "701", 7)
    c702 = _class(client, sid, "702", 7)
    c101 = _class(client, sid, "101", 1, track="elementary")
    eng = _subject(client, sid, "英語(測)")
    health = _subject(client, sid, "健康教育")
    pe = _subject(client, sid, "體育(測)", hr_category="領域學習", hr_domain="健康與體育領域",
                  hr_subject="體育")
    a = _teacher(client, sid, "王小明")
    b = _teacher(client, sid, "王小明")  # 同名同姓
    c = _teacher(client, sid, "李小華")

    group = client.post(f"/api/scheduling-units?semester_id={sid}",
                        json={"name": "七年級英語分組", "class_ids": [c701, c702]}).json()
    _assign(client, sid, eng, [a], 3, scheduling_unit_id=group["id"])
    alt = client.post(f"/api/alternate-units?semester_id={sid}", json={"class_id": c701}).json()
    _assign(client, sid, health, [b], 1, scheduling_unit_id=alt["id"], week_parity="odd")
    # 國小:健康教育 → 健康與體育;體育也 → 健康與體育,同一位老師合成一列
    _assign(client, sid, health, [c], 1, class_id=c101)
    _assign(client, sid, pe, [c], 2, class_id=c101)

    _main, rows, notes = _export(client, sid)
    # 國小排在前面
    hp = ("領域學習", "健康與體育領域")
    assert rows[0] == ["一年級", "第01班", *hp, "健康與體育", None, 3, "李小華", None]
    assert ["七年級", "第01班", "領域學習", "語文領域", "英語文", None, 3, "王小明", None] in rows
    assert ["七年級", "第02班", "領域學習", "語文領域", "英語文", None, 3, "王小明", None] in rows
    assert ["七年級", "第01班", *hp, "健康教育", None, 0.5, "王小明", None] in rows

    joined = "\n".join(notes)
    assert notes[0].startswith("國小和國中|")
    assert "跑班群組|七年級英語分組" in joined
    assert "單雙週|" in joined and "0.5" in joined
    assert "同名同姓|王小明:有 2 位" in joined
    assert "健康教育:國小沒有「健康教育」這個科目,改寫成「健康與體育」" in joined


def test_export_without_k9_classes(env2):
    client, sem = env2
    sid = sem["id"]
    _class(client, sid, "高一甲", 10, track="senior_high")
    _main, rows, notes = _export(client, sid)
    assert rows == []
    assert any("沒有國中或國小的班級" in n for n in notes)
