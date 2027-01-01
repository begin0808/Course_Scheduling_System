# 排課與調代課系統 · Course Scheduling System

[![CI](https://github.com/begin0808/Course_Scheduling_System/actions/workflows/ci.yml/badge.svg)](https://github.com/begin0808/Course_Scheduling_System/actions/workflows/ci.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

**開源免費、單校自架、純 Web 的中小學排課與調代課系統。** 適用國小、國中、普通型高中、綜合型高中、技術型高中,以**教學組長**的日常工作流程為中心設計。

從學期基礎資料、手動與自動排課(OR-Tools CP-SAT 引擎),到學期中最繁瑣的請假、代課、調課、通知與鐘點統計,一套涵蓋。以 Docker Compose 一鍵部署在校內一台主機上,資料不出校。

> **English summary:** A free, open-source (AGPL-3.0), self-hosted, web-based course-scheduling and teacher-substitution system for Taiwanese K–12 schools. It covers the school-timetabling office's full workflow: semester/period setup, manual drag-and-drop scheduling, automatic scheduling via an OR-Tools CP-SAT engine with human-readable conflict explanation, and the day-to-day of leave requests, substitute assignment, notifications, and substitution-hour reporting. One school, one self-hosted deployment (no multi-tenant SaaS). One-command Docker Compose install. UI is Traditional Chinese with Taiwan educational terminology.

---

## 功能總覽

| 領域 | 內容 |
|---|---|
| **基礎資料** | 學期/節次表(多學制範本)、教師/班級/科目/場地、Excel 匯入、設定精靈、開新學期複製、混合學制(班級↔節次表指派) |
| **配課與手動排課** | 配課管理(跑班群組、協同教學、連堂)、鐘點即時統計、拖拉式週課表、單格衝突檢查(<100ms)、多草稿版本管理與發布 |
| **自動排課** | OR-Tools CP-SAT 引擎,H1–H10 硬約束 + S1–S8 軟約束加權;背景求解含即時進度;**無解時以教務語言定位衝突**並支援部分排課 |
| **調代課** | 請假登記與受影響節次展開、代課推薦引擎、調課驗證、指派即生效、站內+Email 通知與確認、今日看板與 A4 公告列印、月結鐘點統計(Excel) |
| **報表/匯出** | 班級/教師/場地課表匯出 Excel / PDF(內嵌中文字型)/ PNG、全校總表與批次 zip(Excel / PDF) |
| **維運** | 每日自動備份 + 手動備份 / 下載 / 上傳還原(還原前自動保護、還原後強制重登)、稽核紀錄、RBAC(管理員/主任/組長/教師) |

---

## 快速開始

需先安裝 [Docker](https://docs.docker.com/get-docker/)。**完整步驟(含 Windows / Linux / NAS)見 [部署手冊](docs/deploy/README.md)。**

### 一鍵安裝腳本(最簡單)

下載後執行,回答校名、管理員密碼、埠號三個問題即可。金鑰自動產生、埠號衝突自動閃開,不必手改 `.env`。

**Windows(PowerShell)**,一次貼一行、按 Enter:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/install.ps1 -OutFile "$HOME\Downloads\install.ps1"
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\install.ps1"
```

**Linux / macOS / NAS**:

```bash
curl -fLO https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/install.sh
bash install.sh
```

> 刻意設計成「先下載、再執行」而非 `curl | sh`——這是要進學校主機的東西,請先打開看過內容。

### 拉取官方映像(推薦)

```bash
mkdir scheduling && cd scheduling
curl -fLO https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/docker-compose.yml
curl -fL  https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/.env.example -o .env
# 編輯 .env:設定 ADMIN_PASSWORD、SCHOOL_NAME、SECRET_KEY、POSTGRES_PASSWORD
docker compose pull
docker compose up -d
```

> **Windows 使用者**:上面是 bash 語法,PowerShell 的 `curl` 是 `Invoke-WebRequest` 的別名、
> 吃不懂 `-fLO`。請改用[安裝指南](docs/deploy/install.md)裡的 PowerShell 版本下載指令。

### 從原始碼建置

```bash
git clone https://github.com/begin0808/Course_Scheduling_System.git
cd Course_Scheduling_System
cp .env.example .env      # 設定 ADMIN_PASSWORD、SCHOOL_NAME、SECRET_KEY、POSTGRES_PASSWORD
docker compose up -d      # 首次會建置映像,需數分鐘
```

啟動後開瀏覽器連 `http://<主機IP>`(本機為 <http://localhost>),以 `.env` 的管理員帳密登入,依設定精靈完成建置。

**想先試看看?** 還沒建學期時,到「系統管理 → 示範資料」按一下,會建出一所完整的虛構國中(18 班、48 位教師、384 筆配課),十幾秒就能跑出全校課表——不必先手 key 資料就能把排課、調代課、匯出、備份整套流程走過一遍。

- 健康檢查:`http://localhost/api/health` → `{"status":"ok"}`
- 容器狀態:`docker compose ps`(六個容器皆應 healthy)

### 硬體最低需求

2 核 / 4GB RAM / 10GB 磁碟(自動排課建議 4 核 8GB)。支援 x86-64 與 ARM64(NAS / 樹莓派)。

---

## 畫面

| 排課工作台(拖拉排課、三視角、即時衝突) | 自動排課(進度、軟約束達成度) |
|---|---|
| ![排課工作台](docs/manual-img/04-workbench.png) | ![自動排課](docs/manual-img/05-auto-schedule.png) |

| 今日調代課看板(可列印 A4 通知單) | 課表查詢與匯出(Excel / PDF / PNG) |
|---|---|
| ![今日調代課](docs/manual-img/08-daily-board.png) | ![課表查詢](docs/manual-img/09-timetable-query.png) |

| 年級檢視(同一年級各班並排排課) | 全校教師週總表(調代課一目了然) |
|---|---|
| ![年級檢視](docs/manual-img/19-workbench-grade.png) | ![教師週總表](docs/manual-img/20-teacher-week.png) |

完整逐章圖解見[教學組長操作手冊](https://begin0808.github.io/Course_Scheduling_System/),也可以看 [16 支操作示範影片](https://www.youtube.com/playlist?list=PLMemgzrSRoas)(YouTube)。

---

## 文件

| 文件 | 內容 |
|---|---|
| [**教學組長操作手冊**](https://begin0808.github.io/Course_Scheduling_System/)（[原始檔](docs/index.html)、[PDF 版](https://github.com/begin0808/Course_Scheduling_System/releases/latest/download/Course_Scheduling_System-manual.pdf)） | 給使用者:設定精靈、配課、排課、調代課、匯出、備份、FAQ(11 章圖文網頁;PDF 版 A4 可列印) |
| [**操作示範影片**](https://www.youtube.com/playlist?list=PLMemgzrSRoas) | 16 支、每支約一到三分鐘:安裝、第一次設定、節次表、排課、學期中導入課表、請假調代課、匯出、備份升級等(YouTube) |
| [**功能總覽**](https://begin0808.github.io/Course_Scheduling_System/features.html)（[原始檔](docs/features.html)） | 目前版本的全部功能、已知限制與規劃中項目(一頁看完) |
| [部署手冊](docs/deploy/README.md) | 給安裝者:安裝、升級、備份、網域 HTTPS、FAQ |
| [架構設計](docs/architecture.md) | 需求、資料模型、排課引擎、技術棧(規格權威來源) |
| [開發任務卡](docs/tasks.md) | Milestone 與逐卡實作紀錄 |
| [變更紀錄](CHANGELOG.md) | 各版本變更 |
| [貢獻指南](CONTRIBUTING.md) | 開發環境、程式風格、測試、發布流程 |

> **離線閱讀**:上表 `docs/` 下的每份 `.md` 都有一份對應的 `.html`(如 `docs/deploy/install.html`),
> 附側邊目錄與深/淺色切換,雙擊即可用瀏覽器開,不必連網、不必裝軟體——機房裡沒網路時特別好用。
> 這些 HTML 由 `python scripts/build_docs.py` 從 Markdown 產生,**請勿直接編輯**;改完 `.md` 重跑一次即可。

---

## 技術棧

| 層 | 技術 |
|---|---|
| 前端 | Vue 3 + TypeScript + Vite + Pinia + Naive UI |
| 後端 | Python 3.12 + FastAPI + SQLAlchemy 2 + Pydantic v2 |
| 排課引擎 | Google OR-Tools CP-SAT(RQ + Redis 背景執行) |
| 匯出 | openpyxl(Excel)、WeasyPrint(PDF,內嵌 Noto CJK)、poppler(PNG) |
| 資料庫 | PostgreSQL 16 |
| 反向代理 | Caddy(內網 HTTP;設網域即自動 HTTPS) |
| 部署 | Docker Compose(6 容器:web / api / worker(排課)/ worker-ops(匯出·備份·定時)/ postgres / redis) |

---

## 專案狀態

**目前版本:v1.9.22(2027-01-01)**,請直接從最新版開始安裝(見上方[快速開始](#快速開始))。

最近的更新:

| 版本 | 重點 |
|---|---|
| v1.9.22 | 可以用手機或平板巡堂並留下紀錄(學校決定是否開放);儀表板可只列印目前這一節 |
| v1.9.21 | 新增空堂查詢;學校可開放老師請假時填寫自己找好的代課老師 |
| v1.9.20 | 配課可以一次清除場地類型,通知確認看板的狀態更準確 |
| v1.9.19 | 通知信可以設定寄件人名稱 |
| v1.9.17 | 換學年也可以連配課、跑班群組和課表一起複製 |

- **所有版本**:[版本沿革](https://begin0808.github.io/Course_Scheduling_System/features.html#history)(每版一行)、[CHANGELOG](CHANGELOG.md)(完整說明)。
- **升級**:見[升級說明](docs/deploy/upgrade.md)。v1.4.x 以前的學校要先升到 v1.6.1,再升到最新版。
- **測試**:後端 1045 項、端對端 86 項自動測試,每次提交都在完整的 Docker 環境跑過。

系統仍在實際校園環境試用中,若你是第一批使用者,歡迎加入 [LINE 社群](https://line.me/ti/g2/hP0Lg7mqvE5rvWg0sE9MHI-QsLkd94Cfp3wKcg) 或透過 [Issues](https://github.com/begin0808/Course_Scheduling_System/issues) 回報任何問題。

---

## 回報問題與意見回饋

發現錯誤、有功能建議,或想分享貴校的使用經驗,都非常歡迎:

- **LINE 社群「排課與調代課系統｜使用者交流」**:[點此加入](https://line.me/ti/g2/hP0Lg7mqvE5rvWg0sE9MHI-QsLkd94Cfp3wKcg)(可用暱稱加入)。使用上的問題可以直接在群組提問,其他學校的老師也能一起交流;**新版發布會在群組公告**(改了什麼、要注意什麼、怎麼升級)。LINE 社群(OpenChat)**只開放日本、台灣、泰國使用**,其他地區或無法加入的老師,請到 [GitHub Issues](https://github.com/begin0808/Course_Scheduling_System/issues) 提問,或 Email 聯繫開發者李佳恩老師。

  <img src="docs/img/line-community-qr.jpg" alt="LINE 社群 QR Code" width="160">

- **回報問題 / 提出建議**:於本專案開 [GitHub Issue](https://github.com/begin0808/Course_Scheduling_System/issues)(附上操作步驟與 `docker compose logs` 片段會更快解決)。Issue 是公開的,請不要寫出學校內部資料、老師或學生的姓名。
- **來信聯絡**(不公開):專案開發者 **國立南大附中 李佳恩老師** — [begin0808@gmail.com](mailto:begin0808@gmail.com)。需要附上課表、截圖等資料,或不方便公開討論時,請用這個方式。

這套系統是為第一線教學組長而寫的,你的實際使用回饋對它的改進最有幫助。

## 授權

自 **v1.4.1** 起採用 [GNU Affero 通用公共授權第 3 版](LICENSE)(AGPL-3.0-only),之後的版本都採用 AGPL-3.0。
Copyright (C) 2026 國立南大附中 李佳恩 與本專案貢獻者。

- **學校自架、使用、修改都免費**,不需要申請,也沒有使用人數或年限的限制。
- **修改後再提供給別人使用時,必須公開修改後的完整原始碼**,而且同樣採用 AGPL-3.0。不論是把程式交給別人,還是架成網站讓其他學校從網路上使用,都算「提供給別人使用」。
- 這樣規定是為了讓所有改良都能回饋給每一所學校,不會被包裝成封閉的商業產品販售。
- 系統的登入頁與側邊欄有「原始碼」連結。修改過程式再提供給別人使用的人,請把連結改成自己修改後的原始碼位置(`frontend/src/api/system.ts` 的 `SOURCE_URL`)。

**v1.4.0 以前(含)的版本以 MIT 授權發布**,那些版本仍照 MIT 使用;v1.4.1 起的新版本適用 AGPL-3.0。

執行時使用的第三方元件與其授權見 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)(皆與 AGPL-3.0 相容)。
