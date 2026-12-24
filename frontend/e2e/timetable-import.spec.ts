import { expect, test } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import { deleteSemesterByYearTerm, login } from './helpers'

/**
 * v1.9.12 學期中導入:把已經排好的課表一節一列匯入。
 * 匯成一份草稿「匯入課表」、全部鎖定,配課自動產生;同一位老師同一時段兩個班,後面那一節不排、列出來。
 * fixtures/timetable_import.xlsx:701 週一 1、2 節,週二 1 節;702 週一 1 節(王小明撞 701)、2 節。
 */
const YEAR = 195 // 專用測試學年度
const SHOTS = 'e2e/screenshots'

test('匯入已排好的課表:建立鎖定的草稿、配課自動產生、撞堂的那一節列出來', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR, 1)

  const post = async (url: string, data: object) => (await page.request.post(url, { data })).json()
  const sem = await post('/api/semesters', {
    academic_year: YEAR, term: 1, template_key: 'junior_high',
  })
  const sid = sem.id
  const subjects = await (await page.request.get(`/api/subjects?semester_id=${sid}`)).json()
  for (const name of ['國文', '數學']) {
    if (!subjects.some((s: { name: string }) => s.name === name)) {
      await post(`/api/subjects?semester_id=${sid}`, { name })
    }
  }
  for (const name of ['701', '702']) {
    await post(`/api/class-units?semester_id=${sid}`, { grade: 7, name, track: 'junior_high' })
  }
  for (const name of ['王小明', '李小華']) {
    await post(`/api/teachers?semester_id=${sid}`, { name, base_periods: 20 })
  }

  await page.goto('/basedata')
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
  await page.locator('.n-tabs-tab', { hasText: '批次匯入' }).click()
  await page.locator('.n-radio-button', { hasText: '課表' }).click()
  await expect(page.getByTestId('import-timetable-hint')).toContainText('一節一列')

  const file = fileURLToPath(new URL('./fixtures/timetable_import.xlsx', import.meta.url))
  await page.locator('input[type="file"]').setInputFiles(file)
  await page.getByRole('button', { name: '開始匯入' }).click()
  await expect(page.getByTestId('import-ok')).toContainText('排入 4 節課')
  const notes = page.getByTestId('import-notes')
  await expect(notes).toContainText('已建立草稿「匯入課表」')
  await expect(notes).toContainText('王小明老師同一時段已經在 701 上課')
  await page.screenshot({ path: `${SHOTS}/import-timetable.png` })

  const tts = await (await page.request.get(`/api/timetables?semester_id=${sid}`)).json()
  const draft = tts.find((t: { name: string }) => t.name === '匯入課表')
  expect(draft?.status).toBe('draft')
  const full = await (await page.request.get(`/api/timetables/${draft.id}`)).json()
  expect(full.entries).toHaveLength(4)
  expect(full.entries.every((e: { locked: boolean }) => e.locked)).toBe(true)

  await deleteSemesterByYearTerm(page, YEAR, 1)
})
