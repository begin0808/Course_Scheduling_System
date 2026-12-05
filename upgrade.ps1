#Requires -Version 5.1
<#
.SYNOPSIS
    排課與調代課系統 — Windows 升級程式(v1.8.0 起)

.DESCRIPTION
    把「備份 → 換 docker-compose.yml → 改 .env 的 IMAGE_TAG → pull → up -d」做成一次執行,
    升級失敗時可以一鍵退回升級前的版本與資料。

    放在安裝目錄(docker-compose.yml 與 .env 所在的資料夾)。第一次執行會在桌面建立
    「升級排課系統」捷徑,之後點兩下即可。手動升級(改 IMAGE_TAG 再 pull、up -d)照樣可以用。

    只適用「拉取官方映像」的部署;從原始碼建置的請用 git pull。

.EXAMPLE
    .\upgrade.ps1
    查詢最新版本,詢問後升級;有上一次升級的紀錄時,也可以選擇退回。

.EXAMPLE
    .\upgrade.ps1 -Version v1.8.1
    升級到指定版本。

.EXAMPLE
    .\upgrade.ps1 -Rollback
    退回上一次升級前的版本。

.LINK
    https://github.com/begin0808/Course_Scheduling_System/blob/main/docs/deploy/upgrade.md
#>
[CmdletBinding()]
param(
    # 要升級到哪一版(例如 v1.8.1)。不指定 = 最新版
    [string]$Version,
    # 退回上一次升級前的版本
    [switch]$Rollback,
    # 安裝目錄。預設 = 本程式所在的資料夾
    [string]$Path,
    # 不詢問,全部照預設回答(自動化測試用)
    [switch]$Yes,
    # 結束時等使用者按 Enter 再關窗(桌面捷徑用)
    [switch]$Pause,
    # 只建立桌面捷徑就結束(安裝程式用)
    [switch]$ShortcutOnly
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# 舊版 Windows 預設不啟用 TLS 1.2,不設會連不上 GitHub
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo = 'begin0808/Course_Scheduling_System'
$ReleaseApi = "https://api.github.com/repos/$Repo/releases/latest"
$RawRoot = "https://raw.githubusercontent.com/$Repo"
$GuideUrl = "https://github.com/$Repo/blob/main/docs/deploy/upgrade.md"
$VersionPattern = '^v\d+\.\d+\.\d+$'
$BackupPattern = '^backup_\d{8}_\d{6}_[a-z]+\.dump$'
# v1.4.x 以前要先升 v1.6.1 再升 v1.7.0 以後(見升級指南),不在這支程式的範圍
$MinVersion = [version]'1.5.0'
# 只升級到 v1.8.0 以後:退回時是用升級後那一版的程式還原資料庫,v1.8.0 起才會先清空再還原
$MinTarget = [version]'1.8.0'
$AppServices = @('web', 'api', 'worker', 'worker-ops')

# 在容器內執行的固定程式碼;檔名、原因一律以參數傳入,不拼進程式碼
$BackupCode = 'import sys; from app.services.backup import create_backup; print(create_backup(sys.argv[1]).name)'
$RestoreCode = 'import sys; from app.services.backup import create_backup, restore_backup; from app.core.session_epoch import force_logout_all; print(create_backup(sys.argv[2]).name); restore_backup(sys.argv[1]); force_logout_all()'

# ── 輸出小工具 ────────────────────────────────────────────────
function Write-Head($t) { Write-Host ''; Write-Host "  $t" -ForegroundColor Cyan }
function Write-Step($t) { Write-Host "  → $t" -ForegroundColor White }
function Write-Ok($t)   { Write-Host "  ✓ $t" -ForegroundColor Green }
function Write-Note($t) { Write-Host "    $t" -ForegroundColor DarkGray }
function Write-Attn($t) { Write-Host "  ! $t" -ForegroundColor Yellow }

function Exit-Tool([int]$Code) {
    if ($Pause) { Write-Host ''; $null = Read-Host '  按 Enter 關閉視窗' }
    exit $Code
}

function Stop-WithHelp {
    param([string]$Message, [string[]]$Hints)
    Write-Host ''
    Write-Host "  ✗ $Message" -ForegroundColor Red
    foreach ($h in $Hints) { Write-Host "    $h" -ForegroundColor Yellow }
    Exit-Tool 1
}

function Confirm-Choice([string]$Prompt) {
    if ($Yes) { return $true }
    $a = Read-Host "  $Prompt(Y/n)"
    return ($a -eq '' -or $a -match '^[Yy]')
}

# PowerShell 5.1 對原生程式做 2>&1 時會把 stderr 包成錯誤而中斷(即使回傳 0)。
# docker 常把正常訊息寫在 stderr,所以要收輸出的呼叫都走這裡,以退出碼判斷成敗。
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @Arguments 2>&1 | Out-String
        return [pscustomobject]@{ Ok = ($LASTEXITCODE -eq 0); Output = $out.Trim() }
    }
    finally { $ErrorActionPreference = $prev }
}

function Invoke-Compose([string[]]$Arguments) {
    return Invoke-Native docker (@('compose') + $Arguments)
}

# 要讓使用者看到進度(pull、up)的呼叫:輸出直接印在畫面上
function Invoke-ComposeLive([string[]]$Arguments) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker compose @Arguments
        return ($LASTEXITCODE -eq 0)
    }
    finally { $ErrorActionPreference = $prev }
}

function Get-LastLine([string]$Text) {
    $lines = @($Text -split "`r?`n" | Where-Object { $_.Trim() })
    if ($lines.Count -eq 0) { return '' }
    return $lines[-1].Trim()
}

# ── .env ─────────────────────────────────────────────────────
function Get-EnvValue([string]$Key) {
    $file = Join-Path $script:Dir '.env'
    $value = $null
    foreach ($l in [System.IO.File]::ReadAllLines($file, [System.Text.Encoding]::UTF8)) {
        if ($l -match "^$Key=(.*)$") { $value = $Matches[1].Trim().Trim('"') }
    }
    return $value
}

function Set-EnvValue([string]$Key, [string]$Value) {
    $file = Join-Path $script:Dir '.env'
    $text = [System.IO.File]::ReadAllText($file, [System.Text.Encoding]::UTF8)
    $nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lines = [System.Collections.Generic.List[string]]::new()
    $found = $false
    foreach ($l in ($text -split "`r?`n")) {
        if ($l -match "^$Key=") {
            if (-not $found) { $lines.Add("$Key=$Value") }
            $found = $true
        }
        else { $lines.Add($l) }
    }
    if (-not $found) {
        while ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -eq '') { $lines.RemoveAt($lines.Count - 1) }
        $lines.Add("$Key=$Value")
        $lines.Add('')
    }
    # UTF-8 不加 BOM:加了 BOM,docker compose 會讀不到第一個變數
    [System.IO.File]::WriteAllText($file, ($lines -join $nl), (New-Object System.Text.UTF8Encoding $false))
}

# ── 升級紀錄(安裝目錄的 .upgrade 資料夾)─────────────────────
# next = 進行中的升級;last = 上一次完成的升級(退回用)
function Get-SlotDir([string]$Slot) { return (Join-Path (Join-Path $script:Dir '.upgrade') $Slot) }

function Read-Slot([string]$Slot) {
    $f = Join-Path (Get-SlotDir $Slot) 'state.json'
    if (-not (Test-Path $f)) { return $null }
    try { return ([System.IO.File]::ReadAllText($f, [System.Text.Encoding]::UTF8) | ConvertFrom-Json) }
    catch { return $null }
}

function Write-Slot([string]$Slot, $State) {
    $f = Join-Path (Get-SlotDir $Slot) 'state.json'
    [System.IO.File]::WriteAllText($f, ($State | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
}

function Remove-Slot([string]$Slot) {
    $d = Get-SlotDir $Slot
    if (Test-Path $d) { Remove-Item -LiteralPath $d -Recurse -Force }
}

function Move-NextToLast {
    Remove-Slot 'last'
    Rename-Item -LiteralPath (Get-SlotDir 'next') -NewName 'last'
}

# ── 系統狀態 ─────────────────────────────────────────────────
function Test-DockerReady {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Stop-WithHelp '找不到 Docker。' @('本系統以 Docker 執行,請確認 Docker Desktop 已安裝。')
    }
    if (-not (Invoke-Native docker @('info')).Ok) {
        Stop-WithHelp 'Docker 已安裝,但引擎沒有在執行。' @(
            '請從「開始」功能表開啟 Docker Desktop,等工作列的鯨魚圖示不再轉動,'
            '再重新執行升級程式。'
        )
    }
    if (-not (Invoke-Native docker @('compose', 'version')).Ok) {
        Stop-WithHelp '這個 Docker 沒有 Compose 外掛。' @('請升級 Docker Desktop 到近期版本。')
    }
}

function Test-InstallDir {
    if (-not $script:Dir -or -not (Test-Path (Join-Path $script:Dir 'docker-compose.yml')) -or
        -not (Test-Path (Join-Path $script:Dir '.env'))) {
        Stop-WithHelp "這個資料夾不是排課系統的安裝目錄:$script:Dir" @(
            '升級程式要放在 docker-compose.yml 與 .env 所在的資料夾(安裝時預設是 使用者資料夾\scheduling)。'
            '也可以用 -Path 指定,例如:.\upgrade.ps1 -Path D:\scheduling'
        )
    }
    if ((Test-Path (Join-Path $script:Dir 'backend')) -or (Test-Path (Join-Path $script:Dir '.git'))) {
        Stop-WithHelp '這是從原始碼建置的部署,升級程式不適用。' @(
            '請在這個資料夾執行 git pull,再 docker compose up -d --build(見升級指南的方式 B)。'
        )
    }
}

function Get-RunningServices {
    $r = Invoke-Compose @('ps', '--status', 'running', '--services')
    if (-not $r.Ok) { return @() }
    return @($r.Output -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}

function Get-RunningVersion {
    $r = Invoke-Compose @('exec', '-T', 'api', 'printenv', 'APP_VERSION')
    if (-not $r.Ok) { return $null }
    return (Get-LastLine $r.Output)
}

# 資料表結構的版本(alembic)。升級前後不同 = 這次升級改了資料表,退回時要還原備份
function Get-SchemaRevision {
    $u = Invoke-Compose @('exec', '-T', 'postgres', 'printenv', 'POSTGRES_USER')
    $d = Invoke-Compose @('exec', '-T', 'postgres', 'printenv', 'POSTGRES_DB')
    if (-not $u.Ok -or -not $d.Ok) { return $null }
    $r = Invoke-Compose @('exec', '-T', 'postgres', 'psql', '-U', (Get-LastLine $u.Output),
        '-d', (Get-LastLine $d.Output), '-tAc', 'select version_num from alembic_version')
    if (-not $r.Ok) { return $null }
    $rev = Get-LastLine $r.Output
    if ($rev -notmatch '^[A-Za-z0-9_]+$') { return $null }
    return $rev
}

function ConvertTo-Ver([string]$Tag) { return [version]($Tag.Substring(1)) }

function Get-LatestVersion {
    try {
        $rel = Invoke-RestMethod -Uri $ReleaseApi -UseBasicParsing -TimeoutSec 20
        $tag = [string]$rel.tag_name
        if ($tag -match $VersionPattern) { return $tag }
    }
    catch { }
    return $null
}

function Show-Failure {
    Write-Host ''
    $null = Invoke-ComposeLive @('ps')
    Write-Host ''
    Write-Note 'api 最後幾行紀錄:'
    $null = Invoke-ComposeLive @('logs', '--tail', '30', 'api')
}

function Wait-Version([string]$Expected) {
    Write-Step "啟動 $Expected(資料表有變更時會稍久,最多等 10 分鐘)…"
    $ok = Invoke-ComposeLive @('up', '-d', '--wait', '--wait-timeout', '600')
    if (-not $ok) { return $false }
    $now = Get-RunningVersion
    if ($now -ne $Expected) {
        Write-Attn "系統回報的版本是「$now」,不是 $Expected。"
        return $false
    }
    return $true
}

# ── 桌面捷徑 ─────────────────────────────────────────────────
function New-DesktopShortcut {
    try {
        $desktop = [Environment]::GetFolderPath('Desktop')
        if (-not $desktop) { return }
        $project = Get-EnvValue 'COMPOSE_PROJECT_NAME'
        $name = if ($project -and $project -ne 'scheduling') { "升級排課系統($project).lnk" } else { '升級排課系統.lnk' }
        $lnk = Join-Path $desktop $name
        $self = Join-Path $script:Dir 'upgrade.ps1'
        if (-not (Test-Path $self)) { return }
        $shell = New-Object -ComObject WScript.Shell
        $s = $shell.CreateShortcut($lnk)
        $s.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$self`" -Pause"
        $s.WorkingDirectory = $script:Dir
        $s.Description = '排課與調代課系統:升級或退回上一版'
        $s.Save()
        return $lnk
    }
    catch { return $null }
}

# 升級完成後,把升級程式本身也換成新版(下次升級用新版的程式)
function Update-Self([string]$Tag) {
    $self = Join-Path $script:Dir 'upgrade.ps1'
    $tmp = Join-Path (Get-SlotDir 'last') 'upgrade.ps1.new'
    try {
        Invoke-WebRequest -Uri "$RawRoot/$Tag/upgrade.ps1" -OutFile $tmp -UseBasicParsing
        $head = [System.IO.File]::ReadAllText($tmp, [System.Text.Encoding]::UTF8)
        if ($head.Contains('排課與調代課系統 — Windows 升級程式')) {
            Copy-Item -LiteralPath $tmp -Destination $self -Force
        }
    }
    catch { }
    finally { if (Test-Path $tmp) { Remove-Item -LiteralPath $tmp -Force } }
}

# ══ 退回 ═════════════════════════════════════════════════════
# Slot = 'last'(使用者事後選退回)或 'next'(升級失敗或上次中斷)
function Invoke-Rollback([string]$Slot, [switch]$AfterFailure) {
    $state = Read-Slot $Slot
    $dir = Get-SlotDir $Slot
    if ($null -eq $state -or -not (Test-Path (Join-Path $dir 'env')) -or
        -not (Test-Path (Join-Path $dir 'docker-compose.yml'))) {
        Stop-WithHelp '找不到上一次升級的紀錄,無法自動退回。' @(
            '這台主機可能是手動升級的。請照升級指南的「退回舊版」步驟處理:'
            $GuideUrl
        )
    }
    if ([string]$state.from -notmatch $VersionPattern -or [string]$state.backup -notmatch $BackupPattern) {
        Stop-WithHelp '升級紀錄的內容不正確,無法自動退回。' @("請照升級指南的「退回舊版」步驟處理:$GuideUrl")
    }

    if (-not $AfterFailure -and $Slot -eq 'last') {
        $now = Get-RunningVersion
        if ($now -and $now -ne $state.to) {
            Stop-WithHelp "目前執行的是 $now,不是上一次升級到的 $($state.to)。" @(
                '升級之後又換過版本(可能手動升級過),這份紀錄已經不適用,為了安全不自動退回。'
                "請照升級指南的「退回舊版」步驟處理:$GuideUrl"
            )
        }
    }

    $nowRev = Get-SchemaRevision
    $restore = ($null -eq $nowRev) -or ($nowRev -ne $state.revision)

    Write-Head "退回 $($state.from)"
    if ($restore) {
        Write-Attn "這次升級改了資料表,退回時要用升級前的備份還原資料庫。"
        Write-Note "備份:$($state.backup)(建立於 $($state.at))"
        if (-not $AfterFailure) {
            Write-Host ''
            Write-Attn "資料會回到 $($state.at) 的狀態;這之後登記的請假、調代課等資料都會不見。"
            Write-Note '還原前會先把目前的資料另外備份一份(在「系統管理 → 資料備份與還原」標示「還原前保護」)。'
            if (-not $Yes) {
                $a = Read-Host '  確定要退回嗎?(輸入「確定」繼續,其他任意鍵取消)'
                if ($a -ne '確定') { Write-Host ''; Write-Host '  已取消,系統沒有任何變動。' -ForegroundColor Yellow; Exit-Tool 0 }
            }
        }
    }
    else {
        Write-Note '這次升級沒有改資料表,只換回舊版程式,資料全部保留。'
        if (-not $AfterFailure -and -not (Confirm-Choice "確定要退回 $($state.from) 嗎?")) {
            Write-Host '  已取消,系統沒有任何變動。' -ForegroundColor Yellow; Exit-Tool 0
        }
    }

    Write-Step '停止系統…'
    $null = Invoke-Compose (@('stop') + $AppServices)

    if ($restore) {
        Write-Step "還原資料庫(先把目前的資料另外備份一份)…"
        $r = Invoke-Compose @('run', '--rm', '--no-deps', '-T', '--entrypoint', 'python', 'worker-ops',
            '-c', $RestoreCode, [string]$state.backup, 'presafe')
        if (-not $r.Ok) {
            Write-Host $r.Output
            Stop-WithHelp '資料庫還原失敗,設定沒有改動。' @(
                '系統目前是停止的。要先恢復使用,請在這個資料夾執行:docker compose up -d'
                "也可以到「系統管理 → 資料備份與還原」選 $($state.backup) 按「還原」,"
                "再照升級指南把 IMAGE_TAG 改回 $($state.from)。"
            )
        }
        $presafe = ($r.Output -split "`r?`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ -match $BackupPattern } | Select-Object -First 1)
        Write-Ok '資料庫已還原'
        if ($presafe) { Write-Note "還原前的資料備份為 $presafe" }
    }

    Write-Step '換回升級前的設定檔…'
    Copy-Item -LiteralPath (Join-Path $dir 'docker-compose.yml') -Destination (Join-Path $script:Dir 'docker-compose.yml') -Force
    Copy-Item -LiteralPath (Join-Path $dir 'env') -Destination (Join-Path $script:Dir '.env') -Force
    # 釘在明確的版本:原本是 latest 的話,不釘住會又拉到新版
    Set-EnvValue 'IMAGE_TAG' ([string]$state.from)

    Write-Step "下載 $($state.from) 的映像…"
    if (-not (Invoke-ComposeLive @('pull', '--quiet'))) {
        Write-Attn '映像下載失敗,改用這台主機上已有的映像。'
    }
    if (-not (Wait-Version ([string]$state.from))) {
        Show-Failure
        Stop-WithHelp "$($state.from) 沒有正常啟動。" @(
            '設定已換回升級前的樣子。請把上面的訊息截圖,到 LINE 社群或 GitHub Issues 詢問。'
        )
    }
    Remove-Slot $Slot
    Write-Head "已退回 $($state.from)"
    Write-Note ".env 的 IMAGE_TAG 已設為 $($state.from)。"
    if ($restore) { Write-Note '資料已還原,所有人要重新登入。' }
    Exit-Tool 0
}

# ══ 升級 ═════════════════════════════════════════════════════
function Invoke-Upgrade([string]$From, [string]$Target) {
    $slot = Get-SlotDir 'next'
    Remove-Slot 'next'
    $null = New-Item -ItemType Directory -Path $slot -Force

    Write-Head "[1/5] 升級前備份"
    $r = Invoke-Compose @('exec', '-T', 'worker-ops', 'python', '-c', $BackupCode, 'preupgrade')
    $backup = Get-LastLine $r.Output
    if (-not $r.Ok -or $backup -notmatch $BackupPattern) {
        Remove-Slot 'next'
        Write-Host $r.Output
        Stop-WithHelp '備份失敗,沒有升級。' @('常見原因:硬碟空間不足。系統沒有任何變動。')
    }
    Write-Ok "已備份:$backup"

    Write-Head '[2/5] 保存目前的設定'
    Copy-Item -LiteralPath (Join-Path $script:Dir 'docker-compose.yml') -Destination (Join-Path $slot 'docker-compose.yml')
    Copy-Item -LiteralPath (Join-Path $script:Dir '.env') -Destination (Join-Path $slot 'env')
    $revision = Get-SchemaRevision
    Write-Slot 'next' ([ordered]@{
        from = $From; to = $Target; tag = (Get-EnvValue 'IMAGE_TAG')
        revision = $revision; backup = $backup; at = (Get-Date -Format 'yyyy-MM-dd HH:mm')
    })
    Write-Ok "已保存在 $slot"

    Write-Head "[3/5] 下載 $Target 的設定檔"
    $newCompose = Join-Path $slot 'docker-compose.yml.new'
    try { Invoke-WebRequest -Uri "$RawRoot/$Target/docker-compose.yml" -OutFile $newCompose -UseBasicParsing }
    catch {
        Remove-Slot 'next'
        Stop-WithHelp '下載 docker-compose.yml 失敗,沒有升級。' @(
            "錯誤:$($_.Exception.Message)"
            '請確認這台主機能連上 GitHub。系統沒有任何變動。'
        )
    }
    $content = [System.IO.File]::ReadAllText($newCompose, [System.Text.Encoding]::UTF8)
    if (-not $content.Contains('course_scheduling_system-api') -or -not $content.Contains('services:')) {
        Remove-Slot 'next'
        Stop-WithHelp '下載的 docker-compose.yml 內容不正確,沒有升級。' @('系統沒有任何變動。')
    }
    Move-Item -LiteralPath $newCompose -Destination (Join-Path $script:Dir 'docker-compose.yml') -Force
    Set-EnvValue 'IMAGE_TAG' $Target
    Write-Ok "docker-compose.yml 已更新,.env 的 IMAGE_TAG 改為 $Target"

    Write-Head "[4/5] 下載 $Target 的映像(視網路速度約需數分鐘)"
    if (-not (Invoke-ComposeLive @('pull'))) {
        Copy-Item -LiteralPath (Join-Path $slot 'docker-compose.yml') -Destination (Join-Path $script:Dir 'docker-compose.yml') -Force
        Copy-Item -LiteralPath (Join-Path $slot 'env') -Destination (Join-Path $script:Dir '.env') -Force
        Remove-Slot 'next'
        Stop-WithHelp '映像下載失敗,設定已改回原樣,系統照舊運作。' @(
            '常見原因:網路不通,或學校防火牆擋住 ghcr.io。稍後再試一次即可。'
        )
    }
    Write-Ok '映像下載完成'

    Write-Head "[5/5] 啟動 $Target"
    if (-not (Wait-Version $Target)) {
        Show-Failure
        Write-Host ''
        Write-Attn "$Target 沒有正常啟動。"
        if (Confirm-Choice "要退回原本的 $From 嗎?(建議)") {
            Invoke-Rollback 'next' -AfterFailure
        }
        Move-NextToLast
        Stop-WithHelp "沒有退回。系統停在 $Target,可能無法正常使用。" @(
            '之後要退回,再執行一次升級程式選「退回上一版」即可。'
            '請把上面的訊息截圖,到 LINE 社群或 GitHub Issues 詢問。'
        )
    }

    Move-NextToLast
    Update-Self $Target
    Write-Head "已升級到 $Target"
    Write-Note "升級前的備份:$backup(在「系統管理 → 資料備份與還原」)"
    Write-Note "有問題要退回 ${From}:再執行一次升級程式,選「退回上一版」。"
    Write-Note "改了什麼:https://github.com/$Repo/releases/tag/$Target"
    Exit-Tool 0
}

# ══ 主流程 ═══════════════════════════════════════════════════
# 注意:PowerShell 5.1 以 -File 執行時,param 預設值裡的 $PSScriptRoot 是空的,所以在這裡才決定
if (-not $Path) { $Path = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path } }
$script:Dir = (Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue).Path

Write-Host ''
Write-Host '  排課與調代課系統 · 升級程式' -ForegroundColor Cyan
Write-Host '  ─────────────────────────────' -ForegroundColor DarkGray

Test-InstallDir
if ($ShortcutOnly) {
    $lnk = New-DesktopShortcut
    if ($lnk) { Write-Ok "已在桌面建立捷徑:$lnk" }
    exit 0
}

Test-DockerReady
Set-Location -LiteralPath $script:Dir
$lnk = New-DesktopShortcut

# 上一次升級中途被打斷(關機、關掉視窗)
if ($null -ne (Read-Slot 'next')) {
    $pending = Read-Slot 'next'
    Write-Attn "上一次升級($($pending.from) → $($pending.to))沒有完成。"
    $now = Get-RunningVersion
    if ($now -eq $pending.to) {
        Write-Note "系統已經是 $($pending.to),當作升級完成。"
        Move-NextToLast
    }
    elseif (Confirm-Choice "要退回升級前的 $($pending.from) 嗎?(建議)") {
        Invoke-Rollback 'next' -AfterFailure
    }
    else {
        Exit-Tool 1
    }
}

if ($Rollback) { Invoke-Rollback 'last' }

$running = Get-RunningServices
foreach ($svc in @('api', 'worker-ops', 'postgres')) {
    if ($running -notcontains $svc) {
        Stop-WithHelp "系統沒有完整在執行(缺少 $svc),先不升級。" @(
            "請在 $script:Dir 執行 docker compose up -d,確認系統能正常使用後再升級。"
        )
    }
}

$current = Get-RunningVersion
if ($current -notmatch $VersionPattern) {
    Stop-WithHelp "讀不到正式的版本號(目前:「$current」)。" @(
        '升級程式只適用官方發布的版本(例如 v1.7.10)。'
    )
}
if ((ConvertTo-Ver $current) -lt $MinVersion) {
    Stop-WithHelp "目前是 $current,要先手動升級。" @(
        'v1.4.x 以前要先升到 v1.6.1,再升到新版。請照升級指南操作:'
        $GuideUrl
    )
}

$target = $Version
if ($target) {
    if ($target -notmatch $VersionPattern) {
        Stop-WithHelp "版本號格式不對:$target" @('請寫成 v1.8.1 這種格式。')
    }
}
else {
    Write-Step '查詢最新版本…'
    $target = Get-LatestVersion
}

$last = Read-Slot 'last'
$canRollback = ($null -ne $last) -and ($last.to -eq $current)

Write-Host ''
Write-Host "  目前版本:$current" -ForegroundColor White
$label = if ($Version) { '指定版本' } else { '最新版本' }
if ($target) { Write-Host "  ${label}:$target" -ForegroundColor White }
else { Write-Attn '無法連線到 GitHub 查詢最新版本。' }
if ($lnk) { Write-Note "桌面捷徑:$lnk" }

$newer = $target -and ((ConvertTo-Ver $target) -gt (ConvertTo-Ver $current))
if ($newer -and (ConvertTo-Ver $target) -lt $MinTarget) {
    Stop-WithHelp "升級程式只能升級到 v$MinTarget 以後的版本。" @(
        "要升級到 $target,請照升級指南手動升級:$GuideUrl"
    )
}
if (-not $newer -and -not $canRollback) {
    Write-Host ''
    if ($target) { Write-Ok '已經是最新版本,不需要升級。' }
    Exit-Tool 0
}

Write-Host ''
if ($newer) { Write-Host "  1. 升級到 $target" -ForegroundColor White }
if ($canRollback) { Write-Host "  2. 退回上一版 $($last.from)" -ForegroundColor White }
Write-Host '  0. 離開' -ForegroundColor White
$choice = if ($Yes) { if ($newer) { '1' } else { '0' } } else { Read-Host '  請選擇' }

if ($choice -eq '1' -and $newer) {
    Write-Note "這個版本改了什麼:https://github.com/$Repo/releases/tag/$target"
    Write-Note '升級時系統會暫停幾分鐘,請先確認沒有人正在排課或匯出。'
    if (-not (Confirm-Choice "確定要從 $current 升級到 $target 嗎?")) { Exit-Tool 0 }
    Invoke-Upgrade $current $target
}
elseif ($choice -eq '2' -and $canRollback) {
    Invoke-Rollback 'last'
}
Exit-Tool 0
