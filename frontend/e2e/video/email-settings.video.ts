import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 13:Email 通知設定與寄測試信(v1.5.1 寄測試信、v1.6.0 一律加密)。
// 請用 scripts/video/build_video.py email-settings 執行。任何已登入過的示範站都可以。
// 主機用不存在的示範網址,測試信一定寄不出去,正好示範「寫出可能原因」。錄完設定會留在示範站上。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }

test.use({ baseURL: BASE })

test('錄影:Email 通知設定', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('email-settings')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  const fill = async (target: ReturnType<typeof page.locator>, text: string) => {
    await d.click(target)
    await target.press('Control+A')
    await target.pressSequentially(text, { delay: 60 })
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  const card = page.getByTestId('smtp-card')
  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.click(page.locator('.n-menu-item-content-header', { hasText: /^系統管理$/ }).first())
    await page.waitForLoadState('networkidle')
    await expect(card).toBeVisible({ timeout: 20_000 })
    await card.evaluate((e) => e.scrollIntoView({ block: 'start', behavior: 'smooth' }))
    await page.waitForTimeout(800)
    await d.point(page.getByTestId('smtp-status'), 1500)
  })
  await d.seg('fill', async () => {
    await fill(page.getByTestId('smtp-host').locator('input'), 'smtp.example.edu.tw')
    await d.point(page.getByTestId('smtp-port'), 800)
    await fill(page.getByTestId('smtp-sender').locator('input'), 'noreply@example.edu.tw')
    await fill(card.locator('input[placeholder="(選填)"]').first(), 'noreply@example.edu.tw')
    await fill(card.locator('input[type="password"]').first(), 'demo-password')
    await d.point(page.getByTestId('smtp-encryption'), 1200)
  })
  await d.seg('gmail', async () => {
    // 不用 d.card:它會換掉整個頁面,還沒儲存的設定就不見了
    await d.point(page.getByTestId('smtp-host'), 1500)
    await d.point(page.getByTestId('smtp-port'), 1200)
    await d.point(card.locator('input[type="password"]').first(), 1500)
  })
  await d.seg('save', async () => {
    await d.click(page.getByTestId('smtp-save'))
    await expect(page.getByTestId('smtp-status')).toHaveText('已設定', { timeout: 20_000 })
    await d.point(page.getByTestId('smtp-status'), 1000)
  })
  await d.seg('test', async () => {
    await fill(page.getByTestId('smtp-test-to').locator('input'), 'teacher@example.edu.tw')
    await d.click(page.getByTestId('smtp-test'))
    await expect(page.getByTestId('smtp-test-result')).toBeVisible({ timeout: 60_000 })
  })
  await d.seg('fail', async () => {
    const result = page.getByTestId('smtp-test-result')
    await result.evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'smooth' }))
    await page.waitForTimeout(600)
    await d.point(result, 3000)
  })
  await d.seg('teacher-email', async () => {
    await d.menu('基礎資料', '教師/班級/科目/場地')
    await page.waitForTimeout(1200)
    await d.point(page.locator('.data-table, .n-data-table').first(), 600)
    // 講到「逐筆補上」時打開一位老師的「編輯」,指著 Email 欄(只示範,不存檔)
    await d.at(4.2)
    await d.click(page.getByTestId('teacher-edit').first())
    const email = page.getByTestId('teacher-email')
    await expect(email).toBeVisible({ timeout: 10_000 })
    await d.point(email, 600)
    await d.at(10.5)
    await page.keyboard.press('Escape')
    await expect(email).toBeHidden({ timeout: 10_000 })
  })
  await d.seg('outro', async () => {
    await d.card('Email 通知設定', '更多說明請看使用手冊')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
