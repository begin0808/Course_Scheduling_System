import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

const SHOTS = 'e2e/screenshots'
const YEAR = 145

const post = async (page: Page, url: string, data: object) =>
  (await page.request.post(url, { data })).json()

test.afterEach(async ({ page }) => {
  await deleteSemesterByYearTerm(page, YEAR, 1)
})

// LINE 群組老師:沒有指定教室,自動排課卻帶出教室——配課的場地類型填了「普通教室」。
test('配課:依科目批次清除場地類型,指定場地的課不動(v1.9.20)', async ({ page }) => {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sid = (await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high',
  })).id
  const make = async (kind: string, data: object) =>
    (await post(page, `/api/${kind}?semester_id=${sid}`, data)).id as number
  const gym = await make('rooms', { name: '體育館', room_type: 'special' })
  const teacher = await make('teachers', { name: '甲師' })
  const classes = [
    await make('class-units', { grade: 7, name: '701', track: 'junior_high' }),
    await make('class-units', { grade: 7, name: '702', track: 'junior_high' }),
  ]
  for (const [name, type, room] of [
    ['國文', 'normal', null], ['分組英文', 'normal', null], ['體育', 'special', gym],
  ] as [string, string, number | null][]) {
    const subject = await make('subjects', { name })
    for (const c of classes) {
      await make('assignments', {
        class_id: c, subject_id: subject, periods_per_week: 2,
        teachers: [{ teacher_id: teacher }], block_rules: [],
        required_room_type: type, room_id: room,
      })
    }
  }

  await page.goto('/scheduling/assignments')
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
  const auto = page.getByRole('cell', { name: '普通教室(自動挑一間)' })
  await expect(auto).toHaveCount(4)
  await expect(page.getByRole('cell', { name: '體育館' })).toHaveCount(2)

  await page.getByTestId('clear-room-open').click()
  const modal = page.getByTestId('clear-room-modal')
  await expect(modal).toContainText('普通教室(4 筆)')
  await expect(modal.getByTestId('clear-room-submit')).toContainText('清除 4 筆')
  await modal.getByText('分組英文(2 筆)').click() // 這科要由系統分配教室,留著
  await expect(modal.getByTestId('clear-room-submit')).toContainText('清除 2 筆')
  await expect(modal.getByRole('checkbox', { name: '分組英文' })).not.toBeChecked()
  await expect(modal.getByRole('checkbox', { name: '國文' })).toBeChecked()
  await page.screenshot({ path: `${SHOTS}/clear-room-1.png` })
  await modal.getByTestId('clear-room-submit').click()

  await expect(page.getByText('已清除 2 筆場地類型')).toBeVisible()
  await expect(auto).toHaveCount(2)
  await expect(page.getByRole('cell', { name: '體育館' })).toHaveCount(2)
})
