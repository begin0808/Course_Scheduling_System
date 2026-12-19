# 安裝指南

從零把系統架起來。整個過程約 15 分鐘(含下載映像)。

> ▶ **示範影片**:[01 安裝](https://youtu.be/bklDetJlA1U)(YouTube,不到兩分鐘;[全部影片](https://www.youtube.com/playlist?list=PLMemgzrSRoas))

**有兩條路,選一條就好:**

| | 適合誰 | 你要做的事 |
|---|---|---|
| **[一鍵安裝腳本](#一鍵安裝推薦)** | 絕大多數人 | 裝 Docker → 執行腳本 → 回答三個問題 |
| [手動安裝](#手動安裝) | 想完全掌握每一步、或環境特殊 | 下面的步驟 0～3 |

兩者做的事完全一樣,腳本只是把手動的步驟 1～3 自動化(含產生金鑰、閃開被占用的埠號)。

---

## 一鍵安裝(推薦)

### 步驟 A:先裝好 Docker

同下方[步驟 0](#步驟-0先裝好-docker),裝完請確認 Docker 已啟動。

### 步驟 B:下載並執行安裝程式

**Windows**:從「開始」功能表搜尋「PowerShell」並打開,**一次複製一行**,在視窗裡按滑鼠右鍵貼上,再按 **Enter**。

第一行,下載安裝程式(放在「下載」資料夾):

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/install.ps1 -OutFile "$HOME\Downloads\install.ps1"
```

第二行,執行安裝程式:

```powershell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\install.ps1"
```

接著依畫面回答三個問題:

| 問題 | 怎麼填 |
|---|---|
| 學校名稱 | 輸入校名,按 Enter |
| 管理員密碼 | 自己設一組,至少 8 個字元,要輸入兩次。**打字時只會看到星號,是正常的**,打完按 Enter |
| 對外連接埠 | 直接按 Enter,用預設值 |

之後會自動下載並啟動,第一次要幾分鐘,請不要關掉視窗。看到「安裝完成」和連線網址就好了。

> **貼上後沒有反應?** 最後一行要自己按 Enter 才會執行。
>
> **指令要貼在 PowerShell**,不是 Docker Desktop 裡的 AI 聊天室(Gordon)。Docker Desktop 只要開著就好。
>
> `-ExecutionPolicy Bypass` 是因為 Windows 預設不准執行指令檔;只對這一次執行有效,不會改動電腦的設定。
>
> 分成下載、執行兩步,是因為這是要進學校主機的東西,想先看內容可以在第二行之前執行 `notepad "$HOME\Downloads\install.ps1"`,看完關掉記事本即可。

**Linux / macOS / NAS**:

```bash
curl -fLO https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/install.sh
less install.sh            # 先看過(可略)
bash install.sh
```

### 腳本會做什麼

1. 檢查 Docker 裝好沒、引擎有沒有在跑(沒有的話直接告訴你該怎麼辦)
2. 建立安裝資料夾,下載 `docker-compose.yml` 與升級程式(`upgrade.ps1` / `upgrade.sh`,v1.8.0 起)
3. **問你三件事**:校名、管理員密碼(輸入時不顯示)、對外埠號
4. 自動產生 `SECRET_KEY`(不需要 openssl)
5. 寫出 `.env`——你不必開文字編輯器
6. 下載映像、啟動六個容器、確認系統回應
7. 印出**校內其他電腦要連的網址**,並開啟瀏覽器
8. Windows 會在桌面建立「**升級排課系統**」捷徑,之後有新版時點兩下即可升級(見[升級指南](upgrade.md))

埠號 80 或 443 被其他服務占用時,腳本會自動改用可用的埠並告訴你。

### 常用選項

```bash
bash install.sh --path /opt/scheduling    # 指定安裝位置(Windows 用 -InstallPath)
bash install.sh --port 8080               # 指定埠號
bash install.sh --skip-start              # 只產生設定檔,先不啟動(想自己看過 .env)
bash install.sh --reconfigure             # 已裝過,要重新設定校名/密碼
```

裝好之後直接跳到[驗證安裝成功](#驗證安裝成功)。

### 想在同一台主機再裝一套(測試環境)

**這件事有陷阱,務必看一下。** Docker 用「專案名稱」決定哪些容器與資料屬於同一套,本系統固定叫 `scheduling`。所以在同一台主機的另一個資料夾重跑安裝,**不會產生第二套,而是會接管既有那一套**——連資料庫也是同一份。

腳本會偵測到這個情況並擋下來,提示你改用不同的專案名稱:

```bash
# Linux / macOS / NAS
bash install.sh --project-name scheduling-test --path ~/scheduling-test --port 8090

# Windows PowerShell
powershell -ExecutionPolicy Bypass -File "$HOME\Downloads\install.ps1" -ProjectName scheduling-test -InstallPath D:\scheduling-test -Port 8090
```

這樣兩套會完全獨立:容器、資料庫、備份各走各的,可以同時執行(埠號要不同)。專案名稱會記在該資料夾的 `.env` 裡,之後在該目錄下 `docker compose` 各項指令都會自動沿用,不必每次加參數。

> 要移除測試環境:`cd` 到它的資料夾執行 `docker compose down -v`(`-v` 會一併刪掉資料)。
> **執行前務必確認自己在測試環境的資料夾**,在正式環境的資料夾下這條指令會刪光你的排課資料。

---

## 手動安裝

以下是腳本背後實際做的事。想自己一步步來、或環境特殊(例如需要走 Proxy)時看這段。

---

## 步驟 0:先裝好 Docker

系統以 Docker Compose 運行,主機只需要裝 **Docker**(含 Docker Compose,現代版本已內建)。

### Windows

最快的方式是用 Windows 內建的套件管理員,在 PowerShell 執行一行:

```powershell
winget install Docker.DockerDesktop
```

或到 [Docker Desktop for Windows](https://docs.docker.com/desktop/install/windows-install/) 下載安裝檔。

接著:

1. 在安裝檔上按右鍵 →「**以系統管理員身分執行**」;安裝程式問安裝方式時,選 **All-users installation**(所有使用者)。
2. 安裝時若提示啟用 WSL 2,照著開啟即可。
3. **裝完請重新開機**(WSL 2 需要)。
4. 開啟 Docker Desktop,等左下角變綠燈(Engine running)。
5. 開「終端機 / PowerShell」,執行 `docker --version` 有版本號即成功。

Windows 家用版也可以安裝。這幾步都需要電腦的**管理員權限**;學校電腦的管理員密碼若在資訊組,請資訊組協助輸入。

#### 安裝失敗:「requires the "Virtual Machine Platform" Windows feature」

新版 Docker Desktop 可以只裝給目前的使用者(per-user installation)。這種裝法沒有管理員權限,開不了 Windows 的「**虛擬機器平台**」功能,就會出現這個訊息。擇一處理:

- **做法 A(最簡單)**:按 Close 關掉,在安裝檔上按右鍵 →「以系統管理員身分執行」,這次選 **All-users installation**,裝完重新開機。
- **做法 B**:開始功能表搜尋「PowerShell」→ 右鍵 →「以系統管理員身分執行」,輸入 `wsl --install` 並等它跑完,**重新開機**後再執行一次安裝檔。

照做之後還是不行,再檢查兩件事:

1. **虛擬化有沒有開**:開「工作管理員」→「效能」→「CPU」,右下角要寫「**虛擬化:已啟用**」。寫「已停用」的話,要進 BIOS 開啟 Intel VT-x(或 AMD 的 SVM),通常請資訊組協助。
2. **電腦有沒有還原卡(硬碟保護)**:有些學校電腦一重新開機就會還原,剛開好的功能又不見了,所以每次都卡在這一步。請資訊組先關閉保護,或改成不還原;架設系統的主機本來也不能裝還原卡,否則資料會在重新開機後消失。

### Linux(Ubuntu / Debian,校內伺服器常見)

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # 讓目前使用者免 sudo 用 docker(需重新登入生效)
```

重新登入後 `docker compose version` 有版本號即成功。

### NAS(Synology / QNAP)

- **Synology**:「套件中心」安裝 **Container Manager**(舊機型為 Docker)。DSM 7.2+ 的 Container Manager 內建 Compose,可直接在「專案」頁貼上 `docker-compose.yml`。
- **QNAP**:「App Center」安裝 **Container Station**,其中的「應用程式(Applications)」支援 docker-compose.yml。
- NAS 記憶體建議 ≥ 4GB;自動排課較吃資源,尖峰時建議 8GB。

> NAS 圖形介面的操作細節各機型略有差異,但核心都是「貼上 compose 設定 → 提供 .env 環境變數 → 建立專案」。以下命令列步驟同樣適用於在 NAS 上開 SSH 操作。

---

## 步驟 1:取得設定檔

### 方式 A:拉取官方預建映像(推薦)

只需要兩個檔案:`docker-compose.yml` 與 `.env`。建立一個空資料夾(例如 `scheduling`),放入本專案的 `docker-compose.yml`,並在同層建立 `.env`(見步驟 2)。

**Linux / macOS / Git Bash**:

```bash
mkdir scheduling && cd scheduling
# 下載 docker-compose.yml 與 .env.example(從專案 Releases 頁或原始碼取得)
curl -fLO https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/docker-compose.yml
curl -fL  https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/.env.example -o .env
```

**Windows PowerShell**:

```powershell
mkdir scheduling; cd scheduling
$base = "https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main"
Invoke-WebRequest "$base/docker-compose.yml" -OutFile docker-compose.yml
Invoke-WebRequest "$base/.env.example"       -OutFile .env
```

> Windows 請照上面這段,**不要照抄 bash 那段的 `curl`**。PowerShell 的 `curl` 是
> `Invoke-WebRequest` 的別名,吃不懂 `-fLO` 這種參數,會直接報錯。真要用內建的
> curl 程式必須寫全名 `curl.exe`。

### 方式 B:從原始碼建置

```bash
git clone https://github.com/begin0808/Course_Scheduling_System.git
cd Course_Scheduling_System
cp .env.example .env
```

---

## 步驟 2:修改 `.env`

用文字編輯器打開 `.env`,**最少**設定這幾項:

```ini
ADMIN_PASSWORD=改成你的管理員密碼      # 把這行前面的 # 拿掉;首次登入後系統會再要求你改一次
SCHOOL_NAME=○○國民中學                # 顯示在介面與匯出的課表上
SECRET_KEY=改成一長串隨機字元          # 見下方產生方式,務必更換
POSTGRES_PASSWORD=改成一長串隨機字元   # 資料庫密碼,產生方式同 SECRET_KEY(要另外產生一組)
```

**產生隨機 `SECRET_KEY`、`POSTGRES_PASSWORD`**(兩項各產生一組,不要用同一組):

```bash
openssl rand -hex 32        # Linux / macOS / Git Bash
```

Windows 沒有內建 `openssl`(它是隨 Git for Windows 一起裝的),在 PowerShell 改用:

```powershell
$b = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
($b | ForEach-Object { $_.ToString('x2') }) -join ''
```

把印出來的那 64 個字元貼到 `SECRET_KEY=` 後面即可;再執行一次,貼到 `POSTGRES_PASSWORD=` 後面。

> ⚠️ **改完 `.env` 再啟動。** 管理員帳號只在系統**第一次啟動**時,依當時 `.env` 的 `ADMIN_PASSWORD` 建立;之後再改 `.env` 的密碼、重新啟動,都**不會**改到已經建立的帳號。如果先啟動過一次才改:沒設 `ADMIN_PASSWORD` 時,請用下方「登不進去怎麼辦」的指令自己設定密碼(v1.5.0~v1.6.x 會把臨時密碼寫在 `docker compose logs api`;v1.4 以前的版本是 `changeme`)。`POSTGRES_PASSWORD` 也一樣只能在第一次啟動前設定,資料庫建好後再改,系統會連不上資料庫。
>
> **密碼請只用英文字母與數字。** docker compose 會把 `.env` 值裡的 `$` 當成變數展開(`my$ecret123` 實際變成 `my`),`#` 前面有空白會被當成註解切掉,而且都沒有任何錯誤訊息。第一次登入時系統會要求你改密碼,那時就可以用含符號的密碼了。(用安裝程式 `install.sh` / `install.ps1` 安裝的不受影響,它會自動處理。)

> 沒改 `SECRET_KEY` 不會讓系統起不來——程式偵測到仍是範例值時會自動換一把隨機金鑰。
> 但那把金鑰只存在記憶體裡,**容器一重啟所有人就被登出**,所以還是設一個固定值為宜。

其餘設定(資料庫帳號與名稱、Redis、時區)維持預設即可。詳細每一項說明見 `.env.example` 內的註解。

> **`.env` 含機密,切勿上傳到 GitHub、雲端硬碟或任何公開處。** 本專案的 `.gitignore` 已排除它。

---

## 步驟 3:啟動

### 方式 A(拉取映像)

```bash
docker compose pull      # 下載官方映像(首次較久)
docker compose up -d     # 背景啟動六個容器
```

### 方式 B(從原始碼建置)

```bash
docker compose up -d     # 首次會自動建置映像,需數分鐘
```

啟動後首次會**自動執行資料庫遷移**(建立所有資料表),你不需要手動做任何 SQL。

---

## 驗證安裝成功

```bash
docker compose ps        # 六個容器應皆為 running / healthy
curl http://localhost/api/health
# 預期回應:{"status":"ok"}
```

用瀏覽器開:

- 本機:<http://localhost>
- 校內其他電腦:`http://<主機的區網IP>`(例如 `http://192.168.1.50`,IP 用 `ipconfig` / `ip a` 查)

以 `.env` 設定的 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 登入,系統會要求你**首次改密碼**,接著進入**設定精靈**,依畫面五步驟建立學期、教師、班級、科目即可開始使用。

**登不進去怎麼辦?** 一直顯示「帳號或密碼錯誤」、接著被鎖 15 分鐘,代表帳號已經建好(帳號不存在時不會鎖定),只是資料庫裡的密碼和你輸入的不同——跟網路、IP、在不在國外都無關。在系統資料夾執行:

```bash
docker compose exec api python -m app.scripts.reset_admin
```

依畫面提示**輸入新密碼兩次**(輸入時不會顯示),同時解除鎖定,再用帳號 `admin` 和新密碼登入。資料完全不受影響。(v1.7.0 起;v1.3.2~v1.6.x 是在畫面上印出臨時密碼。更早的版本請先升級。)

### 想先試看看再決定?載入示範資料

還沒建任何學期時,到「系統管理 → 示範資料」按一下,系統會建出一所完整的虛構國中(臺南市市立敦品國中:18 班、48 位教師、384 筆配課),十幾秒就能跑出一張全校課表。適合評估階段先把整套流程走過一遍,不必先手 key 幾百筆資料。

**只有在系統完全沒有學期時才能載入**,以免蓋掉正式資料。試用完要正式啟用時,建議重新安裝一套乾淨的系統,不要把示範資料與真實資料混在一起。

---

## 硬體最低需求

| 項目 | 最低 | 建議(含自動排課) |
|---|---|---|
| CPU | 2 核 | 4 核 |
| 記憶體 | 4 GB | 8 GB |
| 磁碟 | 10 GB | 20 GB(含備份保留 30 份) |
| 架構 | x86-64 或 ARM64(NAS/樹莓派可) | — |

官方映像同時提供 `linux/amd64` 與 `linux/arm64`,Docker 會自動挑選符合你主機的版本。

---

## 埠號被占用怎麼辦?

預設對外走 80 埠。若該埠已被其他服務使用,改 `.env`:

```ini
HTTP_PORT=8080
```

重新 `docker compose up -d`,改用 `http://<主機IP>:8080` 連線。

**另外要注意 443 埠**:系統會**無條件占用 443**,即使你沒有啟用 HTTPS。若主機上已有其他服務(例如另一套網站系統)占著 443,啟動時會出現:

```
Bind for 0.0.0.0:443 failed: port is already allocated
```

這個訊息只提 443,很容易誤以為跟自己設的 80 埠有關。解法是在 `.env` 加一行改掉它:

```ini
HTTPS_PORT=8443
```

不影響內網以 HTTP 使用;日後真要啟用網域 HTTPS 時再調整即可。(一鍵安裝腳本會自動偵測並閃開。)

---

下一步:設定[每日自動備份與異地備援](backup.md);若要讓校外也能連,見[網域與 HTTPS](https.md)。遇到問題見 [FAQ](faq.md)。
