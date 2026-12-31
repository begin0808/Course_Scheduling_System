import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

const SHOTS = 'e2e/screenshots'

const post = async (page: Page, url: string, data: object) =>
  (await page.request.post(url, { data })).json()

async function selectSemester(page: Page, year: number) {
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${year} 學年度第 1 學期` }).click()
}

/** 12 班國中:規模夠大,solver 需要幾秒收斂,才看得到進度與「提前結束」。 */
async function seedSchool(page: Page, sid: number) {
  const subjects: Record<string, number> = {}
  for (const s of await (await page.request.get(`/api/subjects?semester_id=${sid}`)).json()) {
    subjects[s.name] = s.id
  }
  const plan: [string, number, number][] = [
    ['國文', 5, 3], ['英語', 4, 3], ['數學', 4, 4], ['自然科學', 3, 2], ['社會', 3, 2],
    ['健康與體育', 3, 2], ['藝術', 3, 3], ['綜合活動', 3, 2], ['科技', 2, 2], ['彈性學習', 3, 2],
  ]
  const teachers: Record<string, number[]> = {}
  for (const [subject, , count] of plan) {
    teachers[subject] = []
    for (let i = 0; i < count; i += 1) {
      const t = await post(page, `/api/teachers?semester_id=${sid}`,
        { name: `${subject}師${i + 1}`, base_periods: 20 })
      teachers[subject].push(t.id)
    }
  }
  const classes: number[] = []
  for (let i = 1; i <= 12; i += 1) {
    const c = await post(page, `/api/class-units?semester_id=${sid}`,
      { grade: 7, name: `70${i}`, track: 'junior_high' })
    classes.push(c.id)
  }
  for (const [subject, periods, count] of plan) {
    for (const [idx, cid] of classes.entries()) {
      await post(page, `/api/assignments?semester_id=${sid}`, {
        class_id: cid, subject_id: subjects[subject], periods_per_week: periods,
        teachers: [{ teacher_id: teachers[subject][idx % count] }], block_rules: [],
      })
    }
  }
}

// ── M3-4 驗收①:啟動 → 進度 → 提前結束 → 結果草稿 + 達成度報告 ──
test('自動排課:顯示進度,提前結束取當前最佳解並產生新草稿', async ({ page }) => {
  test.setTimeout(180_000)
  const YEAR = 134
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })

  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters',
    { academic_year: YEAR, term: 1, template_key: 'junior_high' })
  await seedSchool(page, sem.id)
  await post(page, `/api/timetables?semester_id=${sem.id}`, { name: '草稿A' })

  await page.goto('/scheduling/auto')
  await selectSemester(page, YEAR)

  // pre-flight 通過才會讓人按下去
  await expect(page.getByText('資料檢查通過,可以開始排課')).toBeVisible()
  await expect(page.getByText('12 班')).toBeVisible()

  await page.getByTestId('as-start').click()
  await expect(page.getByTestId('as-job')).toBeVisible()

  // 進度確實在跑:找到至少一個解之後「提前結束」才可按
  await expect(page.getByTestId('as-stop')).toBeEnabled({ timeout: 60_000 })
  await expect(page.getByTestId('as-solutions')).not.toHaveText('已找到 0 個解')
  await page.screenshot({ path: `${SHOTS}/auto-1-progress.png` })

  await page.getByTestId('as-stop').click()
  await expect(page.getByTestId('as-status')).toHaveText('已完成', { timeout: 60_000 })
  await expect(page.getByTestId('as-done')).toContainText('草稿A 自排結果')

  // 軟約束達成度報告(人話明細)
  const report = page.getByTestId('as-report')
  await expect(report).toBeVisible()
  await expect(report).toContainText('同班同科目分散於不同日')
  await expect(report).toContainText('主科優先排上午')
  await page.waitForTimeout(300)
  await page.screenshot({ path: `${SHOTS}/auto-2-report.png` })

  // 結果寫成新草稿(396 節),來源草稿完全沒動
  const tts = await (await page.request.get(`/api/timetables?semester_id=${sem.id}`)).json()
  const source = tts.find((t: { name: string }) => t.name === '草稿A')
  const result = tts.find((t: { name: string }) => t.name === '草稿A 自排結果')
  expect(source.entry_count).toBe(0)
  expect(result.entry_count).toBe(396)
  expect(result.status).toBe('draft')

  await deleteSemesterByYearTerm(page, YEAR, 1)
})

// ── 驗收③:pre-flight 擋下 + 失敗時有明確訊息(而非永遠轉圈)──
test('自動排課:資料未通過前置檢查時擋下,並列出待修正項目', async ({ page }) => {
  const YEAR = 135
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })

  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters',
    { academic_year: YEAR, term: 1, template_key: 'junior_high' })
  const c = await post(page, `/api/class-units?semester_id=${sem.id}`,
    { grade: 3, name: '301', track: 'junior_high' })
  const s = await post(page, `/api/subjects?semester_id=${sem.id}`, { name: '國文X' })
  // base_periods 留 0(代表學校未維護基鐘)才建得起這筆刻意超載的配課:
  // 有填基鐘的教師會先被「超鐘點上限」擋在配課階段,pre-flight 就沒東西可檢查了。
  const t = await post(page, `/api/teachers?semester_id=${sem.id}`,
    { name: '王師', base_periods: 0 })
  const a = await post(page, `/api/assignments?semester_id=${sem.id}`, { // 40 節 > 35 可排節次
    class_id: c.id, subject_id: s.id, periods_per_week: 40,
    teachers: [{ teacher_id: t.id }], block_rules: [],
  })
  const tt = await post(page, `/api/timetables?semester_id=${sem.id}`, { name: '草稿A' })
  await post(page, `/api/timetables/${tt.id}/entries`,
    { course_assignment_id: a.id, weekday: 1, period_no: 2, span: 1 })

  await page.goto('/scheduling/auto')
  await selectSemester(page, YEAR)

  // v1.7.8:來源草稿有已排但沒鎖的課 → 提醒可能被移走,可一鍵鎖定
  await expect(page.getByTestId('as-unlocked')).toContainText('1 格已排但沒鎖定')
  // 鎖定前就送出、鎖定後才回來的草稿清單,不能蓋掉鎖定結果(v1.9.21,CI 上偶發失敗過)
  let fetched = () => {}
  let release = () => {}
  const isFetched = new Promise<void>((r) => { fetched = r })
  const released = new Promise<void>((r) => { release = r })
  await page.route((url) => url.pathname === '/api/timetables', async (route) => {
    const response = await route.fetch()
    fetched()
    await released
    await route.fulfill({ response })
  }, { times: 1 })
  await selectSemester(page, YEAR)
  await isFetched
  await page.getByTestId('as-lock-all').click()
  await expect(page.getByText('已排的課都鎖定了')).toBeVisible()
  const late = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/timetables')
  release()
  await late
  await expect(page.getByTestId('as-unlocked')).toHaveCount(0)
  await expect(page.getByTestId('as-source')).toContainText('鎖定 1')
  await page.waitForTimeout(500) // 晚到的回應處理完,畫面仍要是鎖定後的狀態
  await expect(page.getByTestId('as-unlocked')).toHaveCount(0)

  await expect(page.getByTestId('pf-issue').first()).toContainText('超過可排節次')
  await page.getByTestId('as-start').click()

  await expect(page.getByTestId('as-blocking').first()).toContainText('301')
  await expect(page.getByTestId('as-job')).toHaveCount(0) // 沒有進度卡 = 沒有丟給 worker
  await page.screenshot({ path: `${SHOTS}/auto-3-blocked.png` })

  await deleteSemesterByYearTerm(page, YEAR, 1)
})

/** 301 班國文 12 節單節:每日上限 2 節 × 5 天 = 10 節 → 無解,但 pre-flight 看不出來。 */
async function seedInfeasible(page: Page, sid: number) {
  const c = await post(page, `/api/class-units?semester_id=${sid}`,
    { grade: 3, name: '301', track: 'junior_high' })
  const subjects: Record<string, number> = {}
  for (const s of await (await page.request.get(`/api/subjects?semester_id=${sid}`)).json()) {
    subjects[s.name] = s.id
  }
  const t = await post(page, `/api/teachers?semester_id=${sid}`, { name: '陳師', base_periods: 40 })
  await post(page, `/api/assignments?semester_id=${sid}`, {
    class_id: c.id, subject_id: subjects['國文'], periods_per_week: 12,
    teachers: [{ teacher_id: t.id }], block_rules: [],
  })
}

async function setupInfeasible(page: Page, year: number) {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, year, 1)
  const sem = await post(page, '/api/semesters',
    { academic_year: year, term: 1, template_key: 'junior_high' })
  await seedInfeasible(page, sem.id)
  await post(page, `/api/timetables?semester_id=${sem.id}`, { name: '草稿A' })

  await page.goto('/scheduling/auto')
  await selectSemester(page, year)
  await expect(page.getByText('資料檢查通過,可以開始排課')).toBeVisible()
  await page.getByTestId('as-minutes').locator('input').fill('1')
  return sem
}

// ── M3-5 驗收①②:無解時說出是哪一件事、鬆開它就好 ──
test('無解時定位出原因並給出具體數字與建議', async ({ page }) => {
  test.setTimeout(240_000)
  const YEAR = 136
  const sem = await setupInfeasible(page, YEAR)

  await page.getByTestId('as-start').click()
  await expect(page.getByTestId('as-conflict')).toBeVisible({ timeout: 180_000 })

  // 不是「排不出來」,而是「12 節單節 > 每日 2 節 × 5 天 = 10 節」
  const conflict = page.getByTestId('as-conflict')
  await expect(conflict).toContainText('放寬其中任何一項即可排出課表')
  const cause = page.getByTestId('as-cause').first()
  await expect(cause).toContainText('301')
  await expect(cause).toContainText('12 節單節課')
  await expect(cause).toContainText('每日上限 2 節 × 5 天')
  await expect(cause).toContainText('建議:')

  // 一鍵照建議重試
  await expect(page.getByTestId('as-retry-partial')).toContainText('同班同科目每日節數上限')
  await conflict.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/auto-4-conflict.png` })

  await deleteSemesterByYearTerm(page, YEAR, 1)
  expect(sem.id).toBeGreaterThan(0)
})

// ── M3-5 驗收③:部分排課 → 大部分排入 + 未排清單 ──
test('部分排課排入大部分課務,並列出未排清單', async ({ page }) => {
  test.setTimeout(240_000)
  const YEAR = 137
  const sem = await setupInfeasible(page, YEAR)

  await page.getByTestId('as-partial').click()
  await page.getByTestId('as-start').click()

  await expect(page.getByTestId('as-status')).toHaveText('已完成', { timeout: 180_000 })
  await expect(page.getByTestId('as-done')).toContainText('草稿A 部分排課結果')

  // 排不下的 2 節列成清單,說得出是哪一班的哪一科
  const list = page.getByTestId('as-unscheduled')
  await expect(list).toBeVisible()
  await expect(list).toContainText('國文')
  await expect(list).toContainText('301')
  await expect(list).toContainText('2 節')
  await list.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/auto-5-unscheduled.png` })

  // 12 節裡排進去 10 節,來源草稿不動
  const tts = await (await page.request.get(`/api/timetables?semester_id=${sem.id}`)).json()
  expect(tts.find((t: { name: string }) => t.name === '草稿A').entry_count).toBe(0)
  expect(tts.find((t: { name: string }) => t.name === '草稿A 部分排課結果').entry_count).toBe(10)

  await deleteSemesterByYearTerm(page, YEAR, 1)
})

// 設定精靈建好的學期沒有任何課表:以前「來源草稿」是空的、「開始排課」按不下去也沒說原因
// (錄操作示範影片時發現)。v1.4.8 改成進來就自動建「草稿A」;v1.8.4 再改成按「開始排課」才建,
// 只是打開這頁不會多一份草稿。排完「來源草稿」要停在剛才那份,不跳回第一份。
test('自動排課:新學期還沒有課表時,按開始排課才建立草稿A,排完來源草稿不跳走', async ({ page }) => {
  test.setTimeout(120_000)
  const YEAR = 180
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters',
    { academic_year: YEAR, term: 1, template_key: 'junior_high' })
  const [subject] = await (await page.request.get(`/api/subjects?semester_id=${sem.id}`)).json()
  const t = await post(page, `/api/teachers?semester_id=${sem.id}`, { name: '草稿測試師', base_periods: 3 })
  const c = await post(page, `/api/class-units?semester_id=${sem.id}`,
    { grade: 7, name: '801', track: 'junior_high' })
  await post(page, `/api/assignments?semester_id=${sem.id}`, {
    class_id: c.id, subject_id: subject.id, periods_per_week: 3,
    teachers: [{ teacher_id: t.id }], block_rules: [],
  })

  await page.goto('/scheduling/auto')
  await selectSemester(page, YEAR)
  await expect(page.getByTestId('as-new-draft')).toBeVisible()
  await expect(page.getByTestId('as-start')).toBeEnabled()
  await expect(page.getByTestId('as-no-draft')).toHaveCount(0)
  // 只是打開這頁:一份課表都還沒建
  const none = await (await page.request.get(`/api/timetables?semester_id=${sem.id}`)).json()
  expect(none).toHaveLength(0)

  // 按「開始排課」才建草稿A,排完來源草稿仍是草稿A(不是新產生的結果)
  await page.getByTestId('as-start').click()
  await expect(page.getByTestId('as-status')).toHaveText('已完成', { timeout: 90_000 })
  await expect(page.getByTestId('as-done')).toContainText('草稿A 自排結果')
  await expect(page.getByTestId('as-source')).toContainText('草稿A(')
  await expect(page.getByTestId('as-source')).not.toContainText('自排結果')
  await expect(page.getByTestId('as-new-draft')).toHaveCount(0)

  // 課表都發布了(沒有草稿)就不再建,改提示去「版本與發布」複製
  const tts = await (await page.request.get(`/api/timetables?semester_id=${sem.id}`)).json()
  expect(tts.map((x: { name: string }) => x.name).sort()).toEqual(['草稿A', '草稿A 自排結果'])
  const result = tts.find((x: { name: string }) => x.name === '草稿A 自排結果')
  expect((await page.request.delete(`/api/timetables/${result.id}`)).ok()).toBeTruthy()
  const source = tts.find((x: { name: string }) => x.name === '草稿A')
  const pub = await page.request.post(`/api/timetables/${source.id}/publish?force=true`)
  expect(pub.ok()).toBeTruthy()
  await page.reload()
  await selectSemester(page, YEAR)
  await expect(page.getByTestId('as-no-draft')).toBeVisible()
  await expect(page.getByTestId('as-start')).toBeDisabled()
  const after = await (await page.request.get(`/api/timetables?semester_id=${sem.id}`)).json()
  expect(after).toHaveLength(1)

  await deleteSemesterByYearTerm(page, YEAR, 1)
})

// ── v1.9.6:重新整理後接回背景的排課;排隊中說得出在等誰,排隊的可以立刻取消 ──
test('自動排課:重新整理後接回背景排課,排隊時列出前面的排課並可立刻取消', async ({ page }) => {
  test.setTimeout(240_000)
  const [YEAR_A, YEAR_B] = [144, 145]
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })

  const sems: number[] = []
  for (const year of [YEAR_A, YEAR_B]) {
    await deleteSemesterByYearTerm(page, year, 1)
    const sem = await post(page, '/api/semesters',
      { academic_year: year, term: 1, template_key: 'junior_high' })
    await seedSchool(page, sem.id)
    await post(page, `/api/timetables?semester_id=${sem.id}`, { name: '草稿A' })
    sems.push(sem.id)
  }

  // A 學期從畫面開始排課,跑起來後重新整理
  await page.goto('/scheduling/auto')
  await selectSemester(page, YEAR_A)
  await expect(page.getByText('資料檢查通過,可以開始排課')).toBeVisible()
  await page.getByTestId('as-start').click()
  await expect(page.getByTestId('as-status')).toHaveText('排課中', { timeout: 60_000 })

  await page.reload()
  await selectSemester(page, YEAR_A)
  await expect(page.getByTestId('as-resumed')).toBeVisible()
  await expect(page.getByTestId('as-status')).toHaveText('排課中')
  await expect(page.getByTestId('as-start')).toBeDisabled()

  // 同一個學期不能再丟一個進去乾等
  const tts = await (await page.request.get(`/api/timetables?semester_id=${sems[0]}`)).json()
  const again = await page.request.post(`/api/timetables/${tts[0].id}/auto-schedule`,
    { data: { max_seconds: 60 } })
  expect(again.status()).toBe(409)

  // B 學期開始的排課要排在 A 後面:畫面列出前面是誰、大約等多久
  const ttsB = await (await page.request.get(`/api/timetables?semester_id=${sems[1]}`)).json()
  const started = await post(page, `/api/timetables/${ttsB[0].id}/auto-schedule`, { max_seconds: 60 })
  await page.reload()
  await selectSemester(page, YEAR_B)
  await expect(page.getByTestId('as-status')).toHaveText('排隊中')
  const ahead = page.getByTestId('as-queue-ahead')
  await expect(ahead).toContainText(`${YEAR_A} 學年度第 1 學期「草稿A」`)
  await expect(ahead).toContainText('排課中')
  await page.getByTestId('as-job').screenshot({ path: `${SHOTS}/auto-3-queued.png` })

  // 排隊中的取消立刻生效,不用等前面的跑完
  await page.getByTestId('as-cancel').click()
  await page.locator('.n-popconfirm').getByRole('button', { name: '確定' }).click()
  await expect(page.getByTestId('as-status')).toHaveText('已取消')
  const b = await (await page.request.get(`/api/solver/jobs/${started.job_id}`)).json()
  expect(b.status).toBe('cancelled')

  // 收尾:取消 A,等它停下來再刪學期
  const [jobA] = await (await page.request.get(`/api/solver/jobs?semester_id=${sems[0]}`)).json()
  await page.request.post(`/api/solver/jobs/${jobA.job_id}/cancel`)
  await expect.poll(async () =>
    (await (await page.request.get(`/api/solver/jobs/${jobA.job_id}`)).json()).status,
  { timeout: 60_000 }).toBe('cancelled')
  for (const year of [YEAR_A, YEAR_B]) await deleteSemesterByYearTerm(page, year, 1)
})
