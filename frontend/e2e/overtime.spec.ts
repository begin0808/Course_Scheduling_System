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
    // 沒人在課表上標過超鐘點節次(v1.9.9):不列「課表指定的節次」
    await expect(row.getByTestId('overtime-slots')).toHaveCount(0)
    // 預設九年級畢業:剩 2 節,少 4 節(最後一欄是畢業後)
    await expect(row.locator('td').last()).toContainText('2')
    await expect(row.locator('td').last()).toContainText('少 4')

    // 改成八年級畢業:只少標在 801 的 2 節
    const grad = page.getByTestId('overtime-grad')
    // 多選:點已選的選項是取消
    await grad.click()
    await page.locator('.n-base-select-option', { hasText: '國中 9 年級' }).click()
    await page.locator('.n-base-select-option', { hasText: '國中 8 年級' }).click()
    await page.keyboard.press('Escape')
    await expect(row).toContainText('801 超鐘英語 2 節(畢業班)')
    await expect(row.locator('td').last()).toContainText('少 2')

    const [file] = await Promise.all([
      page.waitForEvent('download'),
      page.getByTestId('overtime-export').click(),
    ])
    expect(file.suggestedFilename()).toContain('超鐘點明細')
  } finally {
    await deleteSemesterByYearTerm(page, YEAR, 1)
  }
})

/**
 * 課表上指定超鐘點節次(v1.9.7,FB 老師提問):課表排定後,由超鐘點老師指定週課表哪幾節
 * 是固定超鐘點,課表上標「(超)」。組長在課表查詢的教師課表點格子標記;連堂每一節分開標。
 *
 * 指定王師應授 1 節、配 701 國文 2 節(連堂,週一第一、二節)+ 702 國文 1 節(週二第一節)
 * → 超鐘點 2 節。標週一第二節與週二第一節。
 */
const YEAR2 = 192

test('課表上指定超鐘點節次:教師課表點格子標「超」、連堂分開標、可以鎖定,配課頁看得到標在哪', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await deleteSemesterByYearTerm(page, YEAR2, 1)
  const sem = await post(page, '/api/semesters', {
    academic_year: YEAR2, term: 1, template_key: 'junior_high',
  })

  try {
    const q = `?semester_id=${sem.id}`
    const subj = (await post(page, `/api/subjects${q}`, { name: '指定國文' })).id
    const teacher = (await post(page, `/api/teachers${q}`, {
      name: '指定王師', base_periods: 1, subject_ids: [subj],
    })).id
    const c701 = await post(page, `/api/class-units${q}`, { grade: 7, name: '701', track: 'junior_high' })
    const c702 = await post(page, `/api/class-units${q}`, { grade: 7, name: '702', track: 'junior_high' })
    const a701 = await post(page, `/api/assignments${q}`, {
      class_id: c701.id, subject_id: subj, periods_per_week: 2,
      teachers: [{ teacher_id: teacher, is_lead: true }],
      block_rules: [{ block_size: 2, count_per_week: 1 }],
    })
    const a702 = await post(page, `/api/assignments${q}`, {
      class_id: c702.id, subject_id: subj, periods_per_week: 1,
      teachers: [{ teacher_id: teacher, is_lead: true }], block_rules: [],
    })
    const periods: { weekday: number; name: string; period_no: number }[] =
      (await (await page.request.get(`/api/class-units/${c701.id}/period-table`)).json()).periods
    const at = (wd: number, name: string) =>
      periods.find((p) => p.weekday === wd && p.name === name)!.period_no
    const mon1 = at(1, '第一節')
    const mon2 = at(1, '第二節')
    const tue1 = at(2, '第一節')
    const tt = await post(page, `/api/timetables${q}`, { name: '草稿A' })
    await post(page, `/api/timetables/${tt.id}/entries`,
      { course_assignment_id: a701.id, weekday: 1, period_no: mon1, span: 2 })
    await post(page, `/api/timetables/${tt.id}/entries`,
      { course_assignment_id: a702.id, weekday: 2, period_no: tue1, span: 1 })
    expect((await page.request.post(`/api/timetables/${tt.id}/publish?force=true`)).ok()).toBeTruthy()

    await page.goto('/timetable-query')
    await page.getByTestId('tq-view-class').waitFor()
    if (!(await page.locator('.n-tag', { hasText: `${YEAR2} 學年度` }).count())) {
      await page.locator('.n-base-selection').first().click()
      await page.locator('.n-base-select-option', { hasText: `${YEAR2} 學年度第 1 學期` }).click()
    }
    await page.getByTestId('tq-view-teacher').click()
    await page.getByTestId('tq-teacher').click()
    await page.locator('.n-base-select-option', { hasText: '指定王師' }).last().click()

    // 學期裡還沒人標過(v1.9.9):只有標記按鈕,不顯示「還差幾節」與鎖定
    const status = page.getByTestId('ot-status')
    await expect(page.getByTestId('ot-toggle')).toBeVisible()
    await expect(status).toHaveCount(0)
    await expect(page.getByTestId('ot-lock')).toHaveCount(0)
    await page.getByTestId('ot-toggle').click()
    await expect(status).toContainText('超鐘點 2 節,課表已標 0 節,還差 2 節')
    // 標記模式:連堂拆成兩張卡片,點第二節與週二第一節
    const card = (wd: number, p: number) =>
      page.locator(`[data-weekday="${wd}"][data-period="${p}"] .tg-card`)
    await expect(card(1, mon1)).toHaveCount(1)
    await expect(card(1, mon2)).toHaveCount(1)
    await card(1, mon2).click()
    await expect(status).toContainText('課表已標 1 節')
    await card(2, tue1).click()
    await expect(status).toContainText('超鐘點 2 節,課表已標 2 節')
    await expect(status).not.toContainText('還差')
    await expect(card(1, mon2)).toHaveAttribute('data-mark', 'selected')
    await expect(card(1, mon1)).toHaveAttribute('data-mark', 'movable')
    await page.getByTestId('tq-grid').screenshot({ path: 'e2e/screenshots/overtime-slots-marking.png' })
    await page.getByTestId('ot-toggle').click()

    // 一般檢視:連堂只標了第二節,標籤寫出是哪一節;重新整理後仍在
    await page.reload()
    await page.getByTestId('tq-view-class').waitFor()
    if (!(await page.locator('.n-tag', { hasText: `${YEAR2} 學年度` }).count())) {
      await page.locator('.n-base-selection').first().click()
      await page.locator('.n-base-select-option', { hasText: `${YEAR2} 學年度第 1 學期` }).click()
    }
    await page.getByTestId('tq-view-teacher').click()
    await page.getByTestId('tq-teacher').click()
    await page.locator('.n-base-select-option', { hasText: '指定王師' }).last().click()
    await expect(card(1, mon1).getByTestId('tg-badge')).toHaveText('超 第二節')
    await expect(card(2, tue1).getByTestId('tg-badge')).toHaveText('超')
    await expect(page.getByTestId('ot-changed')).toContainText('最後修改:')

    // v1.9.8 鎖定:鎖定後不能標記,要改先解鎖
    await page.getByTestId('ot-lock').click()
    await page.locator('.n-popconfirm').getByRole('button', { name: '確定' }).click()
    await expect(page.getByTestId('ot-locked')).toContainText('鎖定')
    await expect(page.getByTestId('ot-toggle')).toHaveCount(0)
    await expect(page.getByTestId('ot-unlock')).toBeVisible()
    await page.getByTestId('ot-bar').screenshot({ path: 'e2e/screenshots/overtime-slots-locked.png' })

    // 配課頁的超鐘點明細寫出課表指定的節次
    await page.goto('/scheduling/assignments')
    await page.locator('.n-base-selection').first().click()
    await page.locator('.n-base-select-option', { hasText: `${YEAR2} 學年度第 1 學期` }).click()
    await page.getByTestId('overtime-open').click()
    const row = page.getByTestId('overtime-row').filter({ hasText: '指定王師' })
    await expect(row.getByTestId('overtime-slots')).toHaveText('週一第二節、週二第一節')
    await expect(page.getByTestId('overtime-locked')).toContainText('課表指定的節次已於')
  } finally {
    await deleteSemesterByYearTerm(page, YEAR2, 1)
  }
})
