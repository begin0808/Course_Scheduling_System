# 貢獻指南

歡迎回報問題與貢獻程式。本專案為 AGPL-3.0 授權、單校自架的排課與調代課系統,面向台灣中小學教學組長。

## 回報問題

到 GitHub 開 Issue,請盡量附上:

- 復現步驟、預期行為與實際行為。
- 環境:部署方式(拉映像 / 原始碼)、`IMAGE_TAG` 或 commit、作業系統。
- 相關 log:`docker compose logs --tail=100 api`(或 worker/web)。**請先移除機密**(密碼、`SECRET_KEY`)。

## 開發環境

### 熱重載全棧

```bash
cp .env.example .env
docker compose -f docker-compose.dev.yml up
```

- 前端(熱重載):<http://localhost:5173>
- API 互動文件:<http://localhost:8000/api/docs>

前後端原始碼掛載進容器,存檔即時生效。

寄信一律加密(STARTTLS 或 465 埠 SMTPS)並驗證伺服器憑證(v1.6.0),不支援加密的假 SMTP(例如 MailHog)接不上;
要測 Email 請用真正的郵件帳號(例如學校信箱或 Gmail 應用程式密碼),在「系統管理」按「寄測試信」。

### 各自本機測試

```bash
# 後端
cd backend && pip install -e ".[dev]" && pytest
# 前端
cd frontend && npm install && npm run test
```

## 程式風格與品質門檻

送 PR 前請確保各項通過(CI 也會擋):

| 範圍 | 指令 | 要求 |
|---|---|---|
| 後端 lint/格式 | `ruff check .` | 零錯誤 |
| 後端型別 | `mypy app` | 零錯誤 |
| 後端測試 | `pytest` | 全綠,且不使既有測試退步 |
| 前端 lint | `npm run lint` | 零錯誤 |
| 前端建置+型別 | `npm run build`(含 vue-tsc) | 通過 |
| 前端單元測試 | `npm run test` | 全綠 |

其他約定:

- **UI 文案一律繁體中文、台灣教務用語**(節次、科任、配課、鐘點、跑班)。衝突/提示訊息用節次表中儲存的名稱(早自修/午休/第一節),不用內部 `period_no`。
- **資料庫 schema 變更必附 Alembic 遷移**,且能從前一版順向升級。
- solver 模組(`app/solver/`)不得 import `app.api` / `app.models`(以測試保證純度)。
- **背景任務分兩條佇列**:`default` 只跑自動排課(可佔住 worker 數分鐘),`ops` 跑匯出/備份/還原/寄信與定時任務。新增背景任務時先問「這會不會跑很久」——會的話走 `default`,否則一律 `ops`,別讓秒級任務排在排課後面。正式環境由 `worker` 與 `worker-ops` 兩個容器分別守著(同一映像,見 `app/workers/worker.py`);開發用 compose 是單一行程同時守兩條(dev 不在乎排課堵住匯出)。
- **新增後端相依請一併給主版號上限**(`fastapi>=0.115,<1` 這種寫法)。踩過:`redis` 只寫下限,某次重建映像裝到 redis-py 8,阻塞式取結果的行為變了,匯出與備份在新環境全數逾時失敗——而本機因為 pip 快取還是舊版,測不出來。映像每次發行都重新建置,不釘上限等於把使用者的部署交給上游的發版節奏。
- 架構規格以 [docs/architecture.md](docs/architecture.md) 為準;與任務卡衝突時以架構文件為準並回報矛盾。

### E2E(Playwright)

對「執行中的 Docker 全棧」驅動真實瀏覽器。需先 `docker compose up -d`,再建立測試帳號(`e2e_scheduler` / `e2e_teacher` / `e2e_admin` / `e2e_newuser`,並將設定精靈標記完成):

```bash
# seed 程式放在 backend/tests/(v1.7.0 起不進正式映像),由主機送進 api 容器執行
docker compose exec -T api python - < backend/tests/seed_e2e.py

cd frontend
npx playwright install chromium   # 首次
npm run e2e            # 迴歸套件(無頭;CI 跑的就是這個)
npm run e2e:headed     # 有頭 + 放慢,可在螢幕上觀看
npm run e2e:perf       # 60 班壓測(執行久,非迴歸,CI 不跑)
npm run e2e:manual     # 操作手冊截圖產生器(需一套空資料庫的站台,CI 不跑)
```

`seed_e2e` 是冪等的,**唯一例外是 `e2e_newuser`**:它每次都被重設回「首次登入待改密」狀態,因為 `change-password.spec.ts` 必然會把這個狀態用掉(那支測試就是去改密碼的)。本機連續重跑 e2e 前記得重新 seed。

CI 的 `e2e` job 會在 runner 上建置三個映像、起全棧、seed 帳號後跑迴歸套件;E2E 未過不會發布映像。

**新增頁面時請一併加 e2e。** 這條不是形式要求:v1.0.0 曾有一整頁(系統管理)因為 setup 擲錯而完全渲染不出來,備份/還原/SMTP 全都點不進去,卻因為沒有任何測試覆蓋而溜過兩個版本。目前 20 個路由全數有 e2e 造訪,請維持這個狀態。

### 操作手冊截圖

`npm run e2e:manual` 會產生 `docs/manual-img/` 的 23 張截圖。它**自備示範資料**(115 學年度、8 位教師、3 班、24 筆配課),所以只要給它一套空的站台即可:

```bash
# 另起一套獨立的棧(空資料庫):在 repo 以外的資料夾放一份 docker-compose.yml 與 .env
# (.env 設 ADMIN_PASSWORD=DemoSetup2026!、HTTP_PORT=8081,其他埠號也要避開正在跑的站台)
cd <另一個資料夾> && docker compose -p manual up -d
E2E_BASE_URL=http://localhost:8081 npm run e2e:manual
```

一定要在 repo 以外的資料夾啟動:`docker-compose.yml` 的 `env_file: .env` 會讀**目前資料夾**的 `.env`,在 repo 裡起的話,api 會拿到開發站的資料庫密碼而連不上。

介面改版(尤其是主題色、版面)後請重跑,別讓手冊停留在舊畫面。

## 提交與 PR

- 從 `main` 開分支開發;PR 對回 `main`。
- Commit 訊息用祈使句、精簡描述「做了什麼、為什麼」。
- PR 描述請逐條對照相關任務卡的驗收標準,說明驗證方式與結果。
- 不 force-push 共用分支;不繞過 hook 或簽章(除非明確需要)。

## 開發流程(任務卡制)

本專案以 [docs/tasks.md](docs/tasks.md) 的 Milestone 任務卡推進:一次一張卡,實作 → 依卡上「驗收標準」自我驗證 → 回報 → 驗收後才進下一張。完成後更新該卡核取方塊為 `[x]` 並補「實作後」紀錄。臨時冒出的點子記入 tasks.md 末尾的 Backlog,不順手實作。

## 發布新版本(維護者)

映像建置與發布已由 CI 自動化(見 [.github/workflows/ci.yml](.github/workflows/ci.yml)):

1. 確認 `main` 綠燈——**五個 job 全過**:backend / frontend / migrations / e2e / images。
2. **更新系統套件版本**(v1.7.0 起 `backend/Dockerfile` 釘了 Debian 套件版本;Debian 釋出安全更新後舊版本會下架、建置失敗):
   ```bash
   python scripts/update_apt_pins.py          # 列出有新版本的套件(同時查 amd64 與 arm64)
   python scripts/update_apt_pins.py --write  # 改寫 Dockerfile,一起提交
   ```
3. 更新 `CHANGELOG.md`:把 `[Unreleased]` 內容整理到新版本標題下並註明日期,標註破壞性變更(⚠️)。同步更新 `README.md` 的專案狀態(「最近的更新」只留 5 版、每版一行,舊的刪掉,完整清單在 `docs/features.html` 的版本沿革;範圍用「–」不用波浪號,GitHub 會把兩個半形波浪號之間的字變成刪除線)、`docs/deploy/upgrade.md` 的釘選版本範例。
4. 打標籤並推送:

   ```bash
   git tag -a v1.2.0 -m "v1.2.0(日期):一句話說明"
   git push origin v1.2.0
   ```

5. `v*` 標籤觸發 CI 的 `images` job,建置並推送**雙架構(amd64 + arm64)**映像到 GHCR:
   - `ghcr.io/begin0808/course_scheduling_system-api`
   - `ghcr.io/begin0808/course_scheduling_system-worker`
   - `ghcr.io/begin0808/course_scheduling_system-web`

   每個映像會推 `:latest`、`:<版本標籤>`(即 `github.ref_name`)與 `:<commit sha>` 三個 tag。`main` push 僅建 amd64;**版本標籤才建雙架構**(arm64 走模擬,約需 20 分鐘)。
6. **等映像真的上架再建 Release**——標籤推上去的當下映像還在建,太早公開連結會讓人 `docker compose pull` 撲空。確認方式:

   ```bash
   docker buildx imagetools inspect ghcr.io/begin0808/course_scheduling_system-api:<版本> | grep Platform
   ```

7. 在 GitHub 建立 Release,關聯該標籤,貼上該版 CHANGELOG 內容,勾選 **Set as the latest release**。並附上檢測用程式碼壓縮檔(源碼檢測與上架審查用;會從該版正式映像產生 `requirements.txt`,所以要等映像上架):
   ```bash
   python scripts/make_scan_bundle.py v1.2.0 --verify   # 產生到 dist-scan/,並用解開的內容實際建置三個映像
   gh release upload v1.2.0 dist-scan/Course_Scheduling_System-v1.2.0-scan.zip
   ```
8. **發布前最後一道**:在乾淨環境拉**正式映像**跑一次(不是本機建的那份)——CI 驗的是從原始碼建的映像,使用者拉到的是 `images` job 產出的那份,兩者從未同時被驗證過。至少走到:六容器 healthy → 首次登入改密 → 設定精靈 → 系統管理頁(**「系統版本」顯示的目前版本須等於本次標籤**,確認 `APP_VERSION` 有注入)→ 立即備份。
9. 使用者升級:`.env` 設 `IMAGE_TAG=<版本>` → `docker compose pull && docker compose up -d`(見 [docs/deploy/upgrade.md](docs/deploy/upgrade.md))。`IMAGE_TAG` 即對應此處推送的版本標籤。

## 授權

貢獻即表示你同意以 [AGPL-3.0-only](LICENSE)(僅第 3 版)授權釋出你的貢獻(v1.4.1 起;v1.4.0 以前的版本為 MIT)。
