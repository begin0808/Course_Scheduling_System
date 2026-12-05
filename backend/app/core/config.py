"""應用程式設定。所有設定值由環境變數提供(見專案根目錄 .env)。"""

import logging
import secrets
from functools import lru_cache
from urllib.parse import quote

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# 已知不安全的 SECRET_KEY 值(程式碼預設 + .env.example 範例)。啟動時若仍是這些,
# 代表部署者沒設定——用隨機金鑰取代並警告,避免以公開金鑰簽署 session。
_INSECURE_SECRETS = {
    "dev-insecure-change-me",  # v1.4 以前的程式碼預設值
    "please-change-this-to-a-random-secret",  # .env.example 的範例值
    "",
}


def _is_real_domain(site_address: str) -> bool:
    """SITE_ADDRESS 是否為真實網域(而非內網 HTTP 的預設 :80/空)。"""
    s = site_address.strip()
    return bool(s) and s != ":80" and not s.startswith(":")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 基本
    app_name: str = "排課與調代課系統"
    school_name: str = "示範學校"
    debug: bool = False
    # 學校所在時區,用於「今日/本週」等領域判定(見 architecture.md D6)
    tz: str = "Asia/Taipei"
    # 排程器心跳間隔(秒);週期任務骨架用,M5-2 每日備份亦掛此排程器
    scheduler_heartbeat_seconds: int = 3600
    # 備份(M5-2):存放目錄(api 與 worker 共掛的 volume)、保留份數、每日自動備份時刻
    backup_dir: str = "/backups"
    backup_keep: int = 30
    # 升級前備份(v1.8.0):只留最新幾份,更舊的自動刪除。退回只會回到上一次升級前,
    # 多留兩份備用;設 0 = 不自動刪除(v1.7.x 以前的行為)
    backup_keep_preupgrade: int = 3
    backup_hour: int = 2  # 每日自動備份的小時(學校時區)

    # 資料庫與佇列。程式碼不內建任何密碼(v1.5.0,數發部源碼檢測):
    # 有 DATABASE_URL 就用它(v1.4 以前安裝的 .env 都有);沒有就由 POSTGRES_* 組出來,
    # 與 docker-compose 建資料庫用的是同一組設定,不會兩邊不一致。
    database_url: str = ""
    postgres_user: str = "scheduler"
    postgres_password: SecretStr | None = None
    postgres_db: str = "scheduler"
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    redis_url: str = "redis://redis:6379/0"

    # 首次啟動建立的管理員。沒設定 ADMIN_PASSWORD 時,第一次啟動自動產生臨時密碼
    # 並寫在 api 的啟動紀錄(docker compose logs api),登入後強制更改(v1.5.0)
    admin_username: str = "admin"
    admin_password: SecretStr | None = None

    # 認證與 session
    # 用於簽署 session cookie;沒設定時每次啟動自動產生隨機金鑰(見 _harden)
    secret_key: str | None = None
    session_max_age_seconds: int = 60 * 60 * 8  # 登入有效時間,預設 8 小時
    # 站台位址(與 Caddy 共用同一 .env 變數):設為網域即代表走 HTTPS
    site_address: str = ""
    # cookie Secure 旗標。預設 False(內網 HTTP);SITE_ADDRESS 為網域時自動 True(見 _harden)
    cookie_secure: bool = False
    # 登入失敗鎖定
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    # 新密碼最短長度
    min_password_length: int = 8
    # v1.6.0 起沒有「系統預設密碼」:建立或重設帳號時密碼留空,一律為每個帳號產生不同的隨機
    # 初始密碼(core.security.initial_password),先前公開的預設密碼人人都知道,等於沒有密碼。

    # CORS(開發模式前端 dev server 來源)
    cors_origins: list[str] = ["http://localhost", "http://localhost:5173"]

    # 互動式 API 文件(/api/docs 與 openapi.json)。預設關閉:端點本身都有權限守著,
    # 公開它不是漏洞,但會把整套內部 API 攤在網路上給人看——尤其 VPS + 公開網域部署。
    # 開發用 compose 會顯式打開(M6-5)。
    api_docs_enabled: bool = False

    # 系統版本:建置映像時由 CI 以 build-arg 注入(如 v1.2.3);自行從原始碼建置未帶時為 dev
    app_version: str = "dev"
    # 新版本提醒:管理員在「系統管理」看到有新版時的提示。最多一天向 GitHub 查一次公開的
    # Release 資訊,不送出任何學校資料;不想讓主機連外可設 false(v1.2.3)。
    update_check_enabled: bool = True
    update_check_url: str = (
        "https://api.github.com/repos/begin0808/Course_Scheduling_System/releases/latest"
    )

    @model_validator(mode="after")
    def _harden(self) -> "Settings":
        # A:SECRET_KEY 仍為預設/範例值 → 換隨機金鑰,避免以公開金鑰簽署 session
        if self.secret_key is None or self.secret_key in _INSECURE_SECRETS:
            self.secret_key = secrets.token_hex(32)
            logger.warning(
                "未設定 SECRET_KEY,已改用隨機金鑰(重啟會使所有登入失效);"
                "請於 .env 設定固定的 SECRET_KEY(例:openssl rand -hex 32)。"
            )
        # C:沒有 DATABASE_URL → 用 POSTGRES_* 組(密碼只來自環境變數)
        if not self.database_url:
            self.database_url = self.postgres_url()
        # B:設了網域(走 HTTPS)但未顯式指定 COOKIE_SECURE → 自動開啟 Secure 旗標
        if "cookie_secure" not in self.model_fields_set and _is_real_domain(self.site_address):
            self.cookie_secure = True
        return self

    @property
    def signing_key(self) -> str:
        """簽署 session 的金鑰;_harden 保證一定有值。"""
        if self.secret_key is None:  # pragma: no cover - _harden 已補上
            raise RuntimeError("SECRET_KEY 未初始化")
        return self.secret_key

    def postgres_url(self) -> str:
        password = self.postgres_password.get_secret_value() if self.postgres_password else None
        auth = quote(self.postgres_user, safe="")
        if password:
            auth += ":" + quote(password, safe="")
        return (
            f"postgresql+psycopg://{auth}@{self.postgres_host}:{self.postgres_port}"
            f"/{quote(self.postgres_db, safe='')}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
