"""課表匯出:把已發布課表攤成格線,產生 Excel / PDF(HTML)/PNG(M5-1)。

三種對象(班級 / 教師 / 場地)共用同一個格線模型 `Grid`,再交給各格式的渲染器,
確保三種格式與畫面課表內容一致(驗收①)。資料來源一律是**已發布**課表(D4 快照)。

- Excel 由 openpyxl 產生,可在 api 同步跑(輕量)。
- PDF 需 WeasyPrint(系統依賴+中文字型只在 worker),故 PDF/PNG 走 worker 背景渲染;
  本模組只負責產出 HTML,實際 write_pdf 在 `app.workers.export_job`。
"""

import io
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.week_parity import PARITY_SHORT
from app.models.assignment import SchedulingUnitType
from app.models.basedata import ClassUnit, Room, Teacher
from app.models.period import Period, PeriodTable, PeriodType
from app.models.semester import Semester
from app.models.timetable import ScheduleEntry, Timetable, TimetableStatus
from app.services import patrol_sheets
from app.services import period_tables as pt_service
from app.services import settings as app_settings

_WEEKDAYS = ["週一", "週二", "週三", "週四", "週五", "週六", "週日"]


class ExportError(Exception):
    """匯出前置條件不成立(呼叫端轉為 4xx)。"""


OVERTIME_MARK = "（超）"  # 課表上指定的超鐘點節次(v1.9.7)


# ── 格線模型 ────────────────────────────────────────────────
@dataclass(frozen=True, slots=True)
class Cell:
    """一節一格。連堂的每一節各自一格、內容相同(v1.9.1):

    先前連堂合併成一格,Excel 的合併儲存格不會撐高列高,每張課表印出來長短不一;
    組長希望一節一節列出來。
    """
    lines: tuple[str, ...] = ()   # 科目 / 教師或班級 / 教室(逐行)


@dataclass
class Row:
    period_no: int
    label: str
    is_regular: bool
    time: str = ""                # 「08:30–09:10」;節次表沒填時間就空白(v1.9.1 印在節次下面)
    cells: list[Cell] = field(default_factory=list)  # 長度 = num_weekdays


@dataclass
class Grid:
    title: str
    num_weekdays: int
    rows: list[Row] = field(default_factory=list)

    @property
    def weekday_names(self) -> list[str]:
        return _WEEKDAYS[: self.num_weekdays]


@dataclass(frozen=True, slots=True)
class Meta:
    school_name: str
    semester_label: str
    timetable_name: str
    printed_on: date


@dataclass(frozen=True, slots=True)
class _EntryView:
    weekday: int
    period_no: int
    span: int
    subject: str
    teachers: str
    classes: str
    room: str
    teacher_ids: frozenset[int]
    class_ids: frozenset[int]
    room_id: int | None
    table_id: int | None = None   # 這一格所屬的節次表(取第一個班級的)
    week_parity: str | None = None  # 單雙週(v1.3.0):odd / even;None = 每週
    unit_id: int | None = None      # 排課單位(跑班群組的各組課共用同一個)
    unit_type: str = ""
    unit_name: str = ""
    assignment_id: int = 0          # 配課 id:跑班各組照配課頁的順序(建立的先後)排列(v1.7.2)


class _Published:
    """一份已發布課表的匯出來源:格位、節次表、對象清單一次撈齊。"""

    def __init__(self, db: Session, semester_id: int) -> None:
        self.db = db
        semester = db.get(Semester, semester_id)
        if semester is None:
            raise ExportError("找不到學期")
        timetable = db.scalar(
            select(Timetable).where(
                Timetable.semester_id == semester_id,
                Timetable.status == TimetableStatus.published.value,
            )
        )
        if timetable is None:
            raise ExportError("此學期尚無已發布的課表")
        self.semester: Semester = semester
        self.timetable: Timetable = timetable
        self.entries = [
            _view(e)
            for e in db.scalars(
                select(ScheduleEntry).where(ScheduleEntry.timetable_id == self.timetable.id)
            )
        ]
        self.tables = {
            t.id: t for t in db.scalars(
                select(PeriodTable).where(PeriodTable.semester_id == semester_id)
            )
        }
        # 課表上指定的超鐘點節次(v1.9.7):教師課表那幾格加註「(超)」
        from app.services.overtime_slots import valid_slots
        self.overtime = valid_slots(db, semester_id)

    def meta(self) -> Meta:
        from app.core import clock
        return Meta(
            school_name=app_settings.school_name(self.db),
            semester_label=self.semester.label,
            timetable_name=self.timetable.name,
            printed_on=clock.school_today(),
        )

    def default_table(self) -> PeriodTable | None:
        tables = list(self.tables.values())
        return next((t for t in tables if t.is_default), tables[0] if tables else None)

    def class_table(self, cls: ClassUnit) -> PeriodTable | None:
        t = pt_service.resolve_period_table(self.db, cls)
        return t or self.default_table()


def _view(e: ScheduleEntry) -> _EntryView:
    a = e.assignment
    su = a.scheduling_unit
    room = e.room if e.room is not None else a.room
    return _EntryView(
        weekday=e.weekday, period_no=e.period_no, span=e.span,
        subject=a.subject.name,
        teachers="、".join(at.teacher.name for at in a.teachers),
        classes="、".join(m.class_unit.name for m in su.members),
        room=room.name if room else "",
        teacher_ids=frozenset(at.teacher_id for at in a.teachers),
        class_ids=frozenset(m.class_unit_id for m in su.members),
        room_id=e.effective_room_id,
        # 沒指定節次表的班級是 None(=學期預設表,也就是教師課表格線用的那套)
        table_id=su.members[0].class_unit.period_table_id if su.members else None,
        week_parity=a.week_parity,
        unit_id=su.id, unit_type=su.unit_type, unit_name=su.name,
        assignment_id=a.id,
    )


def _merge_groups(entries: list[_EntryView]) -> list[_EntryView]:
    """跑班群組同一節的各組課併成一格(v1.4.13,組長回報:班級課表只看得到一位老師)。

    群組裡每位老師各是一筆格位,班級課表的一格原本只取其中一筆。
    寫法同巡堂表與即時概況:組數少時科目、老師以「／」並列;
    社團這類 `GRID_GROUP_LIST_MIN` 組以上的大型跑班一格塞不下,只寫群組名稱與組數。
    v1.7.2 各組照配課頁的順序(配課 id)排列,同巡堂表;先前依科目、老師姓名的字碼排序,
    和組長在配課頁排好的順序對不上。
    """
    out: list[_EntryView] = []
    groups: dict[tuple[int | None, int, int], list[_EntryView]] = {}
    for e in entries:
        if e.unit_type == SchedulingUnitType.group.value:
            groups.setdefault((e.unit_id, e.weekday, e.period_no), []).append(e)
        else:
            out.append(e)
    for members in groups.values():
        members.sort(key=lambda m: m.assignment_id)
        first = members[0]
        if len(members) == 1:
            out.append(first)
            continue
        span = max(m.span for m in members)
        if len(members) >= patrol_sheets.GRID_GROUP_LIST_MIN:
            out.append(replace(first, subject=first.unit_name, teachers=f"共 {len(members)} 組",
                               room="", span=span))
            continue
        out.append(replace(
            first, span=span,
            subject=patrol_sheets.join([m.subject for m in members]),
            teachers=patrol_sheets.join([m.teachers for m in members]),
            room=patrol_sheets.join([m.room for m in members]),
        ))
    return out


def _hhmm(p: Period) -> str:
    return f"{p.start_time:%H:%M}–{p.end_time:%H:%M}" if p.start_time and p.end_time else ""


def _time_note(e: _EntryView, shown: PeriodTable, tables: dict[int, PeriodTable]) -> str:
    """這一格的實際上課時間——只有它屬於另一套節次表、且時間與所在列不同時才回傳。

    教師/場地課表只能照一套節次表畫格線。國中小、完全中學的跨部教師,
    另一部的課排在「同節次號」那一列,但實際時間不一樣(國小 40 分、國中 45 分);
    不標出來的話,課表上的時間就是錯的。
    """
    own = tables.get(e.table_id) if e.table_id is not None else None
    if own is None or own.id == shown.id:
        return ""

    def at(t: PeriodTable) -> Period | None:
        return next(
            (p for p in t.periods if p.weekday == e.weekday and p.period_no == e.period_no), None)
    mine, row = at(own), at(shown)
    if mine is None or not _hhmm(mine):
        return ""
    if row is not None and (row.start_time, row.end_time) == (mine.start_time, mine.end_time):
        return ""
    return _hhmm(mine)


def _grid_from(
    table: PeriodTable | None,
    title: str,
    entries: list[_EntryView],
    lines_of,
    tables: dict[int, PeriodTable] | None = None,
    overtime: set[tuple[int, int]] | None = None,
) -> Grid:
    """把某對象的格位排進節次表格線。`lines_of(entry)` 決定每格顯示哪幾行。

    給了 `tables`(教師/場地課表)就會在跨節次表的格子多一行實際時間。
    `overtime`(教師課表)是標成超鐘點的 (星期, 節次),那一格的科目後面加「(超)」
    (v1.9.7),不多佔一行,每張課表一樣長。
    """
    if table is None:
        return Grid(title=title, num_weekdays=5, rows=[])
    num_weekdays = table.num_weekdays
    periods = sorted(table.periods, key=lambda p: (p.period_no, p.weekday))
    # 每個 period_no 取一個代表(名稱/類型),weekday 小者優先
    by_no: dict[int, Period] = {}
    for p in periods:
        by_no.setdefault(p.period_no, p)
    # 另一套節次表才有的節次(國中七節、高中八節的完全中學,跨部老師的第八節):
    # 這套格線沒有那一列,不補的話那堂課會整個從課表上消失。只補用得到的列。
    for e in entries:
        own = (tables or {}).get(e.table_id) if e.table_id is not None else None
        for k in range(e.span):
            pno = e.period_no + k
            if pno in by_no or own is None:
                continue
            extra = next((p for p in sorted(own.periods, key=lambda p: p.weekday)
                          if p.period_no == pno), None)
            if extra is not None:
                by_no[pno] = extra
    order = sorted(by_no)
    # 不排課的格子自己的名稱(v1.9.11):沒有課的話印在格子裡,如週三下午「教學研究」
    labels = {(p.weekday, p.period_no): p.label for p in periods
              if p.label and p.type != PeriodType.regular.value}

    # (weekday, period_no) → 這一格的課。單雙週的格子有單週、雙週兩堂(v1.3.0)。
    # 連堂拆成每一節各一筆(v1.9.1),後面的實際上課時間也就照各自那一節算。
    placed: dict[tuple[int, int], list[_EntryView]] = {}
    for e in entries:
        for k in range(e.span):
            placed.setdefault((e.weekday, e.period_no + k), []).append(
                replace(e, period_no=e.period_no + k, span=1))

    grid = Grid(title=title, num_weekdays=num_weekdays)
    for pno in order:
        rep = by_no[pno]
        is_regular = rep.type == PeriodType.regular.value
        row = Row(period_no=pno, label=rep.name, is_regular=is_regular, time=_hhmm(rep))
        for wd in range(1, num_weekdays + 1):
            if (wd, pno) in placed:
                here = placed[(wd, pno)]
                alternating = sorted(
                    (x for x in here if x.week_parity), key=lambda x: x.week_parity != "odd")
                if alternating:
                    # 「單 生科 甲師」「雙 資科 乙師」:一行一週,一眼看出隔週輪流
                    e = alternating[0]
                    lines = [
                        f"{PARITY_SHORT[x.week_parity or '']} " + " ".join(lines_of(x))
                        + (OVERTIME_MARK if overtime and (wd, pno) in overtime else "")
                        for x in alternating
                    ]
                else:
                    e = here[-1]
                    lines = list(lines_of(e))
                    if overtime and (wd, pno) in overtime and lines:
                        lines[0] += OVERTIME_MARK
                note = _time_note(e, table, tables) if tables else ""
                if note:
                    lines.append(note)
                row.cells.append(Cell(lines=tuple(lines)))
            elif (wd, pno) in labels:
                row.cells.append(Cell(lines=(labels[(wd, pno)],)))
            else:
                row.cells.append(Cell())
        grid.rows.append(row)
    return grid


# ── 三種對象 → Grid ─────────────────────────────────────────
def _class_lines(e: _EntryView) -> list[str]:
    return [x for x in (e.subject, e.teachers, e.room) if x]


def _teacher_lines(e: _EntryView) -> list[str]:
    return [x for x in (e.subject, e.classes, e.room) if x]


def _room_lines(e: _EntryView) -> list[str]:
    return [x for x in (e.subject, e.classes, e.teachers) if x]


def class_grid(pub: _Published, cls: ClassUnit) -> Grid:
    entries = _merge_groups([e for e in pub.entries if cls.id in e.class_ids])
    return _grid_from(pub.class_table(cls), f"{cls.grade}年{cls.name} 課表", entries, _class_lines)


def teacher_grid(pub: _Published, teacher: Teacher) -> Grid:
    entries = [e for e in pub.entries if teacher.id in e.teacher_ids]
    return _grid_from(
        pub.default_table(), f"{teacher.name} 課表", entries, _teacher_lines, pub.tables,
        pub.overtime.get(teacher.id))


def room_grid(pub: _Published, room: Room) -> Grid:
    entries = _merge_groups([e for e in pub.entries if e.room_id == room.id])
    return _grid_from(pub.default_table(), f"{room.name} 課表", entries, _room_lines, pub.tables)


def build_grid(db: Session, semester_id: int, view: str, target_id: int) -> tuple[Grid, Meta]:
    pub = _Published(db, semester_id)
    if view == "class":
        obj = db.get(ClassUnit, target_id)
        if obj is None or obj.semester_id != semester_id:
            raise ExportError("找不到班級")
        return class_grid(pub, obj), pub.meta()
    if view == "teacher":
        obj_t = db.get(Teacher, target_id)
        if obj_t is None or obj_t.semester_id != semester_id:
            raise ExportError("找不到教師")
        return teacher_grid(pub, obj_t), pub.meta()
    if view == "room":
        obj_r = db.get(Room, target_id)
        if obj_r is None or obj_r.semester_id != semester_id:
            raise ExportError("找不到場地")
        return room_grid(pub, obj_r), pub.meta()
    raise ExportError(f"未知的檢視類型:{view}")


def _classes(db: Session, semester_id: int) -> list[ClassUnit]:
    return list(db.scalars(
        select(ClassUnit).where(ClassUnit.semester_id == semester_id)
        .order_by(ClassUnit.grade, ClassUnit.sort_order, ClassUnit.name)
    ))


def _teachers(db: Session, semester_id: int) -> list[Teacher]:
    """在職教師,依姓名排序。

    沒有排到課的也列入(會是一張空白課表)——全校發放時寧可多一張,也不要漏人
    (使用者回報 #22);離職教師則不列入,與代課推薦的口徑一致。
    """
    return list(db.scalars(
        select(Teacher).where(
            Teacher.semester_id == semester_id, Teacher.is_active.is_(True)
        ).order_by(Teacher.sort_order, Teacher.name)
    ))


def school_grids(
    db: Session, semester_id: int, view: str = "class",
) -> tuple[list[tuple[str, Grid]], Meta]:
    """全校每個班級(或每位在職教師)的課表,連同批次檔的檔名(不含副檔名),依序排好。

    總表 Excel、總表 PDF、批次 zip(Excel/PDF)共用這份清單,順序與檔名一致。
    同名的老師,第二位起檔名加「(2)」,免得 zip 裡互相蓋掉。
    """
    pub = _Published(db, semester_id)
    if view == "teacher":
        raw = [(t.name, teacher_grid(pub, t)) for t in _teachers(db, semester_id)]
    else:
        raw = [(f"{c.grade}年{c.name}", class_grid(pub, c)) for c in _classes(db, semester_id)]
    seen: dict[str, int] = {}
    items = []
    for name, grid in raw:
        clean = name.replace("/", "_").replace("\\", "_")
        seen[clean] = seen.get(clean, 0) + 1
        items.append((clean if seen[clean] == 1 else f"{clean}({seen[clean]})", grid))
    return items, pub.meta()


def school_workbook(db: Session, semester_id: int, view: str = "class") -> bytes:
    """全校總表:一個 Excel 檔,每個班級(或每位教師)一個分頁。"""
    items, meta = school_grids(db, semester_id, view)
    return grids_to_xlsx([g for _, g in items], meta)


def zip_files(files: list[tuple[str, bytes]]) -> bytes:
    """把 (檔名, 內容) 打包成 zip。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


def batch_zip(db: Session, semester_id: int, view: str = "class") -> bytes:
    """批次匯出:每個班級(或每位教師)各一個 Excel 檔,打包成 zip。

    PDF 版要派到 worker 渲染,由 api 層組合(`school_grids` + `grid_to_html` + `zip_files`)。
    """
    items, meta = school_grids(db, semester_id, view)
    return zip_files([(f"{name}.xlsx", grids_to_xlsx([g], meta)) for name, g in items])


def class_batch_zip(db: Session, semester_id: int) -> bytes:
    """批次匯出全部班級(保留舊名稱,供既有呼叫端使用)。"""
    return batch_zip(db, semester_id, "class")


# ── Excel 渲染 ──────────────────────────────────────────────
def _safe_sheet_title(title: str, used: set[str]) -> str:
    # Excel 分頁名 ≤31 字、不可含 : \ / ? * [ ]
    clean = title
    for ch in ':\\/?*[]':
        clean = clean.replace(ch, " ")
    clean = clean[:28].strip() or "課表"
    name, i = clean, 1
    while name in used:
        name = f"{clean[:26]}~{i}"
        i += 1
    used.add(name)
    return name


def _label(row: Row, sep: str) -> str:
    """節次欄:「第一節」下一行寫時間(v1.9.1;組長:印出來看不到時間)。"""
    return f"{row.label}{sep}{row.time}" if row.time else row.label


# 列高(點):上課節次照最多幾行算、整本活頁簿一致,每張印出來一樣長(v1.9.1)
_LINE_PT = 15
_REST_PT = 32


def grids_to_xlsx(grids: list[Grid], meta: Meta) -> bytes:
    """每張 Grid 一個分頁。

    連堂一節一格、不合併;上課節次的列高固定(格子最多幾行就留幾行,至少三行:
    科目、老師、教室),A4 直式縮成一頁,每張印出來一樣長(v1.9.1)。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    head_fill = PatternFill("solid", fgColor="E8E8E8")
    shade = PatternFill("solid", fgColor="F5F5F5")
    used: set[str] = set()
    most = max([3, *(len(c.lines) for g in grids for r in g.rows if r.is_regular for c in r.cells)])
    regular_pt = most * _LINE_PT + 6

    for grid in grids:
        ws = wb.create_sheet(_safe_sheet_title(grid.title, used))
        ws.append([grid.title])
        ws.append([f"{meta.school_name}　{meta.semester_label}　列印日:{meta.printed_on}"])
        ws["A1"].font = Font(bold=True, size=14)
        header = ["節次", *grid.weekday_names]
        ws.append(header)
        head_row = ws.max_row
        for c in ws[head_row]:
            c.font = Font(bold=True)
            c.fill = head_fill
            c.alignment = center
            c.border = border

        for row in grid.rows:
            values = [_label(row, "\n")]
            for cell in row.cells:
                values.append("\n".join(cell.lines) if cell.lines else "")
            ws.append(values)
            r = ws.max_row
            ws.row_dimensions[r].height = regular_pt if row.is_regular else _REST_PT
            for ci, c in enumerate(ws[r]):
                c.alignment = center
                c.border = border
                if ci == 0 or not row.is_regular:
                    c.fill = shade

        ws.column_dimensions["A"].width = 12
        for col in range(2, 2 + grid.num_weekdays):
            ws.column_dimensions[ws.cell(row=head_row, column=col).column_letter].width = 16
        ws.freeze_panes = ws.cell(row=head_row + 1, column=2)
        # A4 直式、縮成一頁:每張印出來一樣大
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.orientation = "portrait"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 1
        ws.print_options.horizontalCentered = True

    if not wb.sheetnames:  # 全空:給一張空白頁避免壞檔
        wb.create_sheet("課表")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── HTML 渲染(供 worker 轉 PDF/PNG)─────────────────────────
def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def grid_to_html(grid: Grid, meta: Meta) -> str:
    """單一對象的 A4 直式課表 HTML。中文由 worker 映像內嵌的 Noto CJK 呈現。"""
    head_cells = "".join(f"<th>{_esc(w)}</th>" for w in grid.weekday_names)
    subtitle = (f"{_esc(meta.school_name)}　{_esc(meta.semester_label)}　"
                f"{_esc(meta.timetable_name)}　列印日:{meta.printed_on}")
    body_rows = []
    for row in grid.rows:
        time = f'<div class="time">{_esc(row.time)}</div>' if row.time else ""
        tds = [f'<th class="pno">{_esc(row.label)}{time}</th>']
        for cell in row.cells:
            cls = "cell" if row.is_regular else "cell rest"
            inner = "<br>".join(_esc(x) for x in cell.lines)
            tds.append(f'<td class="{cls}">{inner}</td>')
        body_rows.append(f"<tr>{''.join(tds)}</tr>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size: A4 portrait; margin: 14mm; }}
* {{ font-family: "Noto Sans CJK TC", "Noto Sans TC", sans-serif; }}
h1 {{ font-size: 18px; text-align: center; margin: 0 0 4px; }}
.meta {{ text-align: center; font-size: 12px; color: #444; margin-bottom: 10px; }}
table {{ border-collapse: collapse; width: 100%; table-layout: fixed; }}
th, td {{ border: 1px solid #333; padding: 4px; text-align: center; font-size: 12px;
  vertical-align: middle; word-break: break-all; }}
thead th {{ background: #e8e8e8; }}
.pno {{ background: #f2f2f2; width: 72px; font-size: 11px; }}
.pno .time {{ font-weight: normal; font-size: 10px; color: #555; }}
td.cell {{ height: 54px; }}
td.rest {{ height: 30px; background: #f7f7f7; color: #888; }}
</style></head><body>
<h1>{_esc(grid.title)}</h1>
<div class="meta">{subtitle}</div>
<table><thead><tr><th class="pno">節次</th>{head_cells}</tr></thead>
<tbody>{''.join(body_rows)}</tbody></table>
</body></html>"""
