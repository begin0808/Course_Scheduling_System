"""Excel 匯入:範本產生、逐列驗證、交易式入庫。

範本固定三列表頭:第 1 列欄名、第 2 列說明、第 3 列範例。
匯入時第 1 列一定略過;第 2、3 列只有「是說明列」或「和範本的範例完全相同」時才略過,否則當資料讀入
(v1.7.2 組長回報:把第一筆資料打在範例列上、或刪掉說明列,第一筆就默默不見了)。
驗證採「全對才寫入」:任一列有誤即回報所有錯誤,資料庫零寫入。
"""

import io
from dataclasses import dataclass, field

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, temp_password
from app.core.validators import is_valid_email
from app.models.assignment import AssignmentTeacher, BlockRule, CourseAssignment
from app.models.basedata import (
    ClassTrack,
    ClassUnit,
    RoomType,
    Subject,
    Teacher,
)
from app.models.period import PeriodTable
from app.models.user import Role, User, UserRole
from app.services.assignments import (
    DomainError,
    assert_within_overtime_limit,
    get_or_create_single_unit,
)

HEADER_ROWS = 3  # 欄名 + 說明 + 範例(第 2、3 列要和範本相同才略過,見 _data_rows)

ROOM_TYPE_BY_LABEL = {
    "普通教室": RoomType.normal,
    "專科教室": RoomType.special,
    "實習工場": RoomType.workshop,
    "戶外": RoomType.outdoor,
}
TRACK_BY_LABEL = {
    "國小": ClassTrack.elementary,
    "國中": ClassTrack.junior_high,
    "普通型高中": ClassTrack.senior_high,
    "綜合型高中": ClassTrack.comprehensive,
    "技術型高中": ClassTrack.vocational,
}

# 每個實體的範本欄位:(欄名, 說明, 範例)
TEMPLATE_DEFS: dict[str, dict] = {
    "subjects": {
        "sheet": "科目",
        "columns": [
            ("名稱", "必填", "數學"),
            ("領域/群別", "選填", "數學領域"),
            ("需要場地類型", "選填:普通教室/專科教室/實習工場/戶外", "普通教室"),
            ("預設連堂", "選填,數字 1-8,預設 1", "1"),
        ],
    },
    "teachers": {
        "sheet": "教師",
        "columns": [
            ("姓名", "必填", "王小明"),
            ("身分末四碼", "選填,4 碼,用於辨識同名教師;更新既有教師時以姓名＋末四碼比對", "1234"),
            ("任教科目", "選填,多科以、分隔;需為已建立的科目", "數學、物理"),
            ("基本鐘點", "選填,數字", "20"),
            ("行政職稱", "選填;更新時填「無」代表卸任", "教學組長"),
            ("行政減課", "選填,數字", "4"),
            ("外聘", "選填:是/否,預設否", "否"),
            ("登入帳號", "選填,勾選建立帳號時使用", "wang001"),
            ("Email", "選填,調代課通知寄送用", "wang@example.edu.tw"),
            ("手機", "選填,人工聯絡用", "0912345678"),
            ("LINE ID", "選填,人工聯絡用", "wang_line"),
        ],
    },
    "classes": {
        "sheet": "班級",
        "columns": [
            ("年級", "必填,數字 1-12", "1"),
            ("班名", "必填", "甲"),
            ("學制", "必填:國小/國中/普通型高中/綜合型高中/技術型高中", "技術型高中"),
            ("群科", "選填(技高填寫)", "機械科"),
            ("導師", "選填,需為已建立的教師姓名", "王小明"),
            ("人數", "選填,數字", "35"),
            ("節次表", "選填,需為已建立的節次表名稱;空白則用學期預設", "高中部節次表"),
        ],
    },
    "assignments": {
        "sheet": "配課",
        "columns": [
            ("班級", "必填,需為已建立的班名(單班配課;跑班群組請於畫面建立)", "甲"),
            ("科目", "必填,需為已建立的科目", "國文"),
            ("教師", "必填,多位以、分隔,第一位為主教", "王小明、李協同"),
            ("每週節數", "必填,數字", "5"),
            ("連堂長度", "選填,2-4;與連堂次數成對填寫", "2"),
            ("連堂次數", "選填,數字", "1"),
            (
                "場地類型",
                "選填:普通教室/專科教室/實習工場/戶外;在原班上課請留空,"
                "填了自動排課會挑一間該類型的場地",
                "專科教室",
            ),
        ],
    },
    # 已排好的課表(v1.9.12,學期中導入):一節課一列,匯成一份草稿,配課自動產生。
    # 細節見 services/timetable_import.py
    "timetable": {
        "sheet": "課表",
        "columns": [
            ("班級", "必填,需為已建立的班名", "甲"),
            ("星期", "必填:一～六,或數字 1～6", "一"),
            ("節次", "必填:第幾節的數字(早自習、午休不算),或節次表上的名稱如「第一節」", "1"),
            ("科目", "必填,需為已建立的科目", "國文"),
            ("教師", "必填,多位以、分隔,第一位為主教", "王小明"),
            ("場地", "選填,需為已建立的場地名稱", "自然教室"),
        ],
    },
}


@dataclass
class ImportResult:
    imported: int = 0
    updated: int = 0          # 更新既有資料的筆數(目前只有教師匯入會用到)
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # 給組長看的提示(例如略過了範例列),不算錯誤
    # 匯入教師時建立的帳號:[{name, username, password}]。密碼是系統為每位老師產生的
    # 初始密碼,只在這次回應交給組長發給老師(資料庫只存雜湊),v1.6.0
    accounts: list[dict[str, str]] = field(default_factory=list)


def build_template(entity: str) -> bytes:
    cfg = TEMPLATE_DEFS[entity]
    wb = Workbook()
    ws = wb.active
    ws.title = cfg["sheet"]
    ws.append([c[0] for c in cfg["columns"]])
    ws.append([c[1] for c in cfg["columns"]])
    ws.append([c[2] for c in cfg["columns"]])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 18
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cell(row: tuple, i: int) -> str | None:
    if i >= len(row) or row[i] is None:
        return None
    text = str(row[i]).strip()
    return text or None


# 更新模式下,這些值代表「清空這一欄」(例如卸任行政職)
_CLEAR_TOKENS = {"無", "-", "—", "none", "None"}


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value))  # 容忍 Excel 把數字讀成 20.0
    except ValueError as err:
        raise ValueError(f"「{value}」不是有效數字") from err


def _is_description(row: tuple) -> bool:
    """範本的說明列:每個範本第一欄的說明都以「必填」開頭,真的資料不會這樣開頭。

    不要求整列相同:v1.2.8 改過教師範本兩格說明,用更早的範本匯入也要能略過。
    """
    return (_cell(row, 0) or "").startswith("必填")


def _same_as_template(row: tuple, values: list[str]) -> bool:
    """這一列是否和範本的範例列一模一樣(範例從 v1.0.0 起沒改過);多出來的欄位也要是空的。"""
    width = max(len(row), len(values))
    return all(_cell(row, i) == (values[i] if i < len(values) else None) for i in range(width))


def _data_rows(file_bytes: bytes, entity: str, result: ImportResult):
    """逐列讀出資料列(列號, 內容)。

    第 1 列是欄名,一定略過。第 2、3 列只有是說明列、或和範本的範例完全相同時才略過:
    組長常把第一筆資料直接打在範例列上,或刪掉說明列讓資料往上移,這些列都要照常匯入。
    """
    examples = [c[2] for c in TEMPLATE_DEFS[entity]["columns"]]
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = wb.active
    for idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if row is None or all(c is None or str(c).strip() == "" for c in row):
            continue
        if idx <= HEADER_ROWS:
            if _is_description(row):
                continue
            if _same_as_template(row, examples):
                result.notes.append(
                    f"第 {idx} 列是範本的範例,已略過(如果這一列是要匯入的資料,請改到下一列)。")
                continue
        yield idx, row


# ── 各實體匯入 ────────────────────────
def _import_subjects(db: Session, semester_id: int, file_bytes: bytes) -> ImportResult:
    result = ImportResult()
    pending: list[Subject] = []
    for idx, row in _data_rows(file_bytes, "subjects", result):
        name = _cell(row, 0)
        if not name:
            result.errors.append(f"第 {idx} 列:名稱必填")
            continue
        room_label = _cell(row, 2)
        room_type = None
        if room_label:
            if room_label not in ROOM_TYPE_BY_LABEL:
                result.errors.append(f"第 {idx} 列:場地類型「{room_label}」無效")
                continue
            room_type = ROOM_TYPE_BY_LABEL[room_label].value
        try:
            block = _parse_int(_cell(row, 3)) or 1
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:預設連堂 {e}")
            continue
        pending.append(
            Subject(
                semester_id=semester_id, name=name, domain=_cell(row, 1),
                required_room_type=room_type, default_block_size=block,
            )
        )
    if result.errors:
        return result
    db.add_all(pending)
    db.commit()
    result.imported = len(pending)
    return result


def _import_classes(db: Session, semester_id: int, file_bytes: bytes) -> ImportResult:
    result = ImportResult()
    teachers = {
        t.name: t.id
        for t in db.scalars(select(Teacher).where(Teacher.semester_id == semester_id))
    }
    period_tables = {
        pt.name: pt.id
        for pt in db.scalars(
            select(PeriodTable).where(PeriodTable.semester_id == semester_id)
        )
    }
    # 同學期班名唯一(M6-5)。檔案內重複、或與既有班級重複,都要當場說是哪一列,
    # 不能讓它撞上 DB 約束變成一句看不懂的錯誤。
    existing_names = set(
        db.scalars(
            select(ClassUnit.name).where(ClassUnit.semester_id == semester_id)
        )
    )
    pending: list[ClassUnit] = []
    for idx, row in _data_rows(file_bytes, "classes", result):
        try:
            grade = _parse_int(_cell(row, 0))
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:年級 {e}")
            continue
        name = _cell(row, 1)
        track_label = _cell(row, 2)
        if not grade or not name or not track_label:
            result.errors.append(f"第 {idx} 列:年級、班名、學制皆必填")
            continue
        if name in existing_names:
            result.errors.append(f"第 {idx} 列:班名「{name}」在本學期重複")
            continue
        existing_names.add(name)
        if track_label not in TRACK_BY_LABEL:
            result.errors.append(f"第 {idx} 列:學制「{track_label}」無效")
            continue
        homeroom_name = _cell(row, 4)
        homeroom_id = None
        if homeroom_name:
            if homeroom_name not in teachers:
                result.errors.append(f"第 {idx} 列:導師「{homeroom_name}」不存在")
                continue
            homeroom_id = teachers[homeroom_name]
        table_name = _cell(row, 6)
        table_id = None
        if table_name:
            if table_name not in period_tables:
                result.errors.append(f"第 {idx} 列:節次表「{table_name}」不存在")
                continue
            table_id = period_tables[table_name]
        try:
            count = _parse_int(_cell(row, 5))
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:人數 {e}")
            continue
        pending.append(
            ClassUnit(
                semester_id=semester_id, grade=grade, name=name,
                track=TRACK_BY_LABEL[track_label].value, department=_cell(row, 3),
                student_count=count, homeroom_teacher_id=homeroom_id,
                period_table_id=table_id,
            )
        )
    if result.errors:
        return result
    db.add_all(pending)
    db.commit()
    result.imported = len(pending)
    return result


def _import_teachers(
    db: Session,
    semester_id: int,
    file_bytes: bytes,
    create_accounts: bool,
    update_existing: bool = False,
) -> ImportResult:
    """教師匯入。

    `update_existing` 為真時,檔案裡已存在的教師(姓名＋身分末四碼相同)改為更新而非報錯——
    每學年職務異動要改幾十位老師,逐筆手改不切實際(使用者回報 #18)。
    更新時**只覆蓋有填的欄位**,空白保留原值;要清掉行政職稱請填「無」或「-」,
    數字欄要歸零請填 0。既有教師的登入帳號一律不在這裡處理(避免誤建),
    請改用教師編輯畫面的「建立登入帳號」。
    """
    result = ImportResult()
    subjects = {
        s.name: s
        for s in db.scalars(select(Subject).where(Subject.semester_id == semester_id))
    }
    existing = {
        (t.name, t.id_last4 or ""): t
        for t in db.scalars(select(Teacher).where(Teacher.semester_id == semester_id))
    }
    existing_usernames = set(db.scalars(select(User.username)))

    seen_keys: set[tuple[str, str]] = set()
    seen_usernames: set[str] = set()
    pending: list[tuple[Teacher, str | None]] = []   # 新增:(teacher, username or None)
    updates: list[tuple[Teacher, dict, list[Subject] | None]] = []  # 更新:(教師, 欄位, 科目)

    for idx, row in _data_rows(file_bytes, "teachers", result):
        name = _cell(row, 0)
        if not name:
            result.errors.append(f"第 {idx} 列:姓名必填")
            continue
        id_last4 = _cell(row, 1)
        key = (name, id_last4 or "")
        current = existing.get(key)
        if key in seen_keys or (current is not None and not update_existing):
            result.errors.append(f"第 {idx} 列:教師「{name}」(末四碼 {id_last4 or '無'})重複")
            continue
        seen_keys.add(key)

        subject_objs: list[Subject] = []
        subj_field = _cell(row, 2)
        subj_error = False
        if subj_field:
            names = [s.strip() for s in subj_field.replace(",", "、").split("、") if s.strip()]
            for sname in names:
                if sname not in subjects:
                    result.errors.append(f"第 {idx} 列:科目「{sname}」不存在")
                    subj_error = True
                    break
                subject_objs.append(subjects[sname])
        if subj_error:
            continue
        try:
            base_periods_cell = _parse_int(_cell(row, 3))
            admin_reduction_cell = _parse_int(_cell(row, 5))
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:{e}")
            continue
        external_cell = _cell(row, 6)

        username = _cell(row, 7)
        if create_accounts and username and current is None:
            if username in existing_usernames or username in seen_usernames:
                result.errors.append(f"第 {idx} 列:登入帳號「{username}」重複")
                continue
            seen_usernames.add(username)

        email = _cell(row, 8)
        if email and not is_valid_email(email):
            result.errors.append(f"第 {idx} 列:Email「{email}」格式不正確")
            continue

        if current is not None:
            # 更新:只動有填的欄位。行政職稱填「無」/「-」視為卸任(清空)
            fields: dict = {}
            title = _cell(row, 4)
            if title is not None:
                fields["admin_title"] = "" if title in _CLEAR_TOKENS else title
            if base_periods_cell is not None:
                fields["base_periods"] = base_periods_cell
            if admin_reduction_cell is not None:
                fields["admin_reduction"] = admin_reduction_cell
            if external_cell is not None:
                fields["is_external"] = external_cell == "是"
            for attr, value in (("email", email), ("phone", _cell(row, 9)),
                                ("line_id", _cell(row, 10))):
                if value is not None:
                    fields[attr] = value
            updates.append((current, fields, subject_objs if subj_field else None))
            continue

        teacher = Teacher(
            semester_id=semester_id, name=name, id_last4=id_last4,
            base_periods=base_periods_cell or 0, admin_title=_cell(row, 4),
            admin_reduction=admin_reduction_cell or 0,
            is_external=(external_cell or "否") == "是",
            email=email, phone=_cell(row, 9), line_id=_cell(row, 10),
            subjects=subject_objs,
        )
        pending.append((teacher, username if create_accounts else None))

    if result.errors:
        return result

    for teacher, username in pending:
        db.add(teacher)
        if username:
            # 綁定新建帳號:teacher.user 賦值於 flush 時寫入 teachers.user_id
            password = temp_password()
            teacher.user = User(
                username=username,
                password_hash=hash_password(password),
                display_name=teacher.name,
                must_change_password=True,
                roles=[UserRole(role=Role.teacher.value)],
            )
            result.accounts.append(
                {"name": teacher.name, "username": username, "password": password})
    for teacher, fields, new_subjects in updates:
        for attr, value in fields.items():
            setattr(teacher, attr, value)
        if new_subjects is not None:
            teacher.subjects = new_subjects
    db.commit()
    result.imported = len(pending)
    result.updated = len(updates)
    return result


def _import_assignments(db: Session, semester_id: int, file_bytes: bytes) -> ImportResult:
    """單班配課匯入(班級×科目×教師×週節數,可含一組連堂)。跑班群組於畫面建立。"""
    result = ImportResult()
    classes = {
        c.name: c
        for c in db.scalars(select(ClassUnit).where(ClassUnit.semester_id == semester_id))
    }
    subjects = {
        s.name: s
        for s in db.scalars(select(Subject).where(Subject.semester_id == semester_id))
    }
    teachers = {
        t.name: t
        for t in db.scalars(select(Teacher).where(Teacher.semester_id == semester_id))
    }
    # (class_unit, subject, teacher_objs, periods, block, room_type)
    pending: list[tuple] = []
    for idx, row in _data_rows(file_bytes, "assignments", result):
        class_name = _cell(row, 0)
        subj_name = _cell(row, 1)
        teacher_field = _cell(row, 2)
        if not class_name or not subj_name or not teacher_field:
            result.errors.append(f"第 {idx} 列:班級、科目、教師皆必填")
            continue
        if class_name not in classes:
            result.errors.append(f"第 {idx} 列:班級「{class_name}」不存在")
            continue
        if subj_name not in subjects:
            result.errors.append(f"第 {idx} 列:科目「{subj_name}」不存在")
            continue
        names = [s.strip() for s in teacher_field.replace(",", "、").split("、") if s.strip()]
        teacher_objs = []
        t_error = False
        for tname in names:
            if tname not in teachers:
                result.errors.append(f"第 {idx} 列:教師「{tname}」不存在")
                t_error = True
                break
            teacher_objs.append(teachers[tname])
        if t_error:
            continue
        try:
            periods = _parse_int(_cell(row, 3))
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:每週節數 {e}")
            continue
        if not periods or periods < 1:
            result.errors.append(f"第 {idx} 列:每週節數必填且需大於 0")
            continue
        # 連堂(選填,長度與次數需成對)
        try:
            block_size = _parse_int(_cell(row, 4))
            block_count = _parse_int(_cell(row, 5))
        except ValueError as e:
            result.errors.append(f"第 {idx} 列:連堂 {e}")
            continue
        block: tuple[int, int] | None = None
        if block_size is not None or block_count is not None:
            if block_size is None or block_count is None:
                result.errors.append(f"第 {idx} 列:連堂長度與連堂次數需成對填寫")
                continue
            if not 2 <= block_size <= 4 or block_count < 1:
                result.errors.append(f"第 {idx} 列:連堂長度需為 2-4、次數需大於 0")
                continue
            if block_size * block_count > periods:
                result.errors.append(f"第 {idx} 列:連堂總節數超過每週節數")
                continue
            block = (block_size, block_count)
        room_label = _cell(row, 6)
        room_type = None
        if room_label:
            if room_label not in ROOM_TYPE_BY_LABEL:
                result.errors.append(f"第 {idx} 列:場地類型「{room_label}」無效")
                continue
            room_type = ROOM_TYPE_BY_LABEL[room_label].value
        pending.append((classes[class_name], subjects[subj_name], teacher_objs, periods, block,
                        room_type))

    if result.errors:
        return result

    for class_unit, subject, teacher_objs, periods, block, room_type in pending:
        unit = get_or_create_single_unit(db, class_unit)
        assignment = CourseAssignment(
            semester_id=semester_id, scheduling_unit_id=unit.id, subject_id=subject.id,
            periods_per_week=periods, required_room_type=room_type,
        )
        db.add(assignment)
        db.flush()
        for i, t in enumerate(teacher_objs):
            assignment.teachers.append(
                AssignmentTeacher(teacher_id=t.id, is_lead=(i == 0))
            )
        if block is not None:
            assignment.block_rules.append(
                BlockRule(block_size=block[0], count_per_week=block[1])
            )

    # 超鐘點上限:整批一起檢核。匯入是「一次幾百筆」的操作,
    # 逐列擋下只會讓使用者改一次匯一次;這裡一次把所有超標的人列出來。
    db.flush()
    touched = {t.id for _, _, teacher_objs, _, _, _ in pending for t in teacher_objs}
    try:
        assert_within_overtime_limit(db, semester_id, touched)
    except DomainError as exc:
        db.rollback()
        result.errors.append(exc.message)
        result.imported = 0
        return result

    db.commit()
    result.imported = len(pending)
    return result


def run_import(
    db: Session,
    entity: str,
    semester_id: int,
    file_bytes: bytes,
    create_accounts: bool = False,
    update_existing: bool = False,
) -> ImportResult:
    if entity == "subjects":
        return _import_subjects(db, semester_id, file_bytes)
    if entity == "classes":
        return _import_classes(db, semester_id, file_bytes)
    if entity == "teachers":
        return _import_teachers(db, semester_id, file_bytes, create_accounts, update_existing)
    if entity == "assignments":
        return _import_assignments(db, semester_id, file_bytes)
    if entity == "timetable":
        from app.services import timetable_import  # 避免循環匯入(它會用到本模組的讀列工具)

        return timetable_import.import_timetable(db, semester_id, file_bytes)
    raise ValueError(f"未知的匯入類型:{entity}")
