import { expect, test } from '@playwright/test'
import { iso } from '../dates'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 09:上課日對調(v1.7.10)。請用 scripts/video/build_video.py day-swaps 執行。
// 起點是錄完 02~06 的示範站(有已發布課表)。示範「下下週」的週三與週五全校整天對調:
// 先只勾 701 按「先檢查」,列出同一節要上兩班的老師;改成全校再檢查就沒問題。
// 錄完會留下這筆對調;要重錄先在頁面上刪掉。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }

test.use({ baseURL: BASE })

/** 下下週的星期幾(1=週一) */
function weekAfterNext(weekday: number): string {
  const d = new Date()
  d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7) + 7 + weekday - 1)
  return iso(d)
}

test('錄影:上課日對調', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('day-swaps')
  const wed = weekAfterNext(3)
  const fri = weekAfterNext(5)
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  const pickDate = async (testid: string, day: string) => {
    const input = page.getByTestId(testid).locator('input')
    await d.click(input)
    await input.press('Control+A')
    await input.pressSequentially(day, { delay: 70 })
    await input.press('Enter')
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  const modal = page.getByTestId('dswap-modal')
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.menu('調代課', '上課日對調')
    await expect(page.getByTestId('dswap-table')).toBeVisible({ timeout: 20_000 })
    await expect(page.getByTestId('dswap-row'), '示範站已有對調:請先在頁面上刪掉').toHaveCount(0)
    await d.click(page.getByTestId('dswap-new'))
    await expect(modal).toBeVisible()
  })
  await d.seg('dates', async () => {
    await pickDate('dswap-a', wed)
    await pickDate('dswap-b', fri)
    await page.waitForTimeout(400)
  })
  await d.seg('part', async () => {
    await d.point(page.getByTestId('dswap-all-day'), 800)
    await d.point(page.getByTestId('dswap-morning'), 800)
    await d.point(page.getByTestId('dswap-afternoon'), 800)
  })
  await d.seg('classes', async () => {
    await d.click(page.getByTestId('dswap-classes'))
    await page.waitForTimeout(400)
    await d.click(modal.getByRole('checkbox', { name: '701' }))
    await d.click(page.getByTestId('dswap-check'))
  })
  await d.seg('problems', async () => {
    const problems = page.getByTestId('dswap-problems')
    await expect(problems, '只換 701 沒有檢查出問題:講稿要改').toBeVisible({ timeout: 20_000 })
    await problems.evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'smooth' }))
    await page.waitForTimeout(600)
    await d.point(problems, 2500)
  })
  await d.seg('school', async () => {
    await d.click(page.getByTestId('dswap-school'))
    await d.click(page.getByTestId('dswap-check'))
    await expect(page.getByTestId('dswap-check-ok')).toBeVisible({ timeout: 20_000 })
    await d.point(page.getByTestId('dswap-check-ok'), 1200)
  })
  await d.seg('save', async () => {
    await d.type(page.getByTestId('dswap-reason').locator('input'), '運動會')
    await d.click(page.getByTestId('dswap-save'))
    await expect(page.getByTestId('dswap-row')).toHaveCount(1, { timeout: 20_000 })
    await expect(modal).toBeHidden()
    await d.point(page.getByTestId('dswap-row'), 1500)
  })
  await d.seg('week', async () => {
    await d.click(page.locator('.n-menu-item-content-header', { hasText: /^課表查詢$/ }).first())
    await page.waitForLoadState('networkidle')
    await expect(page.getByTestId('tq-grid')).toBeVisible({ timeout: 20_000 })
    await d.pick(page.getByTestId('tq-class'), '701')
    const input = page.getByTestId('tq-week').locator('input')
    await d.click(input)
    await input.pressSequentially(wed, { delay: 70 })
    await input.press('Enter')
    // 對調寫在課表上方的說明(「12/23(三) 整天對調:上 12/25(五) 的課」)
    const note = page.locator('.n-tag', { hasText: '整天對調' }).first()
    await expect(note).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(800)
    await d.point(note, 2000)
    await d.point(page.getByTestId('tq-grid'), 2000)
  })
  await d.seg('tip', async () => {
    await d.card('只要一邊換?', '先設好對調,再把放假的那天設成「停課日」')
  })
  await d.seg('outro', async () => {
    await d.card('上課日對調', '下一支影片:10 三角調課')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
