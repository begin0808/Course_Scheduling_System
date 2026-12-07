import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 10:三角調課(v1.4.20、v1.4.21 指定老師)。
// 請用 scripts/video/build_video.py triangle-swap 執行。
// 起點是錄完 05(調課)的示範站:王大明請公假那天,第一節已調課、第二節還待處理,這支就處理第二節。
// 重錄前要在頁面上把第二節的三角調課「撤回」。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const TEACHER = '王大明'

test.use({ baseURL: BASE })

test('錄影:三角調課', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('triangle-swap')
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

  const card = page.getByTestId('sub-leave').filter({ hasText: TEACHER }).first()
  const panel = page.getByTestId('sub-swap-panel')
  const options = panel.getByTestId('sub-tri-option')
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.menu('調代課', '調代課處理')
    await expect(card.getByTestId('sub-handle').first(), `${TEACHER} 沒有待處理的節次:錄過了要先撤回`)
      .toBeVisible({ timeout: 20_000 })
    await d.click(card.getByTestId('sub-handle').first())
    await d.click(page.getByTestId('sub-swap'))
    await expect(panel).toBeVisible({ timeout: 20_000 })
    await d.click(panel.getByTestId('sub-swap-mode-triangle'))
    await expect(options.first()).toBeVisible({ timeout: 20_000 })
  })
  await d.seg('explain', async () => {
    await d.point(panel.locator('.swap-intro'), 3000)
  })
  await d.seg('options', async () => {
    await d.point(options.first(), 2000)
    await d.point(panel.getByTestId('sub-swap-weeks'), 1000)
    await d.point(panel.getByTestId('sub-swap-start'), 1000)
  })
  await d.seg('specify', async () => {
    // 指定第一組裡「來上這一節」的老師,選完一定還有組合可以點
    const first = (await options.first().textContent()) ?? ''
    const partner = first.match(/①\s*(\S+?)\s*來上這一節/)?.[1] ?? ''
    expect(partner, `看不懂組合的文字:${first}`).toBeTruthy()
    await d.pick(panel.getByTestId('sub-tri-teacher'), partner)
    await expect(options.first()).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(600)
    await d.point(options.first(), 1500)
  })
  await d.seg('pick', async () => {
    await d.click(options.first())
    await expect(card.getByTestId('sub-print-slip').last()).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(600)
    await d.point(card.locator('text=三角調課').first(), 1500)
  })
  await d.seg('print', async () => {
    await d.click(card.getByTestId('sub-print-slip').last())
    await expect(page.getByTestId('slip-teacher')).toHaveCount(3, { timeout: 20_000 })
    await page.waitForTimeout(3500)
    await page.getByTestId('slip-class').first()
      .evaluate((e) => e.scrollIntoView({ block: 'start', behavior: 'smooth' }))
    await page.waitForTimeout(2500)
  })
  await d.seg('outro', async () => {
    await d.card('三角調課', '下一支影片:11 寒暑假輔導學期')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
