import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

/**
 * v1.9.15 基礎資料的順序與節次表名稱。
 * 班級、教師清單可以用 ↑ ↓ 或編輯視窗的「排第幾個」調整順序(班級只在同一年級裡移動);
 * 新增節次表的名稱是一般輸入框,既有的節次表可以改名。
 */
const YEAR = 197 // 專用測試學年度
const SHOTS = 'e2e/screenshots'

async function selectSemester(page: Page) {
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
}

const rowNames = (page: Page, testId: string, col: number) =>
  page.getByTestId(testId).locator(`td:nth-child(${col})`).allInnerTexts()

test('班級、教師可以調整順序;節次表名稱自己填、可以改名', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)

  const post = async (url: string, data: object) => (await page.request.post(url, { data })).json()
  const sem = await post('/api/semesters', { academic_year: YEAR, term: 1, template_key: 'elementary' })
  const sid = sem.id
  for (const [grade, name] of [[2, '二丙'], [2, '二乙'], [2, '二甲'], [1, '一甲']] as const) {
    await post(`/api/class-units?semester_id=${sid}`, { grade, name, track: 'elementary' })
  }
  for (const name of ['王小明', '李小華', '陳小美']) {
    await post(`/api/teachers?semester_id=${sid}`, { name, base_periods: 20 })
  }

  // 班級:先依年級,同年級照新增的順序;↑ 只在同一年級裡移動
  await page.goto('/basedata')
  await selectSemester(page)
  await page.locator('.n-tabs-tab', { hasText: '班級' }).click()
  await expect(page.getByTestId('class-row')).toHaveCount(4)
  expect(await rowNames(page, 'class-row', 3)).toEqual(['一甲', '二丙', '二乙', '二甲'])
  await expect(page.getByTestId('class-up-二丙')).toBeDisabled() // 二年級第一個,不能移到一年級
  await page.getByTestId('class-up-二甲').click()
  await expect.poll(() => rowNames(page, 'class-row', 3)).toEqual(['一甲', '二丙', '二甲', '二乙'])
  await page.getByTestId('class-up-二甲').click()
  await expect.poll(() => rowNames(page, 'class-row', 3)).toEqual(['一甲', '二甲', '二丙', '二乙'])
  await page.getByTestId('class-down-二丙').click()
  await expect.poll(() => rowNames(page, 'class-row', 3)).toEqual(['一甲', '二甲', '二乙', '二丙'])
  await page.screenshot({ path: `${SHOTS}/sort-order-classes.png` })

  // 教師:編輯視窗「排第幾個」直接移到最前面
  await page.locator('.n-tabs-tab', { hasText: '教師' }).click()
  await expect(page.getByTestId('teacher-row')).toHaveCount(3)
  expect(await rowNames(page, 'teacher-row', 2)).toEqual(['王小明', '李小華', '陳小美'])
  await page.locator('tr', { has: page.getByTestId('teacher-up-陳小美') })
    .getByRole('button', { name: '編輯' }).click()
  const pos = page.getByTestId('teacher-position').locator('input')
  await expect(pos).toHaveValue('3')
  await pos.fill('1')
  await pos.blur()
  await page.getByTestId('teacher-save').click()
  await expect.poll(async () => (await rowNames(page, 'teacher-row', 2)).map((s) => s.trim()))
    .toEqual(['陳小美', '王小明', '李小華'])

  // 節次表:新增時名稱自己打字;既有的可以改名
  await page.goto('/settings/semesters')
  const card = page.locator('.n-card', { hasText: `${YEAR} 學年度第 1 學期` })
  await card.getByRole('button', { name: /新增節次表/ }).click()
  await page.getByTestId('pt-add-name').locator('input').fill('音樂班節次表')
  await page.getByTestId('pt-add-create').click()
  await expect(card).toContainText('音樂班節次表')
  await card.getByTestId('pt-rename-音樂班節次表').click()
  await page.getByTestId('pt-rename-input').locator('input').fill('三年級音樂班')
  await page.getByTestId('pt-rename-save').click()
  await expect(card).toContainText('三年級音樂班')
  await expect(card).not.toContainText('音樂班節次表')

  await deleteSemesterByYearTerm(page, YEAR, 1)
})
