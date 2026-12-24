import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

/**
 * v1.9.13 匯出國教署人資網配課表。
 * 科目頁的「人資網對應」:沒設定的依名稱自動猜(標「自動」),可以用下拉選單改;
 * 配課頁按「匯出人資網配課表」下載 Excel。
 */
const YEAR = 196 // 專用測試學年度
const SHOTS = 'e2e/screenshots'

async function selectSemester(page: Page) {
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
}

test('科目自動對應人資網選單,配課頁匯出人資網配課表', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)

  const post = async (url: string, data: object) => (await page.request.post(url, { data })).json()
  const sem = await post('/api/semesters', { academic_year: YEAR, term: 1, template_key: 'junior_high' })
  const sid = sem.id
  const subjects = await (await page.request.get(`/api/subjects?semester_id=${sid}`)).json()
  const find = (name: string) => subjects.find((s: { name: string }) => s.name === name)
  const chinese = find('國文') ?? await post(`/api/subjects?semester_id=${sid}`, { name: '國文' })
  await post(`/api/subjects?semester_id=${sid}`, { name: '本土語' })
  const cls = await post(`/api/class-units?semester_id=${sid}`, { grade: 7, name: '701', track: 'junior_high' })
  const t = await post(`/api/teachers?semester_id=${sid}`, { name: '王小明', base_periods: 20 })
  await post(`/api/assignments?semester_id=${sid}`, {
    class_id: cls.id, subject_id: chinese.id, periods_per_week: 5,
    teachers: [{ teacher_id: t.id, is_lead: true }],
  })

  // 科目頁:國文自動對到「語文領域 ／ 國語文」
  await page.goto('/basedata')
  await selectSemester(page)
  await page.locator('.n-tabs-tab', { hasText: '科目' }).click()
  const cell = page.getByTestId('sub-hr-國文')
  await expect(cell).toContainText('語文領域 ／ 國語文')
  await expect(cell).toContainText('自動')
  // 本土語只猜得到「本土語文」,要自己選語言別
  await expect(page.getByTestId('sub-hr-本土語')).toContainText('要選語言別')

  // 編輯:對話框帶出自動對應,按儲存就記下來,「自動」標籤消失
  await page.locator('tr', { has: cell }).getByRole('button', { name: '編輯' }).click()
  await expect(page.getByTestId('sub-hr-guess')).toBeVisible()
  await expect(page.getByTestId('sub-hr')).toContainText('國語文')
  await page.screenshot({ path: `${SHOTS}/subject-hr-mapping.png` })
  await page.getByTestId('sub-save').click()
  await expect(cell).toContainText('國語文')
  await expect(cell).not.toContainText('自動')

  // 配課頁匯出
  await page.goto('/scheduling/assignments')
  await selectSemester(page)
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('hr-export').click(),
  ])
  expect(file.suggestedFilename()).toContain('人資網配課表')
  expect(file.suggestedFilename()).toContain('.xlsx')

  await deleteSemesterByYearTerm(page, YEAR, 1)
})
