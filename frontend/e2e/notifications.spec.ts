import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { SEM_END, SEM_START, WED } from './dates'
import { deleteSemesterByYearTerm, login } from './helpers'

const SHOTS = 'e2e/screenshots'
const XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
const TEACHER_USER = 'e2e_teacher'
const TEACHER_PASS = 'e2eteacher1234'

const post = async (page: Page, url: string, data: object) =>
  (await page.request.post(url, { data })).json()
const get = async (page: Page, url: string) => (await page.request.get(url)).json()

async function selectSemester(page: Page, year: number) {
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${year} 學年度第 1 學期` }).click()
}

/** 建立/取得綁定 e2e_teacher 帳號的教師「陳老師」。回傳 teacherId。 */
// 匯入時系統為陳老師產生的初始密碼(v1.6.0 起每個帳號不同,只在匯入回應出現一次)
let initialPassword = ''

async function bindTeacher(page: Page, sid: number): Promise<number> {
  const file = fileURLToPath(new URL('./fixtures/teachers_with_account.xlsx', import.meta.url))
  const imp = await (await page.request.post(
    `/api/import/teachers?semester_id=${sid}&create_accounts=true`,
    { multipart: { file: { name: 't.xlsx', mimeType: XLSX, buffer: readFileSync(file) } } },
  )).json()
  if (imp.imported === 1) {
    initialPassword = imp.accounts?.[0]?.password ?? ''
    const list = await get(page, `/api/teachers?semester_id=${sid}`)
    return list.find((x: { name: string }) => x.name === '陳老師').id
  }
  const created = await post(page, `/api/teachers?semester_id=${sid}`, { name: '陳老師' })
  const accounts = await get(page, `/api/teachers/bindable-accounts?semester_id=${sid}`)
  const acc = accounts.find((x: { username: string }) => x.username === TEACHER_USER)
  await page.request.patch(`/api/teachers/${created.id}`,
    { data: { name: '陳老師', user_id: acc.id } })
  return created.id
}

async function ensureTeacherPassword(page: Page) {
  // 帳號剛由匯入建立 → 用初始密碼首次登入並改成固定密碼;已改過(重跑)則略過。最後一律登出
  await page.request.post('/api/auth/logout')
  if (initialPassword) {
    const first = await page.request.post('/api/auth/login',
      { data: { username: TEACHER_USER, password: initialPassword } })
    if (first.ok()) {
      await page.request.post('/api/auth/change-password',
        { data: { old_password: initialPassword, new_password: TEACHER_PASS } })
    }
    await page.request.post('/api/auth/logout')
  }
}

/**
 * 王師(無帳號)請假,指派陳老師(有帳號)代課 → 陳老師收到通知。
 * 回傳 { sid, notificationId }。
 */
async function seedAssignment(page: Page, sid: number, chenId: number) {
  const guo = (await post(page, `/api/subjects?semester_id=${sid}`, { name: '國文' })).id
  const wang = (await post(page, `/api/teachers?semester_id=${sid}`,
    { name: '王師', base_periods: 20 })).id
  const c701 = (await post(page, `/api/class-units?semester_id=${sid}`,
    { grade: 7, name: '701', track: 'junior_high' })).id
  const tt = (await post(page, `/api/timetables?semester_id=${sid}`, { name: '草稿A' })).id
  const wed = (await get(page, `/api/class-units/${c701}/period-table`)).periods
    .filter((p: { weekday: number; type: string }) => p.weekday === 3 && p.type === 'regular')
  const a = await post(page, `/api/assignments?semester_id=${sid}`, {
    class_id: c701, subject_id: guo, periods_per_week: 1,
    teachers: [{ teacher_id: wang }], block_rules: [],
  })
  await page.request.post(`/api/timetables/${tt}/entries`,
    { data: { course_assignment_id: a.id, weekday: 3, period_no: wed[0].period_no, span: 1 } })
  await page.request.post(`/api/timetables/${tt}/publish?force=true`)

  const affected = (await post(page, `/api/leaves?semester_id=${sid}`, {
    teacher_id: wang, leave_type: 'sick', start_date: WED, end_date: WED,
  })).affected_periods[0]
  await page.request.put(`/api/affected-periods/${affected.id}/substitution`,
    { data: { type: 'substitute', handler_teacher_id: chenId } })
}

// ── 驗收①②:教師端鈴鐺確認(手機) + 組長看板再次提醒 ──
// 這些測試共用 e2e_teacher 帳號並發布課表;留下的學期會蓋掉別的測試的「最近學期」
// 預設,故一律以 afterEach 兜底清理(即使測試中途失敗也刪掉)。
const YEARS = [142, 143, 144]

test.describe('通知系統', () => {
  test.afterEach(async ({ page }) => {
    await page.request.post('/api/auth/logout')
    await login(page)
    for (const y of YEARS) await deleteSemesterByYearTerm(page, y, 1)
    await deleteSemesterByYearTerm(page, 144, 2)
  })

  test('組長指派代課後,教師手機收到通知並確認;組長看板可再次提醒', async ({ page }) => {
    test.setTimeout(180_000)
    const YEAR = 142
    await login(page)
    await page.request.patch('/api/wizard/state', { data: { completed: true } })
    await deleteSemesterByYearTerm(page, YEAR, 1)

    const sem = await post(page, '/api/semesters', {
      academic_year: YEAR, term: 1, template_key: 'junior_high',
      start_date: SEM_START, end_date: SEM_END,
    })
    const chenId = await bindTeacher(page, sem.id)
    await seedAssignment(page, sem.id, chenId)
    await ensureTeacherPassword(page)

    // ── 組長看板:陳老師的代課通知未確認,可再次提醒 ──
    await login(page)
    await page.goto('/notification-board')
    await selectSemester(page, YEAR)
    const row = page.getByTestId('board-row').filter({ hasText: '陳老師' }).first()
    await expect(row).toContainText('代課通知')
    await expect(row).toContainText('未讀')
    await row.getByTestId('board-remind').click()
    await expect(page.getByText('已再次提醒 陳老師')).toBeVisible()
    // 沒有帳號的王師,看板直接標出來(v1.9.20)
    await expect(page.getByTestId('board-row').filter({ hasText: '王師' }).first()
      .getByTestId('board-account')).toHaveText('沒有綁定帳號')
    await page.screenshot({ path: `${SHOTS}/notif-1-board.png` })

    // 老師只確認「再次提醒」那一則,原本那則也要跟著變成已確認(v1.9.20)
    await page.request.post('/api/auth/logout')
    await login(page, TEACHER_USER, TEACHER_PASS)
    await page.getByTestId('notif-bell').click()
    const reminder = page.getByTestId('notif-item').filter({ hasText: '再次提醒' })
    await reminder.getByTestId('notif-ack').click()
    await expect(page.getByTestId('notif-item').filter({ hasText: '已確認收到' })).toHaveCount(2)

    await page.request.post('/api/auth/logout')
    await login(page)
    const board = await get(page, `/api/notifications?semester_id=${sem.id}`)
    const mine = board.filter((n: { teacher_name: string }) => n.teacher_name === '陳老師')
    expect(mine).toHaveLength(2)
    expect(mine.every((n: { acknowledged_at: string | null }) => n.acknowledged_at)).toBe(true)
    await deleteSemesterByYearTerm(page, YEAR, 1)
    await page.request.post('/api/auth/logout')
  })

  test('通知在另一個學期時,鈴鐺會提示並可切換過去看(v1.9.20)', async ({ page }) => {
    test.setTimeout(180_000)
    const YEAR = 144
    await login(page)
    await page.request.patch('/api/wizard/state', { data: { completed: true } })
    // 上次中斷留下的學期也會算進鈴鐺的「其他學期」,先清掉
    for (const y of YEARS) await deleteSemesterByYearTerm(page, y, 1)
    const ids: number[] = []
    for (const term of [1, 2]) {
      await deleteSemesterByYearTerm(page, YEAR, term)
      const sem = await post(page, '/api/semesters', {
        academic_year: YEAR, term, template_key: 'junior_high',
        start_date: SEM_START, end_date: SEM_END,
      })
      ids.push(sem.id)
      await seedAssignment(page, sem.id, await bindTeacher(page, sem.id))
    }
    await ensureTeacherPassword(page)

    await login(page, TEACHER_USER, TEACHER_PASS)
    await expect(page.getByTestId('notif-badge')).toContainText('2') // 兩個學期各一則
    await page.getByTestId('notif-bell').click()
    await expect(page.getByTestId('notif-item')).toHaveCount(1)
    const other = page.getByTestId('notif-other')
    await expect(other).toContainText('有 1 則未讀')
    await page.screenshot({ path: `${SHOTS}/notif-3-other-semester.png` })
    await other.click()
    await expect(page.getByTestId('notif-home')).toBeVisible()
    await page.getByTestId('notif-item').getByTestId('notif-ack').click()
    await expect(page.getByTestId('notif-item')).toContainText('已確認收到')
    await page.getByTestId('notif-home').click()
    await expect(page.getByTestId('notif-other')).toHaveCount(0)
    await page.request.post('/api/auth/logout')
  })

  test.describe('教師手機端', () => {
    test.use({ viewport: { width: 390, height: 844 } })

    test('教師登入手機看到鈴鐺未讀數,點開確認收到', async ({ page }) => {
      test.setTimeout(180_000)
      const YEAR = 143
      await login(page)
      await page.request.patch('/api/wizard/state', { data: { completed: true } })
      await deleteSemesterByYearTerm(page, YEAR, 1)
      const sem = await post(page, '/api/semesters', {
        academic_year: YEAR, term: 1, template_key: 'junior_high',
        start_date: SEM_START, end_date: SEM_END,
      })
      const chenId = await bindTeacher(page, sem.id)
      await seedAssignment(page, sem.id, chenId)
      await ensureTeacherPassword(page)

      // 陳老師手機登入 → 鈴鐺有未讀
      await login(page, TEACHER_USER, TEACHER_PASS)
      const badge = page.getByTestId('notif-badge')
      await expect(badge).toContainText('1')

      await page.getByTestId('notif-bell').click()
      const item = page.getByTestId('notif-item').first()
      await expect(item).toContainText('代課通知')
      await expect(item).toContainText('王師')
      await page.screenshot({ path: `${SHOTS}/notif-2-teacher-mobile.png` })

      // 一鍵確認收到
      await item.getByTestId('notif-ack').click()
      await expect(page.getByText('已送出確認回覆')).toBeVisible()
      await expect(item).toContainText('已確認收到')

      // 未讀數歸零(重開鈴鐺 badge 消失)
      await page.keyboard.press('Escape')
      await expect(page.getByTestId('notif-badge')).not.toContainText('1')

      // 清理:留下的已發布學期會蓋掉其他測試的「最近學期」預設,務必刪除
      await page.request.post('/api/auth/logout')
      await login(page)
      await deleteSemesterByYearTerm(page, YEAR, 1)
    })
  })
})
