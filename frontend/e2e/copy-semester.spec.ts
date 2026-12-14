import { expect, test } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

const SRC = 122
// 從第 1 學期複製,預設開同學年的第 2 學期(v1.9.4;以前預設下一學年、年級進位)
const DST = SRC
const DST_TERM = 2
const SHOTS = 'e2e/screenshots'

// 來源學期的起訖日;複製時應自動往後推半年帶入預設值(M6-4)
const SRC_START = '2026-09-01'
const SRC_END = '2027-01-20'
const EXPECT_START = '2027-03-01'  // +6 個月
const EXPECT_END = '2027-07-20'

test('開新學期:第 1 學期複製到第 2 學期,帶起訖日、排課偏好與配課', async ({ page }) => {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })

  // 前置:清掉測試學期,建立來源學期(國中範本 → 含節次表+科目)
  await deleteSemesterByYearTerm(page, SRC, 1)
  await deleteSemesterByYearTerm(page, DST, DST_TERM)
  const src = await (await page.request.post('/api/semesters', {
    data: {
      academic_year: SRC, term: 1, template_key: 'junior_high',
      start_date: SRC_START, end_date: SRC_END,
    },
  })).json()

  // 來源學期調過排課偏好(每日同科上限 3、S2 權重 40)——這些不該在新學期悄悄回到預設值
  await page.request.put(`/api/solver/config?semester_id=${src.id}`, {
    data: { daily_subject_cap: 3, weights: { S2: 40 } },
  })

  // 一筆配課:第 2 學期要跟著帶過去
  const q = `?semester_id=${src.id}`
  const subj = (await (await page.request.get(`/api/subjects${q}`)).json())[0]
  const teacher = await (await page.request.post(`/api/teachers${q}`, {
    data: { name: '複製測試師', base_periods: 20, subject_ids: [subj.id] },
  })).json()
  const klass = await (await page.request.post(`/api/class-units${q}`, {
    data: { grade: 1, name: '101', track: 'junior_high' },
  })).json()
  const created = await page.request.post(`/api/assignments${q}`, {
    data: {
      class_id: klass.id, subject_id: subj.id, periods_per_week: 3,
      teachers: [{ teacher_id: teacher.id }],
    },
  })
  expect(created.status()).toBe(201)

  await page.goto('/settings/semesters')
  const srcCard = page.locator('.n-card').filter({ hasText: `${SRC} 學年度第 1 學期` })
  await srcCard.getByTestId('copy-semester').first().click()

  // 對話框:預設同學年第 2 學期;起訖日預設為來源往後推半年(組長只要確認校曆再改)
  const start = page.getByTestId('copy-start').locator('input')
  const end = page.getByTestId('copy-end').locator('input')
  await expect(start).toHaveValue(EXPECT_START)
  await expect(end).toHaveValue(EXPECT_END)
  // 配課預設勾選;還沒發布課表,課表不能勾,提示寫出原因
  await expect(page.getByRole('checkbox', { name: /配課/ })).toBeChecked()
  const ttBox = page.getByTestId('copy-timetable')
  await expect(ttBox).toHaveClass(/n-checkbox--disabled/)
  await expect(ttBox).not.toBeChecked()
  await expect(page.getByTestId('copy-schedule-hint')).toContainText('還沒有發布課表')
  await page.screenshot({ path: `${SHOTS}/copy-1-dialog.png` })

  // 年級進位跟著學年度走(v1.9.5):改成下一學年度自動打開、配課與課表選項收起來;改回來又關掉
  const year = page.getByRole('dialog').locator('.n-input-number input')
  const promotion = page.getByTestId('copy-promotion')
  await expect(promotion).toHaveAttribute('aria-checked', 'false')
  await year.fill(String(SRC + 1))
  await year.blur()
  await expect(promotion).toHaveAttribute('aria-checked', 'true')
  await expect(page.getByTestId('copy-schedule-hint')).toBeHidden()
  await year.fill(String(SRC))
  await year.blur()
  await expect(promotion).toHaveAttribute('aria-checked', 'false')
  await expect(page.getByTestId('copy-schedule-hint')).toBeVisible()

  await page.getByTestId('copy-confirm').click()

  // 新學期出現於清單
  await expect(page.getByText(`${DST} 學年度第 ${DST_TERM} 學期`)).toBeVisible()
  await page.screenshot({ path: `${SHOTS}/copy-2-list.png` })

  const list = await (await page.request.get('/api/semesters')).json()
  const dst = list.find((s: { academic_year: number; term: number }) =>
    s.academic_year === DST && s.term === DST_TERM)

  // 起訖日確實寫進新學期(漏了它,請假展開與今日看板的判定會整個失準)
  expect(dst.start_date).toBe(EXPECT_START)
  expect(dst.end_date).toBe(EXPECT_END)

  // 排課偏好跟著走(先前會悄悄回到預設值,上學期調好的設定就白調了)
  const cfg = await (await page.request.get(
    `/api/solver/config?semester_id=${dst.id}`)).json()
  expect(cfg.daily_subject_cap).toBe(3)
  expect(cfg.weights.S2).toBe(40)

  const subjects = await (await page.request.get(`/api/subjects?semester_id=${dst.id}`)).json()
  expect(subjects.length).toBeGreaterThan(0)

  // 年級不進位(同一批班級),配課跟著帶過去
  const classes = await (await page.request.get(`/api/class-units?semester_id=${dst.id}`)).json()
  expect(classes.map((c: { grade: number }) => c.grade)).toEqual([1])
  const assignments = await (await page.request.get(`/api/assignments?semester_id=${dst.id}`)).json()
  expect(assignments).toHaveLength(1)
  expect(assignments[0].periods_per_week).toBe(3)

  await deleteSemesterByYearTerm(page, SRC, 1)
  await deleteSemesterByYearTerm(page, DST, DST_TERM)
})
