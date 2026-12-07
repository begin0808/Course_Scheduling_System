import { expect, test } from '@playwright/test'
import { iso } from '../dates'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 08:停課日(v1.4.19)與停課空出來的老師(v1.7.9)。
// 請用 scripts/video/build_video.py suspensions 執行。
// 起點是錄完 02~06 的示範站(有已發布課表)。示範 703 班在「下下週二」整天校外教學:
// 離 04、05 的請假日夠遠,畫面不會跳出「已安排的請假」。錄完會留下這筆停課;要重錄先在頁面上刪掉。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const CLASS = '703'

test.use({ baseURL: BASE })

/** 下下週的星期幾(1=週一) */
function weekAfterNext(weekday: number): string {
  const d = new Date()
  d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7) + 7 + weekday - 1)
  return iso(d)
}

test('錄影:停課日', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('suspensions')
  const day = weekAfterNext(2)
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

  const modal = page.getByTestId('susp-modal')
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.menu('調代課', '停課日')
    await expect(page.getByTestId('susp-table')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('susp-row'), '示範站已有停課:請先在頁面上刪掉').toHaveCount(0)
    await d.click(page.getByTestId('susp-new'))
    await expect(modal).toBeVisible()
  })
  await d.seg('dates', async () => {
    const inputs = page.getByTestId('susp-range').locator('input')
    for (const i of [0, 1]) {
      await d.click(inputs.nth(i))
      await inputs.nth(i).press('Control+A')
      await inputs.nth(i).pressSequentially(day, { delay: 70 })
      await inputs.nth(i).press('Enter')
    }
    await page.waitForTimeout(400)
  })
  await d.seg('target', async () => {
    await d.click(page.getByTestId('susp-classes'))
    await page.waitForTimeout(400)
    await d.point(modal.locator('[data-testid^="susp-grade-"]').first(), 1200)
    await d.click(modal.getByRole('checkbox', { name: CLASS }))
  })
  await d.seg('span', async () => {
    await d.click(page.getByTestId('susp-periods'))
    await page.waitForTimeout(400)
    await d.point(page.getByTestId('susp-from'), 1200)
    await d.click(page.getByTestId('susp-all-day'))
  })
  const row = page.getByTestId('susp-row').first()
  await d.seg('save', async () => {
    await d.type(page.getByTestId('susp-reason').locator('input'), '校外教學')
    await d.click(page.getByTestId('susp-save'))
    await expect(row).toBeVisible({ timeout: 20_000 })
    const conflicts = page.getByTestId('susp-conflicts')
    if (await conflicts.isVisible()) {
      await d.point(conflicts, 1500)
      await d.click(conflicts.getByRole('button', { name: '知道了' }))
    }
  })
  await d.seg('effect', async () => {
    await d.point(row, 2500)
  })
  const freed = page.getByTestId('freed-modal')
  await d.seg('freed', async () => {
    await d.click(row.getByTestId('susp-freed'))
    await expect(freed.getByTestId('freed-slots')).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(600)
    await d.point(freed.getByTestId('freed-slots'), 2000)
  })
  await d.seg('freed-teacher', async () => {
    await d.click(freed.getByTestId('freed-by-teacher'))
    await expect(freed.getByTestId('freed-teachers')).toBeVisible({ timeout: 20_000 })
    await d.point(freed.getByTestId('freed-teachers'), 1800)
    await d.point(freed.getByTestId('freed-export'), 1200)
  })
  await d.seg('outro', async () => {
    await page.keyboard.press('Escape')
    await d.card('停課日', '下一支影片:09 上課日對調')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
