"""全域系統設定的讀寫(M4-3)。"""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.app_setting import AppSetting

# 校名。顯示於介面、匯出的課表(Excel/PDF/PNG)、代課通知信與 A4 公告單。
#
# 先前只能在安裝時以 .env 的 SCHOOL_NAME 指定,要改就得編輯檔案並重啟容器——
# 對只會用網頁的教學組長來說形同改不了。現在存在資料庫,可隨時於系統管理修改;
# 未設定時沿用 .env 的值,既有部署升級後行為不變。
SCHOOL_NAME = "school_name"

# 超鐘點上限:一位教師每週配課節數,最多可超出其「應授節數」幾節。
# 依各縣市/各校規定自訂(臺南市實務約 8 節)。0 = 不限制。
#
# 為什麼是「應授 + N」而不是固定值:應授本身就因身分而異——以臺南市為例,
# 國文科專任 16 節、兼任導師 11 節、兼任主任 6 節,固定上限對誰都不合適。
MAX_OVERTIME = "max_overtime_periods"
DEFAULT_MAX_OVERTIME = 8

# 巡堂表下方的「記錄說明」。授課情形/學生學習的代碼各校不同(有的是 1~3,有的是優良可),
# 寫死就只有一所學校能用;預設值取自使用學校的紙本,可在系統管理修改。
PATROL_LEGEND = "patrol_legend"
DEFAULT_PATROL_LEGEND = (
    "一、授課情形(填寫代碼):1. 融入媒體教學 2. 雙語教學 3. 正常教學\n"
    "二、學生學習狀況(填寫代碼):1. 態度積極 2. 秩序良好 3. 未能專心\n"
    "三、註記事項部分請記錄巡堂時臨時狀況"
)

# 手機/平板巡堂(v1.9.22)。沒開放的學校,巡堂人員與老師完全看不到這個功能。
# 選項一行一項;預設同紙本的記錄說明
PATROL_MOBILE = "patrol_mobile"
PATROL_TEACHING_OPTIONS = "patrol_teaching_options"
PATROL_LEARNING_OPTIONS = "patrol_learning_options"
DEFAULT_PATROL_TEACHING = ["融入媒體教學", "雙語教學", "正常教學"]
DEFAULT_PATROL_LEARNING = ["態度積極", "秩序良好", "未能專心"]

# SMTP 設定的 key
# 開放老師請假時填寫自己找好的代課老師(v1.9.21)。沒開放的學校老師完全看不到這個功能
LEAVE_OWN_SUBSTITUTE = "leave_own_substitute"

SMTP_HOST = "smtp_host"
SMTP_PORT = "smtp_port"
SMTP_USER = "smtp_user"
SMTP_AUTH_FIELD = "smtp_password"  # SMTP 登入密碼存放的 key(值不回傳給前端)
SMTP_FROM = "smtp_from"
SMTP_FROM_NAME = "smtp_from_name"  # 收件人看到的寄件人名稱(v1.9.19)
# v1.6.0 起一律加密寄信,不再有「是否使用 TLS」的設定;舊版存的 smtp_tls 留在資料表裡不再讀取


_SENDER_EMAIL_RE = re.compile(r"""[^@\s<>(),;:"\\]+@[^@\s<>(),;:"\\]+""")
_NAMED_SENDER_RE = re.compile(r"(?P<name>[^<>]*)<\s*(?P<email>[^<>\s]+)\s*>")


@dataclass(frozen=True, slots=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    sender: str  # 寄件人 Email
    sender_name: str = ""  # 寄件人名稱;空=只顯示 Email

    @property
    def configured(self) -> bool:
        """只要有主機與寄件人即視為已設定;帳密可空(內網轉發常見)。"""
        return bool(self.host and self.sender)


def get(db: Session, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    return row.value if row else default


def set_value(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def all_settings(db: Session) -> dict[str, str]:
    return {row.key: row.value for row in db.scalars(select(AppSetting))}


def school_name(db: Session) -> str:
    """校名。系統設定優先,未設定時沿用安裝時 .env 的 SCHOOL_NAME。"""
    from app.core.config import settings as env_settings

    return get(db, SCHOOL_NAME).strip() or env_settings.school_name


def save_school_name(db: Session, value: str) -> None:
    set_value(db, SCHOOL_NAME, value.strip())


def patrol_legend(db: Session) -> str:
    """巡堂表的記錄說明;未設定時用預設值。"""
    return get(db, PATROL_LEGEND).strip() or DEFAULT_PATROL_LEGEND


def save_patrol_legend(db: Session, value: str) -> None:
    set_value(db, PATROL_LEGEND, value.strip())


def patrol_mobile_enabled(db: Session) -> bool:
    """是否開放用手機/平板巡堂;沒設定過就是關閉。"""
    return get(db, PATROL_MOBILE) == "1"


def save_patrol_mobile(db: Session, enabled: bool) -> None:
    set_value(db, PATROL_MOBILE, "1" if enabled else "0")


def patrol_options(db: Session) -> tuple[list[str], list[str]]:
    """(授課情形, 學生學習)的選項;清空就恢復預設。"""
    return (get(db, PATROL_TEACHING_OPTIONS).splitlines() or list(DEFAULT_PATROL_TEACHING),
            get(db, PATROL_LEARNING_OPTIONS).splitlines() or list(DEFAULT_PATROL_LEARNING))


def save_patrol_options(db: Session, teaching: list[str], learning: list[str]) -> None:
    set_value(db, PATROL_TEACHING_OPTIONS, "\n".join(teaching))
    set_value(db, PATROL_LEARNING_OPTIONS, "\n".join(learning))


def max_overtime(db: Session) -> int:
    """超鐘點上限(節)。未設定或值毀損時回預設值,不讓設定問題擋住配課作業。"""
    raw = get(db, MAX_OVERTIME)
    if not raw:
        return DEFAULT_MAX_OVERTIME
    try:
        return max(int(raw), 0)
    except ValueError:
        return DEFAULT_MAX_OVERTIME


def save_max_overtime(db: Session, value: int) -> None:
    set_value(db, MAX_OVERTIME, str(max(value, 0)))


def own_substitute_enabled(db: Session) -> bool:
    """是否開放老師填寫自己找好的代課老師;沒設定過就是關閉。"""
    return get(db, LEAVE_OWN_SUBSTITUTE) == "1"


def save_own_substitute(db: Session, enabled: bool) -> None:
    set_value(db, LEAVE_OWN_SUBSTITUTE, "1" if enabled else "0")


def is_sender_email(value: str) -> bool:
    """寄件人 Email 的格式。網域不強制要有「.」(內網郵件主機可能沒有)。"""
    return value.isascii() and _SENDER_EMAIL_RE.fullmatch(value) is not None


def split_sender(value: str) -> tuple[str, str]:
    """把「教務處 <a@example.edu.tw>」拆成(名稱, Email);不是這種寫法就原樣當成 Email。

    v1.9.18 以前只有一個寄件人欄位,想顯示名稱的學校會這樣填。
    """
    value = value.strip()
    m = _NAMED_SENDER_RE.fullmatch(value)
    if m is None or not is_sender_email(m["email"]):
        return "", value
    return clean_sender_name(m["name"].strip().strip('"')), m["email"]


def clean_sender_name(value: str) -> str:
    """換行與連續空白收成一個空格(信件標頭不能有換行)。"""
    return " ".join(value.split())


def smtp_config(db: Session) -> SmtpConfig:
    values = all_settings(db)
    legacy_name, sender = split_sender(values.get(SMTP_FROM, ""))
    return SmtpConfig(
        host=values.get(SMTP_HOST, ""),
        # 未設定過時預設 587(STARTTLS);已存過的學校照原本的連接埠
        port=int(values.get(SMTP_PORT) or 587),
        user=values.get(SMTP_USER, ""),
        password=values.get(SMTP_AUTH_FIELD, ""),
        sender=sender,
        sender_name=values.get(SMTP_FROM_NAME, "") or legacy_name,
    )


def save_smtp(
    db: Session, *, host: str, port: int, user: str, password: str, sender: str,
    sender_name: str | None = None,
) -> None:
    """sender_name=None 表示不變更(升級後還開著舊畫面的人按儲存,不該把名稱清掉)。"""
    legacy_name, sender = split_sender(sender)
    if sender_name is None:
        sender_name = legacy_name or smtp_config(db).sender_name
    set_value(db, SMTP_HOST, host.strip())
    set_value(db, SMTP_PORT, str(port))
    set_value(db, SMTP_USER, user.strip())
    # 空密碼視為「不變更」,避免每次存設定都要重打密碼
    if password:
        set_value(db, SMTP_AUTH_FIELD, password)
    set_value(db, SMTP_FROM, sender)
    set_value(db, SMTP_FROM_NAME, clean_sender_name(sender_name) or legacy_name)
