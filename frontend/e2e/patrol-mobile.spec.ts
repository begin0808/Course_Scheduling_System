import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { iso, onOrAfter, SEM_END } from './dates'
import { deleteSemesterByYearTerm, login } from './helpers'

// v1.9.22:① 儀表板「列印這一節」 ② 手機巡堂(預設關閉,組長開放並指定人員)
// 巡堂只能填今天或以前,所以用最近的週三(今天或 6 天內;學期從更早開始,包含今天)
const SHOTS = 'e2e/screenshots'
const YEAR = 169
const today = new Date()
const lastWed = onOrAfter(3, new Date(today.getFullYear(), today.getMonth(), today.getDate() - 6))
const DAY = iso(lastWed)
const START = iso(new Date(lastWed.getFullYear(), lastWed.getMonth(), lastWed.getDate() - 14))

const post = async (page: Page, url: string, data: object) => {
  const r = await page.request.post(url, { data })
  expect(r.ok(), `${url} → ${r.status()} ${await r.text()}`).toBeTruthy()
  return r.json()
}
async function relogin(page: Page, user?: string, pass?: string) {
  await page.request.post('/api/auth/logout')
  await login(page, user, pass)
}
/** 701 第一節國文(王師)、第二節數學(李師);702 第一節英語(陳師) */
async function seed(page: Page) {
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high', start_date: START, end_date: SEM_END,
  })
  const q = `?semester_id=${sem.id}`
  const subjects: Record<string, number> = {}
  for (const s of await (await page.request.get(`/api/subjects${q}`)).json()) subjects[s.name] = s.id
  const cls: Record<string, number> = {}
  for (const name of ['701', '702', '703']) {
    cls[name] = (await post(page, `/api/class-units${q}`, { grade: 7, name, track: 'junior_high' })).id
  }
  const table = await (await page.request.get(`/api/class-units/${cls['701']}/period-table`)).json()
  const wed = table.periods
    .filter((p: { weekday: number; type: string }) => p.weekday === 3 && p.type === 'regular')
  const tt = await post(page, `/api/timetables${q}`, { name: '草稿A' })
  for (const [teacher, subject, klass, i] of [
    ['王師', '國文', '701', 0], ['李師', '數學', '701', 1], ['陳師', '英語', '702', 0],
  ] as [string, string, string, number][]) {
    const t = await post(page, `/api/teachers${q}`, { name: teacher, base_periods: 20 })
    const a = await post(page, `/api/assignments${q}`, {
      class_id: cls[klass], subject_id: subjects[subject], periods_per_week: 1,
      teachers: [{ teacher_id: t.id }], block_rules: [],
    })
    await post(page, `/api/timetables/${tt.id}/entries`,
      { course_assignment_id: a.id, weekday: 3, period_no: wed[i].period_no, span: 1 })
  }
  expect((await page.request.post(`/api/timetables/${tt.id}/publish?force=true`)).ok()).toBeTruthy()
  return wed as { period_no: number }[]
}
/** 系統的「現在」改成那個週三 08:30(第一節) */
async function pretendNow(page: Page, hhmm = '08:30') {
  await page.context().unroute(/\/api\/(live-overview|patrol\/round)/)
  await page.context().route(/\/api\/(live-overview|patrol\/round)/, (route) => {
    const u = new URL(route.request().url())
    if (!u.searchParams.has('at')) u.searchParams.set('at', `${DAY}T${hhmm}:00`)
    return route.continue({ url: u.toString() })
  })
}
async function closePatrol(page: Page) {
  await page.request.put('/api/patrol/enabled', { data: { enabled: false } })
  await page.request.put('/api/patrol/setup',
    { data: { teaching_options: [], learning_options: [], user_ids: [] } })
}

let wed: { period_no: number }[] = []
test.beforeEach(async ({ page }) => {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await closePatrol(page)
  await deleteSemesterByYearTerm(page, YEAR, 1)
  wed = await seed(page)
  await pretendNow(page)
})
// 開關是全校共用的,測完一定要關回去
test.afterEach(async ({ page }) => {
  await relogin(page)
  await closePatrol(page)
  await deleteSemesterByYearTerm(page, YEAR, 1)
})

test('儀表板「列印這一節」:一班一列,不必印整天', async ({ page }) => {
  await page.goto('/')
  const card = page.getByTestId('dash-live')
  await expect(card.getByTestId('live-701')).toContainText('王師')
  await expect(card.getByTestId('live-patrol')).toHaveCount(0) // 沒開放手機巡堂
  const [sheet] = await Promise.all([page.waitForEvent('popup'), card.getByTestId('live-print').click()])
  const p = sheet.getByTestId('pp-page')
  await expect(p).toHaveCount(1)
  await expect(p).toContainText('第一節(08:20–09:05)')
  await expect(p.getByTestId('pp-row')).toHaveCount(3)
  await expect(p.getByTestId('pp-row').first()).toContainText('701國文王師')
  await expect(p.getByTestId('pp-row').last()).toContainText('沒有課')
  await sheet.screenshot({ path: `${SHOTS}/patrol-period-print.png`, fullPage: true })
  await sheet.close()
})

test('手機巡堂:預設關閉 → 組長開放並指定 → 手機填寫 → 查詢列印', async ({ page }) => {
  test.setTimeout(90_000)
  // 預設關閉:老師沒有「巡堂」,直接開網址也只看到說明
  await relogin(page, 'e2e_teacher', 'e2eteacher1234')
  await expect(page.getByRole('menuitem', { name: '請假登記' })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: '巡堂' })).toHaveCount(0)
  await page.goto('/patrol')
  await expect(page.getByTestId('pr-error')).toContainText('沒有開放')

  // 組長開放、指定人員
  await relogin(page)
  await page.goto('/patrol-records')
  await page.getByTestId('pt-switch').click()
  await expect(page.getByTestId('pt-confirm')).toContainText('其他老師看不到')
  await page.getByTestId('pt-confirm-ok').click()
  await expect(page.getByTestId('pt-go')).toBeVisible()
  await page.getByTestId('pt-people').click()
  await page.getByTestId('pt-people').locator('input').fill('(e2e_teacher)')
  await page.locator('.n-base-select-option', { hasText: 'e2e_teacher' }).first().click()
  await page.keyboard.press('Escape')
  await page.getByTestId('pt-save').click()
  await expect(page.getByText('已儲存巡堂設定')).toBeVisible()
  await page.screenshot({ path: `${SHOTS}/patrol-setup.png`, fullPage: true })

  // 被指定的人用手機巡堂
  await page.setViewportSize({ width: 390, height: 844 })
  await relogin(page, 'e2e_teacher', 'e2eteacher1234')
  await page.goto('/patrol')
  await expect(page.getByTestId('pr-status')).toHaveText('現在是第一節')
  await expect(page.getByTestId('pr-count')).toContainText('已巡 0 / 2')
  await expect(page.getByTestId('pr-703')).toBeDisabled()
  await page.screenshot({ path: `${SHOTS}/patrol-mobile.png` })
  await page.getByTestId('pr-701').click()
  const form = page.getByTestId('pr-form')
  await expect(form).toContainText('國文 王師')
  await page.getByTestId('pr-save').click()
  await expect(page.getByTestId('pr-save-error')).toContainText('至少選一項')
  await form.getByRole('button', { name: '正常教學' }).click()
  await form.getByRole('button', { name: '秩序良好' }).click()
  await page.getByTestId('pr-remark').locator('textarea').fill('分組討論')
  await expect(page.getByTestId('pr-save-error')).toHaveCount(0)
  await page.screenshot({ path: `${SHOTS}/patrol-form.png` })

  // 走廊斷線:填的內容還在,訊號回來再按一次就好
  await page.route('**/api/patrol/records*', (r) => r.abort())
  await page.getByTestId('pr-save').click()
  await expect(page.getByTestId('pr-save-error')).toContainText('沒有存到')
  await page.unroute('**/api/patrol/records*')
  await page.getByTestId('pr-save').click()
  await expect(form).toHaveCount(0)
  await expect(page.getByTestId('pr-701')).toContainText('正常教學、秩序良好、分組討論')
  await expect(page.getByTestId('pr-count')).toContainText('已巡 1 / 2')

  // 打鐘後重新載入:還停在剛才巡的那一節,不會自己跳走
  await pretendNow(page, '09:16')
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await expect(page.getByTestId('pr-status')).toHaveText('現在是第二節')
  await expect(page.getByTestId('pr-count')).toContainText('第一節')
  await page.getByTestId(`pr-period-${wed[1].period_no}`).click()
  await expect(page.getByTestId('pr-701')).toContainText('李師')
  // 整頁不能左右捲
  expect(await page.evaluate(() =>
    document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)

  // 組長查得到,可列印;老師的紀錄頁只有自己的、沒有設定
  await page.getByTestId('pr-records').click()
  await expect(page.getByTestId('pt-search')).toBeVisible()
  await expect(page.getByTestId('pt-setup')).toHaveCount(0)
  await page.setViewportSize({ width: 1280, height: 800 })
  await relogin(page)
  await page.goto('/patrol-records')
  const table = page.getByTestId('pt-table')
  await expect(page.getByTestId('pt-expand')).toBeVisible()
  await expect(page.getByTestId('pt-people')).toHaveCount(0) // 設定平常收起來
  // 預設查最近 7 天
  await expect(table).toContainText('王師')
  await expect(table).toContainText('分組討論')
  await page.getByTestId('pt-keyword').locator('input').fill('李師')
  await page.getByTestId('pt-search').click()
  await expect(page.getByTestId('pt-empty')).toBeVisible()
  await page.getByTestId('pt-keyword').locator('input').fill('701')
  await page.getByTestId('pt-search').click()
  await expect(table).toContainText('王師')
  await expect(table.locator('.n-data-table-loading-wrapper')).toHaveCount(0)
  await page.screenshot({ path: `${SHOTS}/patrol-records.png`, fullPage: true })
  const [sheet] = await Promise.all([page.waitForEvent('popup'), page.getByTestId('pt-print').click()])
  await expect(sheet.getByTestId('rp-row')).toHaveCount(1)
  await expect(sheet.getByTestId('rp-page')).toContainText('第一節')
  await sheet.screenshot({ path: `${SHOTS}/patrol-records-print.png`, fullPage: true })
  await sheet.close()
})
