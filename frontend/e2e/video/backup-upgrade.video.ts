import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 07:備份與升級。請用 scripts/video/build_video.py backup-upgrade 執行。
// 任何已登入過的示範站都可以(會真的按一次「立即備份」)。升級的終端機畫面是示意,
// 內容取自升級程式 upgrade.ps1 的實際輸出(v1.8.0 起;版本號、路徑換成一般學校會看到的樣子)。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }

test.use({ baseURL: BASE })

const UPGRADE = [
  '',
  '  排課與調代課系統 · 升級程式',
  '  ─────────────────────────────',
  '',
  '  目前版本:v1.7.10',
  '  最新版本:v1.8.0',
  '    桌面捷徑:C:\\Users\\組長\\Desktop\\升級排課系統.lnk',
  '',
  '  1. 升級到 v1.8.0',
  '  0. 離開',
  '  請選擇: ⏎ 1',
  '    這個版本改了什麼:https://github.com/begin0808/Course_Scheduling_System/releases/tag/v1.8.0',
  '    升級時系統會暫停幾分鐘,請先確認沒有人正在排課或匯出。',
  '  確定要從 v1.7.10 升級到 v1.8.0 嗎?(Y/n) ⏎ Y',
  '',
  '  [1/5] 升級前備份',
  '  ✓ 已備份:backup_20261207_143012_preupgrade.dump',
  '  [2/5] 保存目前的設定',
  '  ✓ 已保存在 C:\\Users\\組長\\scheduling\\.upgrade\\next',
  '  [3/5] 下載 v1.8.0 的設定檔',
  '  ✓ docker-compose.yml 已更新,.env 的 IMAGE_TAG 改為 v1.8.0',
  '  [4/5] 下載 v1.8.0 的映像(視網路速度約需數分鐘)',
  '  ✓ 映像下載完成',
  '  [5/5] 啟動 v1.8.0',
  '',
  '  已升級到 v1.8.0',
  '    升級前的備份:backup_20261207_143012_preupgrade.dump(在「系統管理 → 資料備份與還原」)',
  '    有問題要退回 v1.7.10:再執行一次升級程式,選「退回上一版」。',
]

test('錄影:備份與升級', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('backup-upgrade')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  const card = page.getByTestId('backup-card')
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.click(page.locator('.n-menu-item-content-header', { hasText: /^系統管理$/ }).first())
    await page.waitForLoadState('networkidle')
    await card.evaluate((e) => e.scrollIntoView({ block: 'start', behavior: 'smooth' }))
    await page.waitForTimeout(800)
    await d.point(card.locator('.n-text').first(), 1500)
  })
  await d.seg('backup-now', async () => {
    const before = await card.getByTestId('backup-row').count()
    await d.click(card.getByTestId('backup-now'))
    await expect(card.getByTestId('backup-row')).toHaveCount(before + 1, { timeout: 60_000 })
    await d.point(card.getByTestId('backup-row').first(), 1000)
  })
  await d.seg('download', async () => {
    await d.point(card.getByTestId('backup-row').first().getByRole('button', { name: '下載' }), 1800)
  })
  await d.seg('restore', async () => {
    await d.point(card.getByTestId('backup-restore').first(), 1500)
    await d.point(card.getByTestId('backup-upload'), 1500)
  })
  await d.seg('version', async () => {
    const version = page.getByTestId('version-card')
    await version.evaluate((e) => e.scrollIntoView({ block: 'start', behavior: 'smooth' }))
    await page.waitForTimeout(800)
    await d.point(page.getByTestId('version-current'), 1500)
    const latest = page.getByTestId('version-latest')
    if (await latest.count()) await d.point(latest, 1500)
  })
  await d.seg('upgrade', async () => {
    await d.terminal('升級排課系統(示意)', UPGRADE)
    await page.waitForTimeout(1500)
  })
  await d.seg('after', async () => {
    await d.hideSheet()
    await d.point(page.getByText(/^版本 v/).first(), 2500)
  })
  await d.seg('outro', async () => {
    await d.card('備份與升級', '安裝系統請看:01 安裝')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
