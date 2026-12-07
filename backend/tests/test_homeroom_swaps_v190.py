"""國小導師調整課表(v1.9.0)。

網友(國小老師)問:開學前能不能讓導師在教學組排好的課表裡,自己排自己的課?
請教國小校長後,做法是「程式先預排,導師只能把自己班、自己的兩節課互換
(今天數學換明天國語)」,不能排進空堂;只開放國小導師;只改草稿,組長確認、發布。
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.models.basedata import Teacher
from app.models.homeroom_swap import HomeroomWindow
from app.models.user import Role
from tests.conftest import make_user
from tests.creds import PW
from tests.dates import SEM_END, SEM_START

TZ = ZoneInfo("Asia/Taipei")
MON, TUE = 1, 2


class _School:
    def __init__(self, client, db):
        self.client, self.db = client, db
        make_user(db, "s", PW, roles=[Role.scheduler])
        self.as_scheduler()
        self.sid = client.post("/api/semesters", json={
            "academic_year": 115, "term": 2, "template_key": "elementary",
            "start_date": SEM_START.isoformat(), "end_date": SEM_END.isoformat(),
        }).json()["id"]
        self.q = f"?semester_id={self.sid}"
        self.subjects: dict[str, int] = {}
        self.teachers: dict[str, int] = {}
        self.classes: dict[str, int] = {}
        self.tt = client.post(f"/api/timetables{self.q}", json={"name": "草稿A"}).json()["id"]
        self.cid = self.klass("101", homeroom=self.teacher("王導", account="wang"))
        self.periods = [p for p in client.get(
            f"/api/class-units/{self.cid}/period-table").json()["periods"]
            if p["weekday"] == MON and p["type"] == "regular"]

    # ── 登入 ──
    def login(self, username: str) -> None:
        r = self.client.post("/api/auth/login", json={"username": username, "password": PW})
        assert r.status_code == 200, r.json()

    def as_scheduler(self) -> None:
        self.login("s")

    # ── 基本資料 ──
    def subject(self, name: str) -> int:
        if name not in self.subjects:
            self.subjects[name] = self.client.post(
                f"/api/subjects{self.q}", json={"name": name}).json()["id"]
        return self.subjects[name]

    def teacher(self, name: str, account: str | None = None) -> int:
        tid = self.client.post(f"/api/teachers{self.q}", json={
            "name": name, "base_periods": 20}).json()["id"]
        self.teachers[name] = tid
        if account:
            user = make_user(self.db, account, PW, roles=[Role.teacher])
            self.db.get(Teacher, tid).user_id = user.id
            self.db.commit()
        return tid

    def klass(self, name: str, homeroom: int | None = None, track: str = "elementary") -> int:
        r = self.client.post(f"/api/class-units{self.q}", json={
            "grade": int(name[0]), "name": name, "track": track,
            "homeroom_teacher_id": homeroom})
        assert r.status_code == 201, r.json()
        self.classes[name] = r.json()["id"]
        return self.classes[name]

    def place(self, teacher: str | list[str], subject: str, weekday: int, idx: int, *,
              klass: str = "101", span: int = 1, room_id: int | None = None) -> int:
        """排一節(或連堂)並回傳格位 id;idx = 第幾個一般課節次(0 起算)。"""
        names = [teacher] if isinstance(teacher, str) else teacher
        a = self.client.post(f"/api/assignments{self.q}", json={
            "class_id": self.classes[klass], "subject_id": self.subject(subject),
            "periods_per_week": span,
            "teachers": [{"teacher_id": self.teachers[n], "is_lead": i == 0}
                         for i, n in enumerate(names)],
            "block_rules": [{"block_size": span, "count_per_week": 1}] if span > 1 else [],
            "room_id": room_id,
        })
        assert a.status_code == 201, a.json()
        r = self.client.post(f"/api/timetables/{self.tt}/entries", json={
            "course_assignment_id": a.json()["id"], "weekday": weekday,
            "period_no": self.periods[idx]["period_no"], "span": span})
        assert r.status_code == 201, r.json()
        return max(e["id"] for e in r.json()["entries"])

    def slot(self, entry_id: int) -> tuple[int, int]:
        e = next(e for e in self.client.get(f"/api/timetables/{self.tt}").json()["entries"]
                 if e["id"] == entry_id)
        return e["weekday"], e["period_no"]

    # ── 開放 ──
    def open(self, start: datetime | None = None, end: datetime | None = None,
             expect: int = 200) -> dict:
        now = datetime.now(TZ).replace(tzinfo=None)
        r = self.client.put(f"/api/homeroom-window{self.q}", json={
            "timetable_id": self.tt,
            "opens_at": (start or now - timedelta(hours=1)).isoformat(timespec="minutes"),
            "closes_at": (end or now + timedelta(days=3)).isoformat(timespec="minutes"),
        })
        assert r.status_code == expect, r.json()
        return r.json()

    # ── 導師 ──
    def my_class(self, expect: int = 200) -> dict:
        r = self.client.get(f"/api/my-homeroom/classes/{self.cid}{self.q}")
        assert r.status_code == expect, r.json()
        return r.json()

    def swap(self, a: int, b: int, expect: int = 200) -> dict:
        r = self.client.post(f"/api/my-homeroom/classes/{self.cid}/swap{self.q}",
                             json={"entry_a_id": a, "entry_b_id": b})
        assert r.status_code == expect, r.json()
        return r.json()

    def options(self, entry_id: int) -> dict[int, dict]:
        r = self.client.get(
            f"/api/my-homeroom/classes/{self.cid}/options{self.q}&entry_id={entry_id}")
        assert r.status_code == 200, r.json()
        return {o["entry_id"]: o for o in r.json()}


@pytest.fixture
def school(env):
    client, db = env
    return _School(client, db)


def test_homeroom_swaps_two_own_lessons_and_scheduler_sees_it(school):
    s = school
    chinese = s.place("王導", "國語", MON, 0)
    math = s.place("王導", "數學", TUE, 1)
    s.open()
    s.login("wang")
    me = s.client.get(f"/api/my-homeroom{s.q}").json()
    assert [c["name"] for c in me["classes"]] == ["101"]
    assert me["window"]["state"] == "open"
    # 不指定學期:自動找到開放的那個學期(開放的常是還沒開始的下學期)
    auto = s.client.get("/api/my-homeroom").json()
    assert (auto["semester_id"], auto["semester_name"]) == (s.sid, "115 學年度第 2 學期")

    view = s.swap(chinese, math)
    by_id = {e["id"]: e for e in view["entries"]}
    assert (by_id[chinese]["weekday"], by_id[math]["weekday"]) == (TUE, MON)
    # 節次寫畫面上的名稱(國小第一個一般課節次是「第一節」,編號卻是 2)
    first, second = s.periods[0]["name"], s.periods[1]["name"]
    assert view["swaps"][0]["text"] == f"星期一{first}國語 和 星期二{second}數學 互換"

    s.as_scheduler()
    swaps = s.client.get(f"/api/homeroom-swaps{s.q}").json()
    assert [(x["class_name"], x["teacher_name"]) for x in swaps] == [("101", "王導")]
    roster = s.client.get(f"/api/homeroom-window{s.q}").json()["roster"]
    assert roster[0]["swap_count"] == 1

    r = s.client.post(f"/api/homeroom-swaps/{swaps[0]['id']}/revert")
    assert r.status_code == 200, r.json()
    assert r.json()["reverted_by_name"]
    assert s.slot(chinese) == (MON, s.periods[0]["period_no"])
    assert s.slot(math) == (TUE, s.periods[1]["period_no"])
    assert s.client.post(f"/api/homeroom-swaps/{swaps[0]['id']}/revert").status_code == 409


def test_only_own_single_lessons_can_move(school):
    s = school
    s.teacher("李科任")
    s.teacher("陳協同")
    other = s.klass("102")
    assert other
    chinese = s.place("王導", "國語", MON, 0)
    english = s.place("李科任", "英語", MON, 1)
    co = s.place(["王導", "陳協同"], "綜合", MON, 2)
    locked = s.place("王導", "生活", MON, 3)
    s.client.post(f"/api/timetables/{s.tt}/entries/{locked}/lock")
    group = s.client.post(f"/api/scheduling-units{s.q}", json={
        "name": "一年級社團", "class_ids": [s.cid, other]}).json()["id"]
    ga = s.client.post(f"/api/assignments{s.q}", json={
        "scheduling_unit_id": group, "subject_id": s.subject("社團"), "periods_per_week": 1,
        "teachers": [{"teacher_id": s.teachers["王導"]}], "block_rules": []}).json()
    s.client.post(f"/api/timetables/{s.tt}/entries", json={
        "course_assignment_id": ga["id"], "weekday": TUE, "period_no": s.periods[0]["period_no"],
        "span": 1})
    s.open()
    s.login("wang")
    view = s.my_class()
    reasons = {e["subject"]: e["blocked_reason"] for e in view["entries"]}
    assert reasons["國語"] is None
    assert reasons["英語"] == "李科任老師的課,不能調整"
    assert "協同教學" in reasons["綜合"]
    assert reasons["生活"] == "教學組長已鎖定這節課"
    assert "分組課" in reasons["社團"]
    assert {e["subject"] for e in view["entries"] if e["movable"]} == {"國語"}

    opts = s.options(chinese)
    assert opts[english]["ok"] is False and "李科任" in opts[english]["reason"]
    assert opts[co]["ok"] is False
    err = s.swap(chinese, english, expect=409)
    assert "李科任老師的課" in err["detail"]["message"]
    s.swap(chinese, locked, expect=409)
    s.as_scheduler()
    assert s.slot(english) == (MON, s.periods[1]["period_no"])


def test_rules_checked_when_swapping(school):
    s = school
    room = s.client.post(f"/api/rooms{s.q}", json={"name": "自然教室", "room_type": "special"})
    rid = room.json()["id"]
    s.klass("102", homeroom=s.teacher("林導"))
    science = s.place("王導", "自然", MON, 0, room_id=rid)
    chinese_tue = s.place("王導", "國語", TUE, 0)
    s.place("林導", "自然", TUE, 0, klass="102", room_id=rid)     # 星期二第一節教室有人用
    math1 = s.place("王導", "數學", TUE, 1)
    s.place("王導", "數學", TUE, 2)                                # 星期二已經 2 節數學
    math_mon = s.place("王導", "數學", MON, 1)
    art_mon = s.place("王導", "美勞", MON, 2)
    block = s.place("王導", "體育", MON, 4, span=2)                # 下午第五、六節連堂
    s.open()
    s.login("wang")

    err = s.swap(science, chinese_tue, expect=409)["detail"]
    assert err["message"] == "換過去會違反排課規則"
    assert any("自然教室" in c for c in err["conflicts"])

    err = s.swap(math_mon, chinese_tue, expect=409)["detail"]
    assert any("每日上限" in c for c in err["conflicts"])

    assert s.swap(math1, math_mon, expect=409)["detail"]["message"] == "兩節都是數學,換了也一樣"
    msg = s.swap(block, art_mon, expect=409)["detail"]["message"]
    assert msg == "連堂不能和單節互換"
    s.swap(art_mon, math_mon)            # 同一天兩節互換,沒問題


def test_window_times_and_publish(school, env):
    s = school
    _, db = env
    a = s.place("王導", "國語", MON, 0)
    b = s.place("王導", "數學", MON, 1)
    now = datetime.now(TZ).replace(tzinfo=None)
    s.open(start=now + timedelta(days=1), end=now + timedelta(days=2))
    s.login("wang")
    view = s.my_class()
    assert view["window"]["state"] == "upcoming"
    assert not any(e["movable"] for e in view["entries"])
    assert "還沒開放" in s.swap(a, b, expect=409)["detail"]

    w = db.query(HomeroomWindow).one()
    w.opens_at = datetime.now(UTC) - timedelta(days=2)
    w.closes_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert s.my_class()["window"]["state"] == "closed"
    assert "截止" in s.swap(a, b, expect=409)["detail"]

    s.as_scheduler()
    s.open()
    r = s.client.post(f"/api/homeroom-window/close{s.q}")
    assert r.json()["window"]["state"] == "closed"
    s.open()
    s.client.post(f"/api/timetables/{s.tt}/publish?force=true")
    assert s.client.get(f"/api/homeroom-window{s.q}").json()["window"]["state"] == "published"
    s.login("wang")
    assert "已經發布" in s.my_class(expect=409)["detail"]


def test_window_validation(school):
    s = school
    now = datetime.now(TZ).replace(tzinfo=None)
    s.open(start=now, end=now - timedelta(hours=1), expect=400)
    s.open(start=now - timedelta(days=2), end=now - timedelta(days=1), expect=400)
    r = s.client.put(f"/api/homeroom-window{s.q}", json={
        "timetable_id": 99999, "opens_at": now.isoformat(), "closes_at": now.isoformat()})
    assert r.status_code == 400
    # 截止時間照學校時區存:「23:59」就是台灣時間 23:59
    end = (now + timedelta(days=1)).replace(hour=23, minute=59, second=0, microsecond=0)
    out = s.open(end=end)
    assert out["window"]["closes_at"].startswith(end.strftime("%Y-%m-%dT23:59"))
    assert out["window"]["closes_at"].endswith("+08:00")
    s.client.post(f"/api/timetables/{s.tt}/publish?force=true")
    s.open(expect=400)                   # 已發布的課表不能開放


def test_who_counts_as_homeroom(school, env):
    s = school
    _, db = env
    s.teacher("李科任", account="lee")
    s.teacher("張國中", account="chang")
    s.klass("701", homeroom=s.teachers["張國中"], track="junior_high")
    s.klass("103")                                      # 還沒設導師
    s.place("王導", "國語", MON, 0)
    s.open()

    roster = {r["class_name"]: r for r in
              s.client.get(f"/api/homeroom-window{s.q}").json()["roster"]}
    assert set(roster) == {"101", "103"}                # 國中班不列
    assert (roster["101"]["status"], roster["101"]["username"]) == ("ok", "wang")
    assert roster["103"]["status"] == "no_teacher"

    for user in ("lee", "chang"):                       # 科任、國中導師:沒有這個功能
        s.login(user)
        assert s.client.get(f"/api/my-homeroom{s.q}").json()["classes"] == []
        assert s.client.get("/api/my-homeroom").json()["semester_id"] is None
        assert s.my_class(expect=403)
    s.login("wang")
    assert s.client.get(f"/api/homeroom-window{s.q}").status_code == 403
    assert s.client.post(f"/api/homeroom-window/close{s.q}").status_code == 403

    # 明年不當導師:組長把導師改成別人,權限就沒了
    s.as_scheduler()
    s.client.patch(f"/api/class-units/{s.cid}", json={
        "grade": 1, "name": "101", "track": "elementary",
        "homeroom_teacher_id": s.teachers["李科任"]})
    s.login("wang")
    assert s.client.get(f"/api/my-homeroom{s.q}").json()["classes"] == []
    assert s.my_class(expect=403)
    s.login("lee")
    assert [c["name"] for c in s.client.get(f"/api/my-homeroom{s.q}").json()["classes"]] == ["101"]

    # 帳號狀態:停用、還沒改初始密碼、教師資料不在職
    s.as_scheduler()
    lee = s.teachers["李科任"]
    s.client.post(f"/api/teachers/{lee}/account/active", json={"is_active": False})
    assert s.client.get(f"/api/homeroom-window{s.q}").json()["roster"][0]["status"] == "disabled"
    s.client.post(f"/api/teachers/{lee}/account/active", json={"is_active": True})
    s.client.post(f"/api/teachers/{lee}/account/reset-password", json={"password": ""})
    assert s.client.get(f"/api/homeroom-window{s.q}").json()["roster"][0]["status"] == "must_change"
    db.get(Teacher, lee).is_active = False
    db.commit()
    assert (s.client.get(f"/api/homeroom-window{s.q}").json()["roster"][0]["status"]
            == "teacher_inactive")


def test_revert_whole_class_and_blocked_revert(school):
    s = school
    a = s.place("王導", "國語", MON, 0)
    b = s.place("王導", "數學", MON, 1)
    c = s.place("王導", "生活", MON, 2)
    s.open()
    s.login("wang")
    s.swap(a, b)
    s.swap(a, c)                          # 國語又換了一次
    s.as_scheduler()
    first, second = sorted(x["id"] for x in s.client.get(f"/api/homeroom-swaps{s.q}").json())
    r = s.client.post(f"/api/homeroom-swaps/{first}/revert")
    assert r.status_code == 409 and "後來又動過" in r.json()["detail"]["message"]

    r = s.client.post(f"/api/homeroom-swaps/revert-class{s.q}", json={"class_id": s.cid})
    assert r.json() == {"reverted": 2}
    for entry, idx in ((a, 0), (b, 1), (c, 2)):
        assert s.slot(entry) == (MON, s.periods[idx]["period_no"])

    # 導師不能退回
    s.login("wang")
    s.swap(a, b)
    s.as_scheduler()
    last = max(x["id"] for x in s.client.get(f"/api/homeroom-swaps{s.q}").json())
    s.login("wang")
    assert s.client.post(f"/api/homeroom-swaps/{last}/revert").status_code == 403
