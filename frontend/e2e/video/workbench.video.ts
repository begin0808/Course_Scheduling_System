import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 12:排課工作台手動微調(年級檢視 v1.7.3、已排的課全部鎖定 v1.7.8)。
// 請用 scripts/video/build_video.py workbench 執行。
// 起點是錄完 02~06 的示範站(七年級 701~703)。會新增一份空白草稿、手動排三堂國文、全部鎖定,
// 再用這份草稿自動排課(產生新草稿,不發布,不影響已發布課表)。重錄可以直接再跑(會再新增一份草稿)。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }

test.use({ baseURL: BASE })

/** 拖曳:假游標從卡片移到格子,再送出拖放事件(HTML5 拖放,滑鼠模擬不到) */
async function drag(d: Director, page: Page, source: Locator, target: Locator) {
  await d.point(source, 500)
  const dt = await page.evaluateHandle(() => new DataTransfer())
  await source.dispatchEvent('dragstart', { dataTransfer: dt })
  await d.point(target, 0)
  await target.dispatchEvent('dragenter', { dataTransfer: dt })
  await target.dispatchEvent('dragover', { dataTransfer: dt })
  await page.waitForTimeout(700) // 讓「所屬班級框起來」看得到
  await target.dispatchEvent('drop', { dataTransfer: dt })
  await source.dispatchEvent('dragend', { dataTransfer: dt }).catch(() => {}) // 放下後卡片可能已離開清單
}

test('錄影:排課工作台手動微調', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('workbench')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  const cell = (cls: string, weekday: number, period: number) =>
    page.getByTestId(`wb-board-${cls}`).locator(`[data-weekday="${weekday}"][data-period="${period}"]`)
  const tray = (cls: string, subject: string) =>
    page.getByTestId(`wb-tray-${subject}`).filter({ hasText: cls }).first()

  // 站上有 11 留下的暑期輔導學期:今天不在任何學期內時,各頁會預設選它,所以每頁都明確選回第 1 學期
  const semester = async () => {
    const sel = page.locator('.n-select').first()
    await expect(sel).toBeVisible({ timeout: 20_000 })
    if (!((await sel.textContent()) ?? '').includes('第 1 學期')) await d.pick(sel, '第 1 學期')
    await page.waitForLoadState('networkidle')
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  let draft = ''
  await d.seg('new-draft', async () => {
    await page.waitForTimeout(500)
    await d.menu('排課作業', '版本與發布')
    await semester()
    const rows = page.locator('[data-testid^="v-row-"]')
    await expect(rows.first()).toBeVisible({ timeout: 20_000 })
    draft = `草稿${String.fromCharCode(65 + (await rows.count()))}`
    await d.click(page.getByTestId('v-new'))
    await expect(page.getByTestId(`v-row-${draft}`)).toBeVisible({ timeout: 20_000 })
    await d.point(page.getByTestId(`v-row-${draft}`), 1200)
    await d.point(page.getByTestId('v-duplicate').first(), 1200)
  })
  await d.seg('open-wb', async () => {
    await d.menu('排課作業', '排課工作台')
    await semester()
    await expect(page.getByTestId('wb-tray')).toBeVisible({ timeout: 20_000 })
    await d.pick(page.locator('.n-select').filter({ hasText: /^草稿/ }).first(), draft)
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(800)
  })
  await d.seg('grade', async () => {
    await d.click(page.getByTestId('wb-mode-grade'))
    await expect(page.getByTestId('wb-board-701')).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(600)
    await d.point(page.getByTestId('wb-boards'), 1500)
  })
  await d.seg('tray', async () => {
    await d.point(page.getByTestId('wb-tray-list'), 1500)
    await d.point(page.getByTestId('wb-tray-search'), 1200)
  })
  await d.seg('drag', async () => {
    await drag(d, page, tray('701', '國文'), cell('701', 1, 2))
    await expect(cell('701', 1, 2)).toContainText('國文', { timeout: 10_000 })
  })
  await d.seg('drag-more', async () => {
    await drag(d, page, tray('702', '國文'), cell('702', 1, 2))
    await expect(cell('702', 1, 2)).toContainText('國文', { timeout: 10_000 })
    await drag(d, page, tray('703', '國文'), cell('703', 1, 3))
    await expect(cell('703', 1, 3)).toContainText('國文', { timeout: 10_000 })
  })
  await d.seg('lock', async () => {
    const card = cell('701', 1, 2).locator('.tg-card')
    await d.click(card)
    await expect(cell('701', 1, 2).locator('.tg-lock')).toBeVisible()
    await d.click(card)
    await expect(cell('701', 1, 2).locator('.tg-lock')).toHaveCount(0)
    await d.click(page.getByTestId('wb-lock-all'))
    await expect(cell('703', 1, 3).locator('.tg-lock')).toBeVisible({ timeout: 10_000 })
    await d.point(page.getByTestId('wb-boards'), 1000)
  })
  await d.seg('auto', async () => {
    await d.menu('排課作業', '自動排課')
    await semester()
    await expect(page.getByTestId('as-source')).toBeVisible({ timeout: 20_000 })
    await d.pick(page.getByTestId('as-source'), draft)
    await page.waitForTimeout(600)
    await expect(page.getByTestId('as-start')).toBeEnabled({ timeout: 20_000 })
    await d.click(page.getByTestId('as-start'))
    await expect(page.getByTestId('as-job')).toBeVisible({ timeout: 20_000 })
  })
  await d.seg('done', async () => {
    const stop = page.getByTestId('as-stop')
    const done = page.getByTestId('as-done')
    for (let i = 0; i < 120 && !(await done.isVisible()); i++) {
      if (i >= 8 && (await stop.isVisible()) && (await stop.isEnabled())) {
        await d.click(stop)
        break
      }
      await page.waitForTimeout(500)
    }
    await expect(done).toBeVisible({ timeout: 120_000 })
    await d.point(done, 2000)
  })
  await d.seg('outro', async () => {
    await d.card('排課工作台', '下一支影片:13 Email 通知設定')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
