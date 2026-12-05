import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { FRI, SEM_END, SEM_START, WED } from './dates'
import { deleteSemesterByYearTerm, login } from './helpers'

/**
 * 上課日對調(v1.7.10,組長:「這禮拜三的課務和星期五的課務全天對調或是半天對調,有辦法這樣調整嗎?」)。
 *
 * 只換一個班時,先檢查會列出同一節要上兩堂的老師;全校整天對調後,
 * 週三請假列的是週五的課、課表查詢「看某一週」的週三是週五的課並寫出對調。
 */
const YEAR = 190

const post = async (page: Page, url: string, data: object) => {
  const r = await page.request.post(url, { data })
  expect(r.ok(), `${url} -> ${r.status()} ${await r.text()}`).toBeTruthy()
  return r.json()
}

async function pickDate(page: Page, testId: string, day: string) {
  const input = page.getByTestId(testId).locator('input')
  await input.click()
  await input.fill(day)
  await input.press('Enter')
}

test('上課日對調:先檢查列出不能來的老師、全校整天對調、請假與週課表照換過的課', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high',
    start_date: SEM_START, end_date: SEM_END,
  })
  const q = `?semester_id=${sem.id}`

  try {
    const wang = (await post(page, `/api/teachers${q}`, { name: '對調王師' })).id
    const lin = (await post(page, `/api/teachers${q}`, { name: '對調林師' })).id
    const c701 = (await post(page, `/api/class-units${q}`, { grade: 7, name: '701', track: 'junior_high' })).id
    const c702 = (await post(page, `/api/class-units${q}`, { grade: 7, name: '702', track: 'junior_high' })).id
    const tt = (await post(page, `/api/timetables${q}`, { name: '草稿A' })).id
    const regular = (await (await page.request.get(`/api/class-units/${c701}/period-table`)).json())
      .periods.filter((p: { weekday: number; type: string }) => p.weekday === 3 && p.type === 'regular')
    const place = async (teacher: number, subject: string, klass: number, weekday: number, idx: number) => {
      const s = (await post(page, `/api/subjects${q}`, { name: subject })).id
      const a = await post(page, `/api/assignments${q}`, {
        class_id: klass, subject_id: s, periods_per_week: 1,
        teachers: [{ teacher_id: teacher }], block_rules: [],
      })
      await post(page, `/api/timetables/${tt}/entries`,
        { course_assignment_id: a.id, weekday, period_no: regular[idx].period_no, span: 1 })
    }
    await place(wang, '對調國文', c701, 5, 1)    // 王師週五第二節 701
    await place(lin, '對調英語', c701, 5, 0)     // 林師週五第一節 701
    await place(lin, '對調數學', c702, 3, 0)     // 林師週三第一節 702
    expect((await page.request.post(`/api/timetables/${tt}/publish?force=true`)).ok()).toBeTruthy()

    await page.goto('/day-swaps')
    await page.locator('.n-base-selection').first().click()
    await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
    await expect(page.getByText('尚未設定對調')).toBeVisible()

    // 一、只有 701 對調:林師週三第一節同時要上 701(換過來)和 702 → 先檢查就列出來
    await page.getByTestId('dswap-new').click()
    await pickDate(page, 'dswap-a', WED)
    await pickDate(page, 'dswap-b', FRI)
    await page.getByTestId('dswap-classes').click()
    await page.getByTestId('dswap-modal').getByRole('checkbox', { name: '701' }).click()
    await page.getByTestId('dswap-check').click()
    const problems = page.getByTestId('dswap-problems')
    await expect(problems).toContainText('對調林師')
    await expect(problems).toContainText('同時要上')

    // 二、改成全校:沒有人撞,儲存
    await page.getByTestId('dswap-school').click()
    await page.getByTestId('dswap-check').click()
    await expect(page.getByTestId('dswap-check-ok')).toBeVisible()
    await page.getByTestId('dswap-reason').locator('input').fill('運動會')
    await page.getByTestId('dswap-save').click()
    const row = page.getByTestId('dswap-row')
    await expect(row).toHaveCount(1)
    await expect(row).toContainText('整天對調')
    await expect(row).toContainText('全校')
    await expect(page.getByTestId('dswap-modal')).toBeHidden()
    await page.screenshot({ path: 'e2e/screenshots/day-swaps.png' })

    // 三、王師週三請假:列的是他週五那一節(對調到週三)
    const leave = await post(page, `/api/leaves${q}`, {
      teacher_id: wang, leave_type: 'sick', start_date: WED, end_date: WED,
    })
    expect(leave.affected_periods.map((p: { class_names: string }) => p.class_names)).toEqual(['701'])

    // 四、課表查詢看那一週:週三寫出對調
    const week = await (await page.request.get(
      `/api/published/week${q}&view=class&target_id=${c701}&on=${WED}`)).json()
    expect(week.notes.map((n: { date: string }) => n.date)).toEqual([WED, FRI])
  } finally {
    await deleteSemesterByYearTerm(page, YEAR, 1)
  }
})
