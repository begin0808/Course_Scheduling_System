"""匯出國教署「國民中小學教職員人力資源網」的配課表(v1.9.13)。

人資網的配課表一列是「某班、某科、某位老師、每週幾節」,類別/領域/科目/子科目
只能填國教署選單裡的字(見 app/data/k12ea_hr_options.json,取自國中、國小範例檔 v3)。

- 科目的「人資網對應」存在 Subject.hr_* 四個欄位;沒設定的用 guess() 依科目名稱自動猜。
- 國中、國小的選單不完全一樣(例如國小沒有「歷史」、本土語文的科目名稱不同),
  匯出時依班級學制 resolve() 換成該學制的寫法,換不了的留白並寫進「請確認」頁。
- 只匯出國中、國小的班(人資網是國中小用的)。
- 跑班群組:群組裡每一班各列一次;協同教學:每位老師各列一列、節數一樣;
  單雙週的課每週算一半。這幾項人資網沒有明確規定,一律寫進「請確認」頁提醒組長。
- 不存身分證:同名同姓的老師只在「請確認」頁提醒自己補。
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assignment import AssignmentTeacher, CourseAssignment, SchedulingUnitType
from app.models.basedata import ClassTrack, ClassUnit, Subject

_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "k12ea_hr_options.json"

LEVELS = (ClassTrack.elementary.value, ClassTrack.junior_high.value)
LEVEL_LABEL = {ClassTrack.elementary.value: "國小", ClassTrack.junior_high.value: "國中"}
SEP = "|"
NATIVE = "本土語文"  # 本土語文/臺灣手語(國中)、本土語文/臺灣手語/新住民語文(國小)

Tree = dict[str, dict[str, dict[str, list[str]]]]


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    with _DATA_PATH.open(encoding="utf-8") as fh:
        data: dict[str, Any] = json.load(fh)
    return data


def level_tree(level: str) -> Tree:
    tree: Tree = _data()["levels"][level]["tree"]
    return tree


@lru_cache(maxsize=1)
def union_tree() -> Tree:
    """國中、國小選單合在一起(科目頁的下拉選單用)。"""
    out: Tree = {}
    for level in (ClassTrack.junior_high.value, ClassTrack.elementary.value):
        for cat, doms in level_tree(level).items():
            o_doms = out.setdefault(cat, {})
            for dom, subjs in doms.items():
                o_subjs = o_doms.setdefault(dom, {})
                for subj, subs in subjs.items():
                    cur = o_subjs.setdefault(subj, [])
                    cur.extend(s for s in subs if s not in cur)
    return out


@dataclass(frozen=True)
class HrMapping:
    category: str
    domain: str
    subject: str
    sub_subject: str = ""

    @property
    def path(self) -> str:
        parts = [self.category, self.domain, self.subject]
        if self.sub_subject:
            parts.append(self.sub_subject)
        return SEP.join(parts)

    @property
    def text(self) -> str:
        return " ／ ".join(self.path.split(SEP))


def stored_mapping(subject: Subject) -> HrMapping | None:
    if not (subject.hr_category and subject.hr_domain and subject.hr_subject):
        return None
    return HrMapping(
        subject.hr_category, subject.hr_domain, subject.hr_subject, subject.hr_sub_subject or ""
    )


def is_valid_path(category: str, domain: str, subject: str, sub_subject: str) -> bool:
    """科目頁存檔用:必須是國中或國小選單裡的一項;有子科目清單的科目要選到子科目。"""
    subs = union_tree().get(category, {}).get(domain, {}).get(subject)
    if subs is None:
        return False
    if subs:
        return sub_subject in subs
    return not sub_subject


# ── 自動對應 ──────────────────────────
_GEN = "領域學習"
_FLEX = "彈性學習"
_THEME = "統整性主題/專題/議題探究"
_NATIVE_JH = "本土語文/臺灣手語"


def _m(cat: str, dom: str, subj: str, sub: str = "") -> HrMapping:
    return HrMapping(cat, dom, subj, sub)


_ALIASES: dict[str, HrMapping] = {}


def _alias(names: str, mapping: HrMapping) -> None:
    for n in names.split():
        _ALIASES[n] = mapping


_alias("國文 國語 國語文", _m(_GEN, "語文領域", "國語文"))
_alias("英文 英語 英語文", _m(_GEN, "語文領域", "英語文"))
_alias("閩南語 閩南語文 台語 臺語 台灣台語 臺灣台語",
       _m(_GEN, "語文領域", _NATIVE_JH, "閩南語文閩南語"))
_alias("本土語 本土語文 鄉土語言 客語 客家語 客語文 原住民語 原住民族語 族語",
       _m(_GEN, "語文領域", _NATIVE_JH))
_alias("手語 臺灣手語 台灣手語", _m(_GEN, "語文領域", _NATIVE_JH, "臺灣手語臺灣手語"))
_alias("公民 公民與社會", _m(_GEN, "社會領域", "公民與社會"))
_alias("自然 自然科學 自然與生活科技 自然與科技", _m(_GEN, "自然科學領域", "自然科學"))
_alias("物理 化學 理化", _m(_GEN, "自然科學領域", "理化"))
_alias("地科 地球科學", _m(_GEN, "自然科學領域", "地球科學"))
_alias("美術 視藝 視覺藝術", _m(_GEN, "藝術領域", "視覺藝術"))
_alias("表藝 表演藝術", _m(_GEN, "藝術領域", "表演藝術"))
_alias("藝術 藝文 藝術與人文", _m(_GEN, "藝術領域", "藝術"))
_alias("綜合 綜合活動", _m(_GEN, "綜合活動領域", "綜合活動"))
_alias("健康 健教 健康教育", _m(_GEN, "健康與體育領域", "健康教育"))
_alias("健體 健康與體育", _m(_GEN, "健康與體育領域", "健康與體育"))
_alias("資訊 電腦 資訊科技", _m(_GEN, "科技領域", "資訊科技"))
_alias("生科 生活科技", _m(_GEN, "科技領域", "生活科技"))
_alias("生活 生活課程", _m(_GEN, "生活課程", "生活課程"))
_alias("社團 社團活動", _m(_FLEX, "社團活動與技藝課程", "社團活動"))
_alias("技藝 技藝課程", _m(_FLEX, "社團活動與技藝課程", "技藝課程"))
_alias("彈性 彈性學習 彈性課程 專題 議題探究 主題課程", _m(_FLEX, _THEME, _THEME))


@lru_cache(maxsize=1)
def _exact_names() -> dict[str, HrMapping]:
    """選單裡只出現一次的科目名稱(如「數學」「歷史」「學習策略」)直接對上。"""
    seen: dict[str, list[HrMapping]] = {}
    for cat, doms in union_tree().items():
        for dom, subjs in doms.items():
            for subj, subs in subjs.items():
                if subs:  # 本土語文要選子科目,不靠名稱猜
                    continue
                seen.setdefault(subj, []).append(HrMapping(cat, dom, subj))
    return {k: v[0] for k, v in seen.items() if len(v) == 1 and k != "其他"}


def _normalize(name: str) -> str:
    n = re.sub(r"\s", "", name)
    n = re.sub(r"[（(][^）)]*[）)]", "", n)
    return n


def guess(name: str, domain: str | None = None) -> HrMapping | None:
    """依科目名稱猜人資網的類別/領域/科目;猜不到回 None。"""
    n = _normalize(name)
    if not n:
        return None
    if n in _ALIASES:
        return _ALIASES[n]
    exact = _exact_names()
    if n in exact:
        return exact[n]
    if n.endswith("課") and n[:-1] in _ALIASES:
        return _ALIASES[n[:-1]]
    if domain and "彈性" in domain:
        return _ALIASES["彈性學習"]
    return None


def effective_mapping(subject: Subject) -> tuple[HrMapping | None, bool]:
    """(對應, 是不是自動猜的)。"""
    stored = stored_mapping(subject)
    if stored:
        return stored, False
    return guess(subject.name, subject.domain), True


# ── 依學制換成該學制的寫法 ─────────────
@dataclass
class Resolved:
    values: tuple[str, str, str, str]  # 類別、領域、科目、子科目(換不了的留白)
    problem: str = ""  # 空字串 = 沒問題
    adjusted: str = ""  # 自動改寫的說明(例如國小沒有「健康教育」改成「健康與體育」)


def resolve(mapping: HrMapping | None, level: str) -> Resolved:
    lv = LEVEL_LABEL[level]
    if mapping is None:
        return Resolved(("", "", "", ""), "還沒設定人資網對應,系統也猜不到")
    tree = level_tree(level)
    cat, dom, subj, sub = mapping.category, mapping.domain, mapping.subject, mapping.sub_subject
    subjs = tree.get(cat, {}).get(dom)
    if subjs is None:
        return Resolved(("", "", "", ""), f"{lv}的選單沒有「{cat}/{dom}」")
    adjusted = ""
    if subj.startswith(NATIVE) and subj not in subjs:
        native = [s for s in subjs if s.startswith(NATIVE)]
        if native:
            subj = native[0]
    if subj not in subjs:
        general = dom.removesuffix("領域")
        if general in subjs and not subjs[general]:
            adjusted = f"{lv}沒有「{subj}」這個科目,改寫成「{general}」"
            subj = general
        else:
            return Resolved((cat, dom, "", ""), f"{lv}的「{dom}」沒有「{subj}」這個科目")
    subs = subjs[subj]
    if subs and not sub:
        return Resolved((cat, dom, subj, ""), "本土語文要填子科目(語言別),例如「閩南語文閩南語」")
    if subs and sub not in subs:
        return Resolved((cat, dom, subj, ""), f"{lv}的「{subj}」沒有「{sub}」這個子科目")
    if not subs:
        sub = ""
    return Resolved((cat, dom, subj, sub), "", adjusted)


# ── 年級、班號 ─────────────────────────
_CN_DIGITS = "〇一二三四五六七八九"
_CN_GRADE = {i: f"{_CN_DIGITS[i]}年級" for i in range(1, 10)}


def grade_text(level: str, grade: int) -> str | None:
    if level == ClassTrack.junior_high.value:
        g = grade + 6 if 1 <= grade <= 3 else grade
        return _CN_GRADE[g] if 7 <= g <= 9 else None
    return _CN_GRADE[grade] if 1 <= grade <= 6 else None


def _cn_number(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if not s or any(ch not in _CN_DIGITS + "十" for ch in s):
        return None
    if "十" not in s:
        return int("".join(str(_CN_DIGITS.index(ch)) for ch in s))
    tens, _, ones = s.partition("十")
    t = _CN_DIGITS.index(tens) if tens else 1
    o = _CN_DIGITS.index(ones) if ones else 0
    return t * 10 + o


def class_number(name: str, grade: int) -> int | None:
    """701 → 1、1年2班 → 2、七年三班 → 3;判斷不出來回 None。"""
    n = re.sub(r"\s", "", name)
    m = re.search(r"([0-9]+|[〇一二三四五六七八九十]+)班$", n)
    if m:
        return _cn_number(m.group(1))
    if n.isdigit() and len(n) >= 3:
        g = str(grade)
        rest = n[len(g):] if n.startswith(g) else n[-2:]
        return int(rest) if rest else None
    return None


# ── 匯出 ──────────────────────────────
@dataclass
class HrRow:
    level: str
    grade: str
    class_no: int
    values: tuple[str, str, str, str]
    periods: float
    teacher: str
    needs_check: bool
    sort_key: tuple[Any, ...]


@dataclass
class HrExport:
    rows: list[HrRow] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)  # (項目, 說明)


def _num(v: float) -> float | int:
    return int(v) if float(v).is_integer() else v


def build_export(db: Session, semester_id: int) -> HrExport:
    out = HrExport()
    classes = [
        c for c in db.scalars(select(ClassUnit).where(ClassUnit.semester_id == semester_id))
        if c.track in LEVELS
    ]
    if not classes:
        out.notes.append(("沒有班級", "這學期沒有國中或國小的班級,人資網的配課表只收國中小。"))
        return out

    # 班號:先從班名判斷,判斷不出來或重複的,同年級依班名順序補號
    class_no: dict[int, int] = {}
    grade_of: dict[int, str] = {}
    by_grade: dict[tuple[str, str], list[ClassUnit]] = {}
    for c in classes:
        g = grade_text(c.track, c.grade)
        if g is None:
            g = "不分年級"
            out.notes.append((
                "年級",
                f"{c.name}:年級 {c.grade} 不是{LEVEL_LABEL[c.track]}的年級,先寫成「不分年級」。",
            ))
        grade_of[c.id] = g
        by_grade.setdefault((c.track, g), []).append(c)
    for (_lv, g), cs in by_grade.items():
        used: set[int] = set()
        pending: list[ClassUnit] = []
        for c in sorted(cs, key=lambda x: x.name):
            no = class_number(c.name, c.grade)
            if no is None or not 1 <= no <= 50 or no in used:
                pending.append(c)
            else:
                class_no[c.id] = no
                used.add(no)
        nxt = 1
        for c in pending:
            while nxt in used:
                nxt += 1
            class_no[c.id] = nxt
            used.add(nxt)
            out.notes.append(("班號", f"{c.name}:從班名看不出是第幾班,先排成{g}第{nxt:02d}班。"))
    class_ids = {c.id for c in classes}

    subject_info: dict[int, tuple[Subject, HrMapping | None, bool]] = {}
    resolved_cache: dict[tuple[int, str], Resolved] = {}

    def resolved_for(subject: Subject, level: str) -> Resolved:
        key = (subject.id, level)
        if key not in resolved_cache:
            if subject.id not in subject_info:
                mapping, auto = effective_mapping(subject)
                subject_info[subject.id] = (subject, mapping, auto)
            resolved_cache[key] = resolve(subject_info[subject.id][1], level)
        return resolved_cache[key]

    # (班, 對應或科目, 老師) → 列
    merged: dict[tuple[Any, ...], HrRow] = {}
    teacher_names: dict[str, set[int]] = {}
    group_notes: set[str] = set()
    co_notes: list[str] = []
    parity_notes: list[str] = []
    no_teacher: list[str] = []

    assignments = db.scalars(
        select(CourseAssignment).where(CourseAssignment.semester_id == semester_id)
        .order_by(CourseAssignment.id)
    ).all()
    for a in assignments:
        unit = a.scheduling_unit
        members = [m.class_unit for m in unit.members if m.class_unit_id in class_ids]
        if not members:
            continue
        periods = a.periods_per_week * (0.5 if a.week_parity else 1)
        if unit.unit_type == SchedulingUnitType.group.value and len(unit.members) > 1:
            group_notes.add(unit.name)
        teachers = sorted(a.teachers, key=lambda t: (not t.is_lead, t.teacher.name))
        label = f"{unit.name} {a.subject.name}"
        if len(teachers) > 1:
            co_notes.append(f"{label}({'、'.join(t.teacher.name for t in teachers)})")
        if a.week_parity:
            parity_notes.append(f"{label}(每週 {_num(periods)} 節)")
        if not teachers:
            no_teacher.append(label)
        for c in members:
            r = resolved_for(a.subject, c.track)
            subj_key: Any = r.values if not r.problem else ("subject", a.subject_id)
            slots: list[AssignmentTeacher | None] = list(teachers) or [None]
            for t in slots:
                name = t.teacher.name if t else ""
                if t:
                    teacher_names.setdefault(name, set()).add(t.teacher_id)
                key = (c.id, subj_key, t.teacher_id if t else None)
                row = merged.get(key)
                if row:
                    row.periods += periods
                    continue
                merged[key] = HrRow(
                    level=c.track, grade=grade_of[c.id], class_no=class_no[c.id],
                    values=r.values, periods=periods, teacher=name,
                    needs_check=bool(r.problem) or not t,
                    sort_key=(
                        LEVELS.index(c.track), c.grade, class_no[c.id],
                        a.subject.name, name,
                    ),
                )

    out.rows = sorted(merged.values(), key=lambda r: r.sort_key)

    levels_used = {r.level for r in out.rows}
    if len(levels_used) > 1:
        out.notes.insert(0, (
            "國小和國中",
            "這份同時有國小和國中的班級。國教署的範例檔國中、國小是分開的,"
            "如果人資網要分開上傳,請把國小、國中的列分成兩個檔案。",
        ))

    auto_notes: list[tuple[str, str]] = []
    for sid, (subject, _mapping, auto) in sorted(subject_info.items(), key=lambda x: x[1][0].name):
        for level in sorted(levels_used, key=LEVELS.index):
            res = resolved_cache.get((sid, level))
            if res is None:
                continue
            lv = LEVEL_LABEL[level]
            if res.problem:
                out.notes.append((
                    "科目對應",
                    f"{subject.name}({lv}):{res.problem}。表上這幾格留白、標黃色,"
                    "請到「基礎資料 → 科目」設定人資網對應後重新匯出,或直接在 Excel 補上。",
                ))
            elif res.adjusted:
                out.notes.append(("科目對應", f"{subject.name}:{res.adjusted}。"))
        if auto and subject_info[sid][1] is not None and not any(
            resolved_cache[(sid, lv)].problem for lv in levels_used if (sid, lv) in resolved_cache
        ):
            m = subject_info[sid][1]
            assert m is not None
            auto_notes.append((
                "自動對應",
                f"{subject.name} → {m.text}"
                "(系統依科目名稱自動對應,不對的話請到「基礎資料 → 科目」修改)。",
            ))

    # 順序:要自己補的放前面,只是提醒的放後面,自動對應的清單放最後
    for text in no_teacher:
        out.notes.append(("沒有教師", f"{text}:配課還沒指定教師,教師姓名留白。"))
    for name, ids in sorted(teacher_names.items()):
        if len(ids) > 1:
            out.notes.append((
                "同名同姓",
                f"{name}:有 {len(ids)} 位同名的老師,人資網規定要在最後一欄填身分證字號,"
                "系統不存身分證,請自己補上。",
            ))
    for name in sorted(group_notes):
        out.notes.append((
            "跑班群組",
            f"{name}:群組裡每一班各列一次,老師的節數會在每一班都算一次,請依人資網的規定調整。",
        ))
    for text in co_notes:
        out.notes.append(("協同教學", f"{text}:每位老師各列一列,節數一樣。"))
    for text in parity_notes:
        out.notes.append(("單雙週", f"{text}:單雙週的課每週算一半,人資網如果只收整數請自行調整。"))
    out.notes.extend(auto_notes)
    return out


def build_workbook(export: HrExport) -> bytes:
    data = _data()
    wb = Workbook()
    ws = wb.active
    ws.title = data["sheet_name"]
    ws.append(data["headers"])
    yellow = PatternFill("solid", fgColor="FFF2CC")
    for r in export.rows:
        ws.append([
            r.grade, f"第{r.class_no:02d}班", *r.values, _num(r.periods), r.teacher, "",
        ])
        if r.needs_check:
            for cell in ws[ws.max_row]:
                cell.fill = yellow
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    widths = [10, 10, 14, 26, 26, 22, 8, 12, 30]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = w

    ws2 = wb.create_sheet("請確認")
    ws2.append(["項目", "說明"])
    if export.notes:
        for item, text in export.notes:
            ws2.append([item, text])
    else:
        ws2.append(["—", "沒有需要確認的地方。"])
    ws2.append([])
    ws2.append(["說明", "第一頁的欄位和國教署「配課表匯入範例檔」一樣;標黃色的列要先補好再上傳。"])
    ws2.append(["說明", "這一頁只是提醒,上傳人資網前可以刪掉。"])
    for cell in ws2[1]:
        cell.font = Font(bold=True)
    ws2.column_dimensions["A"].width = 12
    ws2.column_dimensions["B"].width = 110

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def cascader_options() -> list[dict[str, Any]]:
    """科目頁的下拉選單(類別 → 領域 → 科目 → 子科目);只出現在一個學制的項目標註(國中)(國小)。"""
    trees = {lv: level_tree(lv) for lv in LEVELS}

    def only(*keys: str) -> str:
        has = []
        for lv in (ClassTrack.junior_high.value, ClassTrack.elementary.value):
            node: Any = trees[lv]
            ok = True
            for k in keys:
                if not isinstance(node, dict) or k not in node:
                    ok = False
                    break
                node = node[k]
            has.append(ok)
        if has == [True, False]:
            return "(國中)"
        if has == [False, True]:
            return "(國小)"
        return ""

    opts: list[dict[str, Any]] = []
    for cat, doms in union_tree().items():
        d_opts = []
        for dom, subjs in doms.items():
            s_opts = []
            for subj, subs in subjs.items():
                path = SEP.join([cat, dom, subj])
                node: dict[str, Any] = {"label": subj + only(cat, dom, subj), "value": path}
                if subs:
                    node["children"] = [{"label": s, "value": f"{path}{SEP}{s}"} for s in subs]
                s_opts.append(node)
            d_opts.append({
                "label": dom + only(cat, dom), "value": SEP.join([cat, dom]), "children": s_opts,
            })
        opts.append({"label": cat, "value": cat, "children": d_opts})
    return opts
