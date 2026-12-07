import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 11:寒暑假輔導學期(v1.4.22)。請用 scripts/video/build_video.py tutoring-semester 執行。
// 起點是錄完 02~06 的示範站。示範學期從下週起算約半年,寒假日期會和它重疊,所以示範「暑期輔導」
// (下一年 7 月),旁白說明寒假一樣。錄完會留下這個輔導學期;要重錄先在頁面上刪掉。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const TERM = '暑期輔導'

test.use({ baseURL: BASE })

test('錄影:寒暑假輔導學期', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('tutoring-semester')
  const year = new Date().getFullYear() + 1
  const start = `${year}-07-05`
  const end = `${year}-07-30`
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  const date = async (testid: string, value: string) => {
    const input = page.getByTestId(testid).locator('input')
    await d.click(input)
    await input.press('Control+A')
    await input.pressSequentially(value, { delay: 70 })
    await input.press('Enter')
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  const modal = page.locator('.n-modal').filter({ hasText: '到新學期' })
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.menu('基礎資料', '學期與節次表')
    await expect(page.getByTestId('copy-semester').first()).toBeVisible({ timeout: 20_000 })
    await expect(page.getByText(TERM), '示範站已有輔導學期:請先在頁面上刪掉').toHaveCount(0)
    await d.click(page.getByTestId('copy-semester').first())
    await expect(modal).toBeVisible()
  })
  await d.seg('term', async () => {
    await d.pick(page.getByTestId('copy-term'), TERM)
    await expect(page.getByTestId('copy-tutoring-hint')).toBeVisible()
    await d.point(modal.locator('.n-switch'), 1200)
  })
  await d.seg('dates', async () => {
    await date('copy-start', start)
    await date('copy-end', end)
    await d.point(page.getByTestId('copy-tutoring-hint'), 1500)
  })
  await d.seg('items', async () => {
    await d.point(modal.locator('.n-checkbox', { hasText: '班級' }), 1500)
  })
  const card = page.locator('.n-card').filter({ hasText: TERM }).first()
  await d.seg('create', async () => {
    await d.click(page.getByTestId('copy-confirm'))
    await expect(card).toBeVisible({ timeout: 30_000 })
    await card.evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'smooth' }))
    await page.waitForTimeout(600)
    await d.point(card.locator('strong').first(), 1500)
  })
  await d.seg('after', async () => {
    await d.point(card, 2500)
  })
  await d.seg('assign', async () => {
    await d.menu('排課作業', '配課管理')
    await d.pick(page.locator('.n-select').first(), TERM)
    await expect(page.getByTestId('teacher-load')).toContainText('教師輔導節數', { timeout: 20_000 })
    await d.point(page.getByTestId('teacher-load'), 2000)
  })
  await d.seg('default', async () => {
    // 不開頁面示範:示範學期從下週才開始,今天不在任何學期內,頁面會選最新的(輔導)學期,和旁白不符
    await d.card('各頁預設選「今天所在的學期」', '先建好輔導學期,也不影響每天的請假與代課')
  })
  await d.seg('outro', async () => {
    await d.card('寒暑假輔導學期', '下一支影片:12 排課工作台手動微調')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
