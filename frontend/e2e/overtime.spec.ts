import { expect, test } from '@playwright/test'
import type { Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

/**
 * 超鐘點明細與畢業試算(v1.7.7,組長問卷)。
 *
 * 年級由高到低、同一班先標滿:超鐘王師應授 6、配 701/801/901 英語各 4 節,
 * 超 6 節 → 901 標 4 節、801 標 2 節。九年級畢業後剩 2 節;改選八年級,只少 801 那 2 節。
 */
const YEAR = 189

const post = async (page: Page, url: string, data: object) => {
  const r = await page.request.post(url, { data })
  expect(r.ok(), `${url} -> ${r.status()} ${await r.text()}`).toBeTruthy()
  return r.json()
}

test('超鐘點明細:年級高的班先標、同一班先標滿,選畢業年級試算畢業後剩幾節,可匯出 Excel', async ({ page }) => {
  test.setTimeout(90_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high',
  })

  try {
    const q = `?semester_id=${sem.id}`
    const subj = (await post(page, `/api/subjects${q}`, { name: '超鐘英語' })).id
    const teacher = (await post(page, `/api/teachers${q}`, {
      name: '超鐘王師', base_periods: 6, subject_ids: [subj],
    })).id
    for (const [name, grade] of [['701', 7], ['801', 8], ['901', 9]] as const) {
      const c = await post(page, `/api/class-units${q}`, { grade, name, track: 'junior_high' })
      await post(page, `/api/assignments${q}`, {
        class_id: c.id, subject_id: subj, periods_per_week: 4,
        teachers: [{ teacher_id: teacher, is_lead: true }], block_rules: [],
      })
    }

    await page.goto('/scheduling/assignments')
    await page.locator('.n-base-selection').first().click()
    await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
    await expect(page.getByTestId('teacher-load')).toContainText('+6 超鐘點')

    await page.getByTestId('overtime-open').click()
    const row = page.getByTestId('overtime-row').filter({ hasText: '超鐘王師' })
    await expect(row).toContainText('901 超鐘英語 4 節(畢業班)、801 超鐘英語 2 節')
    // 預設九年級畢業:剩 2 節,少 4 節
    await expect(row.locator('td').nth(5)).toContainText('2')
    await expect(row.locator('td').nth(5)).toContainText('少 4')

    // 改成八年級畢業:只少標在 801 的 2 節
    const grad = page.getByTestId('overtime-grad')
    // 多選:點已選的選項是取消
    await grad.click()
    await page.locator('.n-base-select-option', { hasText: '國中 9 年級' }).click()
    await page.locator('.n-base-select-option', { hasText: '國中 8 年級' }).click()
    await page.keyboard.press('Escape')
    await expect(row).toContainText('801 超鐘英語 2 節(畢業班)')
    await expect(row.locator('td').nth(5)).toContainText('少 2')

    const [file] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('overtime-export').click(),
    ])
    expect(file.suggestedFilename()).toContain('超鐘點明細')
  } finally {
    await deleteSemesterByYearTerm(page, YEAR, 1)
  }
})
