import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { SEM_END, SEM_START, WED } from './dates'
import { deleteSemesterByYearTerm, login } from './helpers'

// v1.9.21:① 學校開放後,老師請假時可填自己找好的代課老師,組長確認才指派(預設關閉)
//          ② 空堂查詢:沒有假單也查得到某一天每一節誰有空
const SHOTS = 'e2e/screenshots'
const YEAR = 163

const post = async (page: Page, url: string, data: object) =>
  (await page.request.post(url, { data })).json()

async function fillDate(page: Page, testId: string, value: string) {
  const input = page.getByTestId(testId).locator('input')
  await input.click()
  await input.fill(value)
  await input.press('Enter')
}

async function selectSemester(page: Page) {
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
}

async function pick(page: Page, testId: string, text: string) {
  await page.getByTestId(testId).click()
  await page.locator('.n-base-select-option', { hasText: text }).last().click()
}

/** 王師(綁 e2e_teacher)週三第一、二節國文;陳師週三第三節英語。 */
async function seed(page: Page) {
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high',
    start_date: SEM_START, end_date: SEM_END,
  })
  const q = `?semester_id=${sem.id}`
  const subjects: Record<string, number> = {}
  for (const s of await (await page.request.get(`/api/subjects${q}`)).json()) subjects[s.name] = s.id
  const accounts: { id: number; username: string }[] =
    await (await page.request.get(`/api/teachers/bindable-accounts${q}`)).json()
  const me = accounts.find((u) => u.username === 'e2e_teacher')!
  const wang = await post(page, `/api/teachers${q}`,
    { name: '王師', base_periods: 20, user_id: me.id, subject_ids: [subjects['國文']] })
  const chen = await post(page, `/api/teachers${q}`,
    { name: '陳師', base_periods: 20, subject_ids: [subjects['英語']] })
  const cls = await post(page, `/api/class-units${q}`,
    { grade: 7, name: '701', track: 'junior_high' })
  const table = await (await page.request.get(`/api/class-units/${cls.id}/period-table`)).json()
  const wed = table.periods
    .filter((p: { weekday: number; type: string }) => p.weekday === 3 && p.type === 'regular')
  const tt = await post(page, `/api/timetables${q}`, { name: '草稿A' })
  for (const [teacher, subject, slots] of [
    [wang.id, '國文', [0, 1]], [chen.id, '英語', [2]],
  ] as [number, string, number[]][]) {
    const a = await post(page, `/api/assignments${q}`, {
      class_id: cls.id, subject_id: subjects[subject], periods_per_week: slots.length,
      teachers: [{ teacher_id: teacher }], block_rules: [],
    })
    for (const i of slots) {
      await page.request.post(`/api/timetables/${tt.id}/entries`, {
        data: { course_assignment_id: a.id, weekday: 3, period_no: wed[i].period_no, span: 1 },
      })
    }
  }
  await page.request.post(`/api/timetables/${tt.id}/publish?force=true`)
}

test.beforeEach(async ({ page }) => {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await page.request.put('/api/leave-settings/own-substitute', { data: { enabled: false } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  await seed(page)
})

// 這個開關是全校共用的,測完一定要關回去,否則會影響其他測試的請假畫面
test.afterEach(async ({ page }) => {
  await page.request.post('/api/auth/logout')
  await login(page)
  await page.request.put('/api/leave-settings/own-substitute', { data: { enabled: false } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
})

test('自己找好的代課老師:預設關閉 → 組長開放 → 老師填 → 組長指派', async ({ page }) => {
  test.setTimeout(150_000)
  // 預設關閉:老師的請假頁沒有這一題,也沒有開關
  await page.request.post('/api/auth/logout')
  await login(page, 'e2e_teacher', 'e2eteacher1234')
  await page.goto('/leaves')
  await selectSemester(page)
  await expect(page.getByTestId('lv-type')).toBeVisible()
  await expect(page.getByTestId('lv-own')).toHaveCount(0)
  await expect(page.getByTestId('lv-own-card')).toHaveCount(0)

  // 組長開放:先說明再確認
  await page.request.post('/api/auth/logout')
  await login(page)
  await page.goto('/leaves')
  await selectSemester(page)
  await expect(page.getByTestId('lv-own')).toHaveCount(0)
  await page.getByTestId('lv-own-switch').click()
  await expect(page.getByTestId('lv-own-confirm')).toContainText('指派才生效')
  await page.screenshot({ path: `${SHOTS}/own-substitute-switch.png` })
  await page.getByTestId('lv-own-confirm-ok').click()
  await expect(page.getByTestId('lv-own')).toBeVisible()

  // 老師填人選
  await page.request.post('/api/auth/logout')
  await login(page, 'e2e_teacher', 'e2eteacher1234')
  await page.goto('/leaves')
  await selectSemester(page)
  await expect(page.getByTestId('lv-own-card')).toHaveCount(0) // 老師看不到開關
  await pick(page, 'lv-type', '事假')
  await fillDate(page, 'lv-start', WED)
  await fillDate(page, 'lv-end', WED)
  await page.getByTestId('lv-reason').locator('input').fill('家中有事')
  await page.getByTestId('lv-own-other').click()
  await expect(page.getByTestId('lv-own-hint')).toContainText('文件交到教學組')
  await expect(page.getByTestId('lv-submit')).toBeDisabled()
  await page.getByTestId('lv-own-listed').click()
  await expect(page.getByTestId('lv-submit')).toBeDisabled() // 選了「是」就要選人
  await pick(page, 'lv-own-teacher', '陳師')
  await page.getByTestId('lv-own-note').locator('input').fill('已當面談好')
  await page.screenshot({ path: `${SHOTS}/own-substitute-form.png` })
  await page.getByTestId('lv-submit').click()
  await expect(page.getByTestId('lv-proposed')).toContainText('陳師')
  await expect(page.getByTestId('lv-proposed')).toContainText('尚待教學組確認')
  await page.screenshot({ path: `${SHOTS}/own-substitute-teacher.png` })

  // 組長看到人選與事由,按一下指派
  await page.request.post('/api/auth/logout')
  await login(page)
  await page.goto('/substitutions')
  await selectSemester(page)
  await expect(page.getByTestId('sub-reason')).toContainText('家中有事')
  await expect(page.getByTestId('sub-proposed')).toContainText('已當面談好')
  await page.screenshot({ path: `${SHOTS}/own-substitute-confirm.png` })
  await page.getByTestId('sub-proposed-assign').click()
  await expect(page.getByTestId('sub-batch-teacher')).toContainText('陳師') // 已帶入人選
  await page.getByTestId('sub-batch-run').click()
  await expect(page.getByTestId('sub-handler')).toHaveCount(2)
  await expect(page.getByTestId('sub-handler').first()).toContainText('陳師')
  await expect(page.getByTestId('sub-proposed-assign')).toHaveCount(0)
})

test('空堂查詢:沒有假單也查得到誰有空', async ({ page }) => {
  await page.goto('/free-teachers')
  await selectSemester(page)
  await fillDate(page, 'ft-date', WED)
  const rows = page.getByTestId('ft-row')
  await expect(rows.nth(0).getByTestId('ft-free')).toHaveText(['陳師(英語)'])
  await expect(rows.nth(2).getByTestId('ft-free')).toHaveText(['王師(國文)'])
  await expect(rows.nth(3).getByTestId('ft-free')).toHaveCount(2)

  await page.getByTestId('ft-busy-switch').click()
  await expect(rows.nth(0).getByTestId('ft-busy')).toContainText('王師:該時段有自己的課')
  await page.screenshot({ path: `${SHOTS}/free-teachers.png`, fullPage: true })

  await pick(page, 'ft-subject', '國文')
  await expect(rows.nth(0)).toContainText('沒有符合的老師')
  await expect(rows.nth(3).getByTestId('ft-free')).toHaveText(['王師(國文)'])
})
