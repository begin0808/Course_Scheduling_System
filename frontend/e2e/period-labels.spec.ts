import { expect, test } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

const YEAR = 194 // 專用測試學年度
const SHOTS = 'e2e/screenshots'

// v1.9.11 組長回報:固定用途的格子只顯示整列名稱(第五節),想寫「教學研究」
test('節次表:不排課的格子可以自己填名稱,課表上顯示這個名稱', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  try {
    const sem = await (await page.request.post('/api/semesters', {
      data: { academic_year: YEAR, term: 1, template_key: 'junior_high' },
    })).json()
    const table = sem.period_tables[0]
    // 週三第五個一般課格子先改成固定用途(介面上就只有這一格有名稱欄)
    type P = { weekday: number; period_no: number; type: string; name: string }
    const wed = (table.periods as P[]).filter((p) => p.weekday === 3 && p.type === 'regular')[4]
    const periods = (table.periods as P[]).map((p) => {
      const { weekday, period_no, name, type } = p
      const q = { weekday, period_no, name, type,
        start_time: (p as unknown as { start_time: string }).start_time,
        end_time: (p as unknown as { end_time: string }).end_time }
      return p === wed ? { ...q, type: 'reserved' } : q
    })
    expect((await page.request.put(`/api/period-tables/${table.id}/periods`,
      { data: periods })).ok()).toBeTruthy()

    // 編輯器:固定用途的格子有名稱欄,填「教學研究」存檔
    await page.goto(`/settings/period-tables/${table.id}`)
    const label = page.getByTestId('pt-cell-label')
    await expect(label).toHaveCount(1)
    await label.locator('input').fill('教學研究')
    await page.screenshot({ path: `${SHOTS}/period-label-editor.png` })
    await page.getByRole('button', { name: '儲存' }).click()
    await expect(page.locator('.n-message')).toContainText('節次表已儲存')

    // 發布一份空課表,課表查詢的班級課表那一格顯示「教學研究」
    const cls = await (await page.request.post(`/api/class-units?semester_id=${sem.id}`, {
      data: { grade: 7, name: '701', track: 'junior_high' },
    })).json()
    expect(cls.id).toBeTruthy()
    const tt = await (await page.request.post(`/api/timetables?semester_id=${sem.id}`,
      { data: { name: '草稿A' } })).json()
    expect((await page.request.post(`/api/timetables/${tt.id}/publish?force=true`)).ok())
      .toBeTruthy()
    await page.goto('/timetable-query')
    await page.getByTestId('tq-view-class').waitFor()
    if (!(await page.locator('.n-tag', { hasText: `${YEAR} 學年度` }).count())) {
      await page.locator('.n-base-selection').first().click()
      await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
    }
    const cellAt = page.locator(`[data-weekday="3"][data-period="${wed.period_no}"]`)
    await expect(cellAt.getByTestId('tg-blocked-label')).toHaveText('教學研究')
    await page.getByTestId('tq-grid').screenshot({ path: `${SHOTS}/period-label-grid.png` })
  } finally {
    await deleteSemesterByYearTerm(page, YEAR, 1)
  }
})
