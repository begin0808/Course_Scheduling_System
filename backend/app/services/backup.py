"""資料庫備份與還原(M5-2)。

以 PostgreSQL 原生工具 pg_dump / pg_restore(custom 格式,可 --clean 還原)。這些工具
只裝在 worker 映像,故實際 dump/restore 在 worker 執行;api 端負責清單、下載、上傳與派工。

- 檔名:`backup_YYYYMMDD_HHMMSS_<reason>.dump`,存放於共掛的 volume(config.backup_dir)。
- 保留 config.backup_keep 份,超出者由舊而新輪替刪除。
  「升級前自動備份」(reason=preupgrade,v1.3.0)不和每日備份一起輪替,另外只留最新
  config.backup_keep_preupgrade 份(v1.8.0,預設 3;0 = 不自動刪除)。
- 還原前先驗證檔頭(custom 格式以 `PGDMP` 開頭)與內容(pg_restore --list),非法檔案直接拒絕、
  不動資料庫(驗收②);通過後清空資料庫再還原,退回舊版時新版多出來的資料表才不會擋住(v1.8.0)。
"""

import logging
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import unquote, urlsplit

from app.core.config import settings

logger = logging.getLogger(__name__)

PRE_UPGRADE = "preupgrade"  # 升級前備份的 reason(v1.3.0)

_NAME_RE = re.compile(r"^backup_(\d{8}_\d{6})_([a-z]+)\.dump$")

# pg_restore 進較舊伺服器時,新版 pg_dump 寫入的跨版本 GUC(如 v17 的 transaction_timeout)
# 會讓該筆 SET 失敗但資料不受影響。這類「設定參數不認得」是唯一被容忍的錯誤;
# 其餘任何 `pg_restore: error` 都可能代表資料真的沒還原完整,一律視為失敗。
_IGNORABLE_RESTORE = re.compile(r"unrecognized configuration parameter", re.IGNORECASE)


class BackupError(Exception):
    """備份/還原失敗(呼叫端轉為 4xx/5xx)。"""


@dataclass(frozen=True, slots=True)
class BackupInfo:
    name: str
    size_bytes: int
    created_at: datetime
    reason: str


def _dir() -> str:
    os.makedirs(settings.backup_dir, exist_ok=True)
    return settings.backup_dir


def _db_params() -> dict[str, str]:
    u = urlsplit(settings.database_url)
    return {
        "host": u.hostname or "localhost",
        "port": str(u.port or 5432),
        "user": unquote(u.username or ""),
        "password": unquote(u.password or ""),
        "dbname": u.path.lstrip("/") or "postgres",
    }


def _env(params: dict[str, str]) -> dict[str, str]:
    e = os.environ.copy()
    e["PGPASSWORD"] = params["password"]
    return e


def _path(name: str) -> str:
    # 防止路徑穿越:只接受單純檔名
    if os.path.basename(name) != name or not name.endswith(".dump"):
        raise BackupError("非法的備份檔名")
    return os.path.join(_dir(), name)


# ── 清單 / 輪替(任何映像可用)──────────────────────────────
def _info(name: str) -> BackupInfo | None:
    m = _NAME_RE.match(name)
    if m is None:
        return None
    full = os.path.join(_dir(), name)
    try:
        st = os.stat(full)
    except OSError:
        return None
    return BackupInfo(
        name=name, size_bytes=st.st_size,
        created_at=datetime.strptime(m.group(1), "%Y%m%d_%H%M%S"),
        reason=m.group(2),
    )


def list_backups() -> list[BackupInfo]:
    """最新在前。"""
    out = [i for f in os.listdir(_dir()) if (i := _info(f)) is not None]
    return sorted(out, key=lambda i: i.name, reverse=True)


def prune(keep: int | None = None, keep_preupgrade: int | None = None) -> list[str]:
    """每日/手動備份保留最新 keep 份;升級前備份另外保留最新 keep_preupgrade 份。回傳被刪檔名。"""
    keep = settings.backup_keep if keep is None else keep
    if keep_preupgrade is None:
        keep_preupgrade = settings.backup_keep_preupgrade
    # 升級前備份是退回舊版的依據,每日備份滿 30 份也不能把它擠掉,所以兩種分開算
    everything = list_backups()
    doomed = [b for b in everything if b.reason != PRE_UPGRADE][keep:]
    if keep_preupgrade > 0:
        doomed += [b for b in everything if b.reason == PRE_UPGRADE][keep_preupgrade:]
    removed = []
    for info in doomed:
        try:
            os.remove(os.path.join(_dir(), info.name))
            removed.append(info.name)
        except OSError:
            pass
    return removed


def recent(reason: str, minutes: int) -> BackupInfo | None:
    """最近 minutes 分鐘內產生的某種備份(最新一份);沒有就回 None。

    升級程式(upgrade.ps1 / upgrade.sh,v1.8.0)升級前一定先備份;api 啟動時發現結構要升級,
    看到剛備份過就不再重複備份一次。
    """
    since = datetime.now() - timedelta(minutes=minutes)
    for info in list_backups():
        if info.reason == reason and info.created_at >= since:
            return info
    return None


def is_valid_dump(path: str) -> bool:
    """custom 格式的 pg_dump 檔以魔數 `PGDMP` 開頭。"""
    try:
        with open(path, "rb") as f:
            return f.read(5) == b"PGDMP"
    except OSError:
        return False


# ── dump / restore(需 pg_dump/pg_restore,worker 映像)──────
def create_backup(reason: str = "manual") -> BackupInfo:
    """跑 pg_dump 產生一份備份並輪替。回傳新備份資訊。"""
    reason = reason if reason.isalpha() else "manual"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"backup_{ts}_{reason}.dump"
    path = os.path.join(_dir(), name)
    p = _db_params()
    try:
        subprocess.run(
            ["pg_dump", "-Fc", "-h", p["host"], "-p", p["port"],
             "-U", p["user"], "-d", p["dbname"], "-f", path],
            check=True, env=_env(p), capture_output=True, text=True,
        )
    except FileNotFoundError as e:
        raise BackupError("找不到 pg_dump(需在 worker 映像執行)") from e
    except subprocess.CalledProcessError as e:
        raise BackupError(f"備份失敗:{e.stderr or e}") from e
    prune()
    info = _info(name)
    if info is None:
        raise BackupError("備份檔產生後無法讀取")
    return info


def _terminate_other_connections(p: dict[str, str]) -> None:
    """還原前踢掉其他連線,避免 pg_restore 的 DROP 被鎖住(盡力而為)。"""
    try:
        import psycopg
        with psycopg.connect(
            host=p["host"], port=int(p["port"]), user=p["user"],
            password=p["password"], dbname=p["dbname"], connect_timeout=5,
        ) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (p["dbname"],),
            )
            conn.commit()
    except Exception:  # noqa: BLE001 - 盡力而為,失敗不阻止還原
        pass


def _classify_restore_stderr(stderr: str) -> list[str]:
    """檢視 pg_restore 的 stderr,回傳可忽略的警告摘要。

    只有「設定參數不認得」(跨版本 GUC 噪音)被容忍;出現任何其他 `pg_restore: error`
    就擲 BackupError——只憑 returncode==1 分不出「跨版本噪音」與「某張表 COPY 失敗」,
    後者若被當成成功,會把資料缺漏報成還原成功。
    """
    warnings: list[str] = []
    for raw in stderr.splitlines():
        s = raw.strip()
        if not s:
            continue
        low = s.lower()
        if "pg_restore: error" in low or "; error while" in low:
            if _IGNORABLE_RESTORE.search(s):
                warnings.append(s)
                continue
            raise BackupError(f"還原時出現非預期錯誤:{s}")
        if "warning" in low or "errors ignored on restore" in low:
            warnings.append(s)
    return warnings


def _check_archive(path: str, p: dict[str, str]) -> None:
    """動資料庫之前,先確認備份檔整份讀得懂(pg_restore --list 讀目錄)。

    檔頭對、但內容壞掉的檔案在這裡擋下。
    """
    try:
        proc = subprocess.run(
            ["pg_restore", "--list", path],
            check=False, env=_env(p), capture_output=True, text=True,
        )
    except FileNotFoundError as e:
        raise BackupError("找不到 pg_restore(需在 worker 映像執行)") from e
    if proc.returncode != 0:
        raise BackupError("備份檔內容讀不完整(可能已損毀),已拒絕還原,資料庫沒有變動")


def _reset_schema(p: dict[str, str]) -> None:
    """清空資料庫(public schema)再還原(v1.8.0)。

    只用 pg_restore --clean 的話,只會刪掉「備份裡有的」資料表。退回舊版時,新版多出來的
    資料表(例如 v1.7.10 的上課日對調)不在升級前的備份裡,而且以外鍵參照著舊的資料表,
    舊表就刪不掉,還原會只做一半。先清空,資料庫才會和備份一模一樣。
    """
    import psycopg

    try:
        with psycopg.connect(
            host=p["host"], port=int(p["port"]), user=p["user"],
            password=p["password"], dbname=p["dbname"], connect_timeout=10, autocommit=True,
        ) as conn:
            conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
            conn.execute("CREATE SCHEMA public")
    except Exception as e:  # noqa: BLE001 - 清不掉就不要還原,回報原因
        raise BackupError(f"還原前清空資料庫失敗:{e}") from e


def restore_backup(name: str) -> list[str]:
    """從指定備份還原(先驗證檔頭與內容,清空資料庫再還原)。

    回傳可忽略的警告摘要;呼叫端負責事前備份現狀與事後強制重新登入。
    """
    path = _path(name)
    if not os.path.exists(path):
        raise BackupError("找不到備份檔")
    if not is_valid_dump(path):
        raise BackupError("這不是有效的備份檔(格式不符),已拒絕還原")
    p = _db_params()
    _check_archive(path, p)
    _terminate_other_connections(p)
    _reset_schema(p)
    try:
        proc = subprocess.run(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
             "-h", p["host"], "-p", p["port"], "-U", p["user"], "-d", p["dbname"], path],
            check=False, env=_env(p), capture_output=True, text=True,
        )
    except FileNotFoundError as e:
        raise BackupError("找不到 pg_restore(需在 worker 映像執行)") from e
    # returncode>1 直接失敗;==1 需逐行判別是「可忽略的跨版本噪音」還是真正的資料錯誤。
    if proc.returncode > 1:
        raise BackupError(f"還原失敗:{proc.stderr or proc.returncode}")
    warnings = _classify_restore_stderr(proc.stderr) if proc.returncode == 1 else []
    if warnings:
        logger.warning("pg_restore 完成但有可忽略的警告:%s", " | ".join(warnings))
    return warnings


def save_uploaded(name_hint: str, data: bytes) -> str:
    """把上傳的備份檔寫入備份目錄,先驗證格式;回傳實際檔名。非法則拒絕不落地。"""
    if data[:5] != b"PGDMP":
        raise BackupError("這不是有效的備份檔(格式不符)")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"backup_{ts}_upload.dump"
    with open(os.path.join(_dir(), name), "wb") as f:
        f.write(data)
    return name
