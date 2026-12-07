import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { SEM_END, SEM_START } from './dates'
import { deleteSemesterByYearTerm, login, randomPassword } from './helpers'

/**
 * 國小導師調整課表(v1.9.0)。
 *
 * 組長開放一份草稿到某天 23:59;國小導師登入後點自己的國語、再點自己的數學就互換,
 * 科任的英語不能動。組長在「導師調整課表」看到異動,可以退回。
 */
const YEAR = 191

const post = async (page: Page, url: string, data: object) => {
  const r = await page.request.post(url, { data })
  expect(r.ok(), `${url} -> ${r.status()} ${await r.text()}`).toBeTruthy()
  return r.json()
}

test('導師調整課表:組長開放、國小導師互換自己的兩節課、科任的課不能動、組長退回', async ({ page, browser }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'elementary',
    start_date: SEM_START, end_date: SEM_END,
  })
  const q = `?semester_id=${sem.id}`
  const username = `e2e_hr_${Date.now()}`
  const initial = randomPassword()
  const newPw = randomPassword()

  try {
    const wang = (await post(page, `/api/teachers${q}`, { name: '導調王導' })).id
    const lee = (await post(page, `/api/teachers${q}`, { name: '導調李師' })).id
    await post(page, `/api/teachers/${wang}/account`, { username, password: initial })
    const c101 = (await post(page, `/api/class-units${q}`, {
      grade: 1, name: '101', track: 'elementary', homeroom_teacher_id: wang })).id
    const tt = (await post(page, `/api/timetables${q}`, { name: '草稿A' })).id
    const periods = (await (await page.request.get(`/api/class-units/${c101}/period-table`)).json())
      .periods.filter((p: { weekday: number; type: string }) => p.type === 'regular')
    const slot = (weekday: number, idx: number) =>
      periods.filter((p: { weekday: number }) => p.weekday === weekday)[idx].period_no
    const place = async (teacher: number, subject: string, weekday: number, idx: number) => {
      const s = (await post(page, `/api/subjects${q}`, { name: subject })).id
      const a = await post(page, `/api/assignments${q}`, {
        class_id: c101, subject_id: s, periods_per_week: 1,
        teachers: [{ teacher_id: teacher }], block_rules: [],
      })
      const out = await post(page, `/api/timetables/${tt}/entries`,
        { course_assignment_id: a.id, weekday, period_no: slot(weekday, idx), span: 1 })
      return Math.max(...out.entries.map((e: { id: number }) => e.id))
    }
    const chinese = await place(wang, '導調國語', 1, 0)
    const english = await place(lee, '導調英語', 1, 1)
    const math = await place(wang, '導調數學', 2, 1)

    // 一、組長開放:導師名單看得到王導還沒改過初始密碼
    await page.goto('/scheduling/homeroom')
    await page.locator('.n-base-selection').first().click()
    await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
    await expect(page.getByTestId('hw-roster')).toContainText('導調王導')
    await expect(page.getByTestId('hw-roster')).toContainText('還沒改過初始密碼')
    await expect(page.getByTestId('hw-not-ready')).toBeVisible()
    await page.getByTestId('hw-save').click()
    await expect(page.getByTestId('hw-state')).toContainText('開放中')
    await expect(page.getByTestId('hw-state')).toContainText('23:59')

    // 二、導師登入:選單出現「調整我班的課表」,國語和數學互換,英語(科任)不能動
    const ctx = await browser.newContext()
    const teacher = await ctx.newPage()
    try {
      const r = await teacher.request.post('/api/auth/login', { data: { username, password: initial } })
      expect(r.ok()).toBeTruthy()
      expect((await teacher.request.post('/api/auth/change-password', {
        data: { old_password: initial, new_password: newPw } })).ok()).toBeTruthy()
      // 已經用 API 登入、改好密碼:直接打開首頁(純教師帳號會停在課表查詢)
      await teacher.goto('/')
      await teacher.waitForURL(/timetable-query/)
      await teacher.getByRole('link', { name: '調整我班的課表' }).click()
      await teacher.waitForURL(/my-homeroom/)
      const card = (id: number) => teacher.locator(`[data-entry-id="${id}"]`)
      await expect(teacher.getByTestId('mh-open')).toBeVisible()
      await expect(card(english)).toHaveAttribute('data-mark', 'fixed')
      await card(chinese).click()
      await expect(card(chinese)).toHaveAttribute('data-mark', 'selected')
      await expect(card(math)).toHaveAttribute('data-mark', 'ok')
      await card(math).click()
      await teacher.getByRole('button', { name: '互換' }).click()
      await expect(teacher.getByTestId('mh-swaps')).toContainText('導調國語 和')
      await expect(teacher.locator('.tg-cell[data-weekday="2"]').filter({ has: card(chinese) })).toHaveCount(1)
    } finally {
      await ctx.close()
    }

    // 三、組長看到異動、退回
    await page.reload()
    await page.locator('.n-base-selection').first().click()
    await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
    await expect(page.getByTestId('hw-swaps')).toContainText('導調王導')
    await page.getByTestId('hw-revert').click()
    await page.getByRole('button', { name: '確定' }).click()
    await expect(page.getByTestId('hw-swaps')).toContainText('已退回')
    const entries = (await (await page.request.get(`/api/timetables/${tt}`)).json()).entries
    expect(entries.find((e: { id: number }) => e.id === chinese).weekday).toBe(1)
  } finally {
    await deleteSemesterByYearTerm(page, YEAR, 1)
  }
})
