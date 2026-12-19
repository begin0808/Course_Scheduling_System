import { expect, test } from '@playwright/test'
import { Director, loadScript } from './director'

// 操作示範影片 01:安裝。請用 scripts/video/build_video.py install 執行。
// 安裝程式在主機的 PowerShell 裡跑,系統畫面錄不到,所以用終端機示意畫面呈現;
// 內容取自實際執行 install.ps1 的輸出(版本號、目錄、IP 換成一般學校會看到的樣子)。
// 最後一段開示範站的登入頁(任何示範站都可以,不會登入)。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const TITLE = 'Windows PowerShell(示意)'

test.use({ baseURL: BASE })

// 指令要和安裝說明的「步驟 B」一模一樣(直接執行 .\install.ps1 會被 Windows 的執行原則擋下)
const INSTALL_DOC = 'https://begin0808.github.io/Course_Scheduling_System/deploy/install.html'
const DOWNLOAD = [
  'PS> Invoke-WebRequest https://raw.githubusercontent.com/begin0808/Course_Scheduling_System/main/install.ps1 -OutFile "$HOME\\Downloads\\install.ps1"',
]
const RUN = [
  'PS> powershell -ExecutionPolicy Bypass -File "$HOME\\Downloads\\install.ps1"',
]
const QUESTIONS = [
  '',
  '  排課與調代課系統 · 安裝程式',
  '  ─────────────────────────────',
  '  資料全部留在這台主機,不會上傳到任何地方。',
  '',
  '  [1/5] 檢查 Docker',
  '  ✓ Docker 引擎執行中',
  '  ✓ Docker Compose 可用',
  '  [2/5] 準備安裝目錄',
  '  ✓ 已建立 C:\\Users\\組長\\scheduling',
  '  [3/5] 取得設定檔',
  '  ✓ 已下載 docker-compose.yml 與 .env.example',
  '  ✓ 已下載升級程式 upgrade.ps1',
  '',
  '  請回答三個問題(直接按 Enter 即採用預設值):',
]
// 三個問題分開放,跟著旁白一題一題出現
const ASK_SCHOOL = [
  '  學校名稱(顯示在介面與課表上) [示範學校]: ⏎ 示範國中',
]
const ASK_PASSWORD = [
  '    管理員帳號固定為 admin,首次登入後系統會要求你再改一次密碼。',
  '  管理員密碼(輸入時不會顯示): ⏎ ********',
  '  再輸入一次確認: ⏎ ********',
]
const ASK_PORT = [
  '  對外連接埠 [80]: ⏎ ',
  '  ✓ 已寫入 C:\\Users\\組長\\scheduling\\.env(含自動產生的 SECRET_KEY 與資料庫密碼)',
  '    這個檔案含有密碼,請勿上傳到雲端硬碟或 GitHub。',
]
const START = [
  '',
  '  [4/5] 下載映像並啟動(首次約需數分鐘)',
  '  → 下載官方映像…',
  '  → 啟動六個容器…',
  '  → 確認系統回應…',
  '  ✓ 系統已就緒',
  '  ✓ 已在桌面建立捷徑:升級排課系統',
]
const DONE = [
  '',
  '  [5/5] 安裝完成',
  '',
  '  在這台主機上開:',
  '    http://localhost',
  '  校內其他電腦開:',
  '    http://192.168.1.10',
  '    (若連不到,多半是這台主機的 Windows 防火牆擋住,需放行該埠號)',
  '',
  '  帳號 admin,密碼是你剛才設定的那組;登入後會要求改一次密碼,',
  '  接著進入「設定精靈」,照畫面五個步驟建立學期、教師、班級、科目。',
  '',
  '    升級到新版:點兩下桌面的「升級排課系統」(升級前會先備份,失敗可以退回)',
]

test('錄影:安裝', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('install')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await d.seg('prepare', async () => {
    await d.card('安裝前的準備', '一台主機(2 核、4GB 記憶體以上)+ Docker Desktop')
  })
  await d.seg('copy', async () => {
    await page.goto(INSTALL_DOC)
    await page.waitForLoadState('networkidle')
    const code = page.locator('pre', { hasText: 'install.ps1' })
    await expect(code.nth(1)).toContainText('-ExecutionPolicy Bypass')
    await page.locator('h3', { hasText: '步驟 B' }).evaluate((el) => {
      window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 90 })
    })
    await d.at(6.2)
    await d.point(code.nth(0), 1200)
    await d.point(code.nth(1), 1200)
  })
  await d.seg('download', async () => {
    await d.card('打開 PowerShell', '「開始」功能表 → 搜尋 PowerShell')
    await d.at(2.8)
    await d.terminal(TITLE, [])
    await d.at(4.9)
    await d.terminal(TITLE, DOWNLOAD, { append: true, paste: true })
  })
  await d.seg('run', async () => {
    await d.terminal(TITLE, RUN, { append: true, paste: true })
  })
  await d.seg('questions', async () => {
    await d.terminal(TITLE, QUESTIONS, { append: true })
    await d.at(4.7)
    await d.terminal(TITLE, ASK_SCHOOL, { append: true })
    await d.at(7.6)
    await d.terminal(TITLE, ASK_PASSWORD, { append: true })
    await d.at(14.9)
    await d.terminal(TITLE, ASK_PORT, { append: true })
  })
  await d.seg('start', async () => {
    await d.terminal(TITLE, START, { append: true })
  })
  await d.seg('done', async () => {
    await d.terminal(TITLE, DONE, { append: true })
  })
  await d.seg('browser', async () => {
    await page.goto('/login')
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(800)
    await d.type(page.getByPlaceholder('請輸入帳號'), 'admin')
    await d.point(page.getByPlaceholder('請輸入密碼'), 1500)
  })
  await d.seg('outro', async () => {
    await d.card('安裝完成', '下一支影片:02 第一次設定')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
