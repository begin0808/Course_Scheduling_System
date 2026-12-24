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

完整逐章圖解見[教學組長操作手冊](https://begin0808.github.io/Course_Scheduling_System/),也可以看 [14 支操作示範影片](https://www.youtube.com/playlist?list=PLMemgzrSRoas)(YouTube)。

---

## 文件

| 文件 | 內容 |
|---|---|
| [**教學組長操作手冊**](https://begin0808.github.io/Course_Scheduling_System/)（[原始檔](docs/index.html)、[PDF 版](https://github.com/begin0808/Course_Scheduling_System/releases/latest/download/Course_Scheduling_System-manual.pdf)） | 給使用者:設定精靈、配課、排課、調代課、匯出、備份、FAQ(11 章圖文網頁;PDF 版 A4 可列印) |
| [**操作示範影片**](https://www.youtube.com/playlist?list=PLMemgzrSRoas) | 14 支、每支約一到三分鐘:安裝、第一次設定、排課、請假調代課、匯出、備份升級等(YouTube) |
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

**v1.9.12 已發行(2026-12-24)。** 六大里程碑 M0–M5 全部完成,功能齊備並經完整驗收(後端 901 項單元/整合測試、70 項 Playwright 端對端測試涵蓋全部 22 個頁面,每次提交皆對真實 Docker 全棧跑過)。官方映像(amd64 + arm64)已發布於 GHCR。

v1.9.12 可以**匯入已排好的課表**(學期中才導入的學校,把原本的課表整理成一節一列的 Excel 匯入,建立鎖定的草稿、配課自動產生,不必在工作台一節一節拖);v1.9.11 讓節次表裡**固定用途的格子可以自己填名稱**(例如週三下午「教學研究」,課表與列印都顯示;⚠️ 節次資料表多一個欄位,升級前會自動備份);v1.9.10 讓**跑班群組的課調課時先只列出同一批班級的跑班節次**(例如整個年級國英數綁在一起讓資源班抽離,只能國英數互換;其他節次收起來並提醒,仍可展開選);v1.9.9 讓**沒用到「課表上指定超鐘點節次」的學校不會看到相關提醒**(學期裡還沒人標過時,教師課表不顯示「還差幾節」、超鐘點明細不列那一欄);v1.9.8 可以**鎖定超鐘點節次**(組長確認大家都標好後按「鎖定」,整個學期的標記就不能再改,要改先解鎖;教師課表寫出最後修改的日期與修改人;⚠️ 新增一張資料表,升級前會自動備份);v1.9.7 可以在**課表上指定超鐘點節次**(課表查詢的教師課表點格子標「超」,連堂每一節分開標;匯出教師課表那幾格加註「（超）」,配課頁的超鐘點明細寫出標在哪幾節;⚠️ 新增一張資料表,升級前會自動備份);v1.9.6 修正**自動排課停在「排隊中」**(回到自動排課頁會接回背景還在跑的排課,同一個學期不能重複開始;排隊時寫出前面是哪個學期的排課、大約等多久;排課程式沒在執行時按下開始就直接提示,排隊中的排課可以立刻取消);v1.9.5 修正**升級後瀏覽器還在用舊畫面**(升級後重新整理就是新版;從 v1.9.4 以前升上來的這一次請按 Ctrl + F5),「複製到新學期」的年級進位跟著目標學年度自動切換;v1.9.4 **第 1 學期複製到第 2 學期可以連配課和課表一起帶過去**(課表複製成草稿,改完有變動的配課再調整、發布;從第 1 學期複製預設改成同學年第 2 學期、年級不進位);v1.9.3 **新增節次表可以複製既有的節次表**(某些年級有幾節不排課時,複製一套、改那幾格、把班級指過去,不必重打每一節的時間);v1.9.2 **排課工作台、導師調整課表的分組課同一格列出每一組的科目與老師**(先前只看得到第一組);v1.9.1 **列印課表一節一格**(連堂不再合併成一大格,每張印出來一樣長),節次下面寫上課時間;v1.9.0 新增**國小導師調整課表**(課表排好後,組長開放一份草稿到幾點幾分,國小班的導師登入後可以把自己班裡、只有自己上的兩節課互換,例如今天的數學換明天的國語;不能排進空堂、不能動科任與鎖定的課,組長看得到每一筆異動、可以退回,確認後照常發布;⚠️ 新增兩張資料表,升級前會自動備份);v1.8.4 修正錄影片時發現的三個小問題(課表查詢「看某一週」有上課日對調卻寫「沒有異動」、自動排課完成後來源草稿跳回第一份、只是打開排課工作台就多一份草稿A);v1.8.3 修正**分組課(跑班群組)**在排課工作台拖不出連堂(一律變成單節);v1.8.2 修正配課有**兩條以上連堂規則**(例如 4 連堂 + 2 連堂)時,排課工作台排不出第二種連堂、鎖定後自動排課失敗;v1.8.1 加快**三角調課與調課**列出結果的速度(有上課日對調或停課日的學期,從十幾秒降到 1 秒內);v1.8.0 新增**升級程式**(Windows 桌面點兩下「升級排課系統」、Linux / NAS 執行 `bash upgrade.sh`:先備份再升級,新版沒有正常啟動或事後發現問題可以**退回上一版**,資料庫一併還原;手動升級照樣可以用),升級前備份只留最新 3 份,並修正還原較舊版本做的備份會失敗一半;v1.7.10 可以設定**上課日對調**(兩天整天或半天對調課表,全校或年級、班級;存檔前先檢查不能來的老師,請假、代課、調課、巡堂表、週課表都照換過的課);v1.7.9 停課日可以看**停課空出來的老師**(每一節誰空出來、每人幾節,可匯出 Excel,排監考、督課用),代課推薦也會列入停課班級的任課老師;v1.7.8 排課工作台可以**把已排的課一次全部鎖定**(先手動排好一部分,剩下交給自動排課;自動排課頁也會提醒還有幾格沒鎖);v1.7.7 配課頁新增**超鐘點明細與畢業試算**(年級高的班先標、同一班先標滿,選畢業的年級看畢業後每週還有幾節超鐘點,可匯出 Excel);v1.7.6 **調代課處理頁面變短**(已結束、都處理完的假單先收起來,處理方式移到最上面),併班名單寫出不能選的老師與原因;v1.7.5 代課、調課也會避開教師的**不可排時段**(兼課老師不在學校的時段不會再被找來代課);v1.7.4 代課可以**直接打老師的名字找人**,不能代的老師也寫出原因;v1.7.3 排課工作台新增**年級檢視**(同一年級各班的課表並排,直接拖曳排課);v1.7.2 修正批次匯入時**打在範例列的第一筆資料不見**,跑班同一格的各組改**照配課頁的順序**排列;v1.7.1 依數位發展部複掃結果再修補(寄信加密的寫法、列印初始密碼通知單改為不開新視窗、測試程式不寫死密碼);v1.7.0 **安全強化第三輪**(數位發展部公共程式平臺上架審查):容器一啟動就是一般使用者、系統套件釘選版本、重設管理員密碼改為自己輸入(不再印出密碼),並提供排除測試程式的檢測用程式碼壓縮檔;v1.4.x 以前的學校要先升 v1.6.1 再升 v1.7.0。v1.6.1 **同班同科目每日節數上限**可以在「自動排課」頁自己設定;v1.6.0 **安全強化第二輪**:不再有系統預設密碼(每個帳號產生不同的初始密碼,匯入時附帳號密碼清單與通知單),寄信一律加密;v1.5.1 系統管理可以**寄測試信**(寄不出去時寫出原因,例如自簽憑證、帳密錯誤);v1.5.0 **安全強化**(依數位發展部源碼檢測:容器不以 root 執行、不內建預設密碼、寄信驗證憑證、套件弱點檢查);v1.4.22 新增**寒暑假輔導**學期(另排輔導課表,請假代課照常,不算超鐘點);v1.4.21 三角調課可以**指定老師**,湊不成時寫出卡在哪一節、為什麼;v1.4.20 新增**三角調課**(同一班三位老師輪流換課,列出可行的三人組合;三位老師與班級各有調課單,撤回一起撤);v1.4.19 新增**停課日**(全校、年級或班級,整天或第幾節到第幾節;請假不必代課、不能拿來調課補課,巡堂表與週課表標停課);v1.4.18 修正調課後**重新發布課表**時補課那一節消失的問題;v1.4.17 調代課紀錄與某一週的班級課表,調課**寫出對調的另一節在哪一天**;v1.4.16 跑班 5 組以內在班級課表**列出每位老師**,先調課再請假時已調走的節次**不再重複列出**;v1.4.15 課表查詢可以**看某一週實際的課表**(含調代課,異動標色),並新增身心調適假等常用假別;v1.4.14 新增**全校教師週總表**(老師為欄、標出這週的調代課,可列印或匯出 Excel);v1.4.13 修正跑班群組在班級課表只顯示一位老師(同一格改列出每一組);v1.4.12 調課可以**從較早的週開始找**(老師提早請假、想先補課),換不了的節次會**寫出原因**,代導半天改以「次」計;v1.4.11「代課鐘點統計」可以**自訂統計區間**(每月 15 日結算的學校可選 10/16~11/15);v1.4.10 已經上過的調課可以**事後補登**(「新增調課(未請假)」勾已經上過的節次;不通知老師),調代課紀錄也能篩出「調課(未請假)」,查老師多常換課;v1.4.9 同一天好幾節要一起換(例如學校活動讓兩班的第七、八節同時對調)也**調得成**了;v1.4.8 新學期第一次進「自動排課」會**自動建立草稿**,配完課就能直接排;v1.4.7 **資安修正**:登入失敗鎖定不會再被「同時送出」繞過(建議升級);v1.4.6 全校總表與批次 zip 都可以**匯出 PDF**;v1.4.5 老師**沒請假也能調課**(調代課處理的「新增調課」);v1.4.4 登記後可以**修改假別與計費方式**(已經上過的代課也可以改計費方式),請假的假別改成一定要選;v1.4.3 修正安排代導時操作紀錄沒寫出老師名字;v1.4.2 可以**補登**事後才登記的請假(已經過去的節次補登代課,不通知老師、列入鐘點統計);v1.4.1 起改採 **AGPL-3.0 授權**(見下方「授權」;功能與資料都沒有變動);v1.4.0 新增**代導**(導師請假當天由誰代他帶班,當天沒課也算、半天也算;可印代導通知單,月結分開記全天與半天天數;⚠️ 資料表結構變更,升級前會自動備份);v1.3.5 修正**併班**選不到老師(改列出這一節正在上課的老師),調課單加上記號說明;v1.3.4 讓跑班群組、導師、任教科目等下拉選單都能**打字搜尋**;v1.3.3 的儀表板新增**即時概況**(現在這一節各班在上什麼課、誰在上,已套用當天的調代課);v1.3.2 新增**重設管理員密碼**的指令(忘了密碼或第一次就登不進去時,不必刪資料或還原備份);v1.3.1 新增**帳號管理**(系統管理員可設定教學組長、教務主任的帳號);v1.3.0 支援**單雙週課程**(同一節單週、雙週輪流上不同的課,排課、請假代課、調課、巡堂表、鐘點都分單雙週;⚠️ 首次改動資料表結構,升級前請先備份);v1.2.19 支援**日薪代課**(國小常見:月結統計把鐘點與日薪分開列)並可**整批指派代課**(整張假單或整天一次派給同一位老師);v1.2.18 可**檢查課表**(發布前列出衝堂、教師不可排時段等衝突;事後修改不可排時段時當場提示已排的課);v1.2.17 修正登入按一次送出兩筆請求(輸錯密碼約第 3 次就被鎖定);v1.2.15、v1.2.16 修正跑班群組的兩個問題(同一位老師在群組裡重複配課時自動排課會排出撞課的課表;同一格有多筆同科目配課時,手動排課把每日節數重複計算);v1.2.12~v1.2.14 可列印**巡堂表**並匯出 Excel(依當天的調代課結果產生,社團另出分組巡堂單);v1.2.10、v1.2.11 讓**國中小、完全中學**跨部上課的老師,課表與通知單都標出實際上課時間,兩部節數不同(國中七節、高中八節)也不會漏課;v1.2.9 可一次匯出**全校教師課表**(總表與批次打包);v1.2.8 可用 Excel **批次更新既有教師**(新學年職務異動),並能**停用/啟用教師登入帳號**(離職教師保留歷史紀錄又進不來);v1.2.7 補上**學期起訖日期**的填寫與修改(先前畫面上無處可填,導致請假被擋);v1.2.6 修掉第一批外部使用者回報的三個問題(教師帳號首次登入卡死、無法事後補開教師帳號、未排課務清單過長時拖不動),並可在畫面上自行修改與重設密碼;v1.2.5 可列印**教師代課通知單與班級代課通知單**(照學校紙本格式,代課時可選計費方式);v1.2.4 的調代課處理會寫出處置方式(代課或調課、哪天補課);v1.2.3 起系統會顯示目前版本,並在有新版時提醒系統管理員(只提醒、不自動升級);v1.2.2 可列印**教師調課通知單與班級調課通知單**(照學校紙本格式);v1.2.1 補上**調課**的操作畫面——請假(含研習)的節次可直接列出雙方都有空的對調節次,支援跨週(最多四週)與連堂,補課日也會出現在今日看板。v1.2.0 起另有**一鍵示範資料**,裝好後兩分鐘內就能看到一張排好的全校課表。

**請直接從最新版開始安裝**(見上方快速開始);`v1.9.12` 是目前建議使用的版本。各版變更見 [CHANGELOG](CHANGELOG.md),開發歷程見 [docs/tasks.md](docs/tasks.md)。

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
