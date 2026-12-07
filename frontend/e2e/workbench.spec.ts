import { expect, test } from '@playwright/test'
import type { Locator, Page } from '@playwright/test'
import { deleteSemesterByYearTerm, login } from './helpers'

const YEAR = 126
const SHOTS = 'e2e/screenshots'

// 國中範本可排課節次(period_no):1=早自習、6=午休,其餘為一般課
const SLOTS = [2, 3, 4, 5, 7, 8, 9]
const SUBJECTS = ['國文', '數學', '英文', '自然', '社會', '藝文', '健體']

/** 以 dispatchEvent + 真實 DataTransfer 驅動 HTML5 拖放,才能在「放下前」斷言衝突紅框。 */
async function newDataTransfer(page: Page) {
  return page.evaluateHandle(() => new DataTransfer())
}
async function dragOver(page: Page, source: Locator, target: Locator) {
  const dt = await newDataTransfer(page)
  await source.dispatchEvent('dragstart', { dataTransfer: dt })
  await target.dispatchEvent('dragenter', { dataTransfer: dt })
  return { dt, end: () => source.dispatchEvent('dragend', { dataTransfer: dt }) }
}
async function dragDrop(page: Page, source: Locator, target: Locator) {
  const dt = await newDataTransfer(page)
  await source.dispatchEvent('dragstart', { dataTransfer: dt })
  await target.dispatchEvent('dragenter', { dataTransfer: dt })
  await target.dispatchEvent('drop', { dataTransfer: dt })
}
const cell = (page: Page, weekday: number, period: number) =>
  page.locator(`[data-weekday="${weekday}"][data-period="${period}"]`)

test('排課工作台:衝突紅框、拖放排課、鎖定、拖回移除、Ctrl+Z、三視角一致、排滿歸零', async ({ page }) => {
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })

  // ── 前置(API):學期 + 2 班 + 8 位教師 + 8 科 + 配課 ──
  await deleteSemesterByYearTerm(page, YEAR, 1)
  const sem = await (await page.request.post('/api/semesters', {
    data: { academic_year: YEAR, term: 1, template_key: 'junior_high' },
  })).json()
  const sid = sem.id
  const post = async (url: string, data: object) =>
    (await page.request.post(url, { data })).json()

  const c301 = await post(`/api/class-units?semester_id=${sid}`, { grade: 3, name: '301', track: 'junior_high' })
  const c302 = await post(`/api/class-units?semester_id=${sid}`, { grade: 3, name: '302', track: 'junior_high' })

  // 王師教 301 國文,同時教 302 數學二(用來製造教師衝突)
  const wang = await post(`/api/teachers?semester_id=${sid}`, { name: '王師' })
  const others = []
  for (let i = 1; i < SUBJECTS.length; i++) {
    others.push(await post(`/api/teachers?semester_id=${sid}`, { name: `師${i}` }))
  }
  const teacherOf = (i: number) => (i === 0 ? wang : others[i - 1])

  const aIds: number[] = []
  for (let i = 0; i < SUBJECTS.length; i++) {
    const s = await post(`/api/subjects?semester_id=${sid}`, { name: SUBJECTS[i] })
    const a = await post(`/api/assignments?semester_id=${sid}`, {
      class_id: c301.id, subject_id: s.id, periods_per_week: 5,
      teachers: [{ teacher_id: teacherOf(i).id, is_lead: true }], block_rules: [],
    })
    aIds.push(a.id)
  }
  const s302 = await post(`/api/subjects?semester_id=${sid}`, { name: '數學二' })
  const a302 = await post(`/api/assignments?semester_id=${sid}`, {
    class_id: c302.id, subject_id: s302.id, periods_per_week: 5,
    teachers: [{ teacher_id: wang.id, is_lead: true }], block_rules: [],
  })

  // ── 進入工作台(v1.8.4 起進來不會自動建草稿,先用 API 建好)──
  await post(`/api/timetables?semester_id=${sid}`, { name: '草稿A' })
  await page.goto('/scheduling/workbench')
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 35 節')

  // 取得草稿 id,並讓王師在 302 班的週五第七節(period_no 9)先有課
  const tts = await (await page.request.get(`/api/timetables?semester_id=${sid}`)).json()
  const ttId = tts[0].id
  await page.request.post(`/api/timetables/${ttId}/entries`, {
    data: { course_assignment_id: a302.id, weekday: 5, period_no: 9, span: 1 },
  })
  await page.reload()
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()

  // ── ① 衝突紅框:拖 301 國文(王師)到週五第七節 ──
  const tray國文 = page.getByTestId('wb-tray-國文')
  const conflictCell = cell(page, 5, 9)
  const drag = await dragOver(page, tray國文, conflictCell)
  await expect(conflictCell).toHaveClass(/is-conflict/)
  await expect(conflictCell).toContainText('教師王師')
  // 該格在寬表右側,整頁截圖看不到 → 直接截該格元素以便人工檢視紅框與原因
  await conflictCell.screenshot({ path: `${SHOTS}/wb-1-conflict-cell.png` })
  await page.screenshot({ path: `${SHOTS}/wb-1-conflict.png` })
  await drag.end()

  // ── ② 可放綠框 + 放入:週一第一節(period_no 2)──
  const okCell = cell(page, 1, 2)
  const d2 = await dragOver(page, tray國文, okCell)
  await expect(okCell).toHaveClass(/is-droppable/)
  await okCell.dispatchEvent('drop', { dataTransfer: d2.dt })
  await expect(okCell).toContainText('國文')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 34 節')
  await page.screenshot({ path: `${SHOTS}/wb-2-placed.png` })

  // ── ③ Ctrl+Z 復原 ──
  await page.keyboard.press('Control+z')
  await expect(okCell).not.toContainText('國文')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 35 節')

  // 重新放入供後續步驟使用
  await dragDrop(page, page.getByTestId('wb-tray-國文'), okCell)
  await expect(okCell).toContainText('國文')

  // ── ④ 點卡片鎖定 → 不可拖曳;再點解鎖 ──
  const card = okCell.locator('.tg-card')
  await card.click()
  await expect(okCell.locator('.tg-lock')).toBeVisible()
  await expect(card).toHaveAttribute('draggable', 'false')
  await card.click()
  await expect(okCell.locator('.tg-lock')).toHaveCount(0)
  await expect(card).toHaveAttribute('draggable', 'true')

  // ── ④-2 已排的課全部鎖定(v1.7.8):整份草稿一起鎖(含 302 那一格);Ctrl+Z 全部解開 ──
  const lockAll = page.getByTestId('wb-lock-all')
  await expect(lockAll).toContainText('2 格')
  await lockAll.click()
  await expect(okCell.locator('.tg-lock')).toBeVisible()
  await expect(lockAll).toBeDisabled()
  const locked = await (await page.request.get(`/api/timetables?semester_id=${sid}`)).json()
  expect(locked[0].locked_count).toBe(2)
  await page.screenshot({ path: `${SHOTS}/wb-2b-lock-all.png` })
  await page.keyboard.press('Control+z')
  await expect(okCell.locator('.tg-lock')).toHaveCount(0)
  await expect(lockAll).toContainText('2 格')
  await expect(page.getByTestId('wb-unlock-all')).toBeDisabled()

  // ── ⑤ 拖回未排清單 → 移除 ──
  await dragDrop(page, card, page.getByTestId('wb-tray'))
  await expect(okCell).not.toContainText('國文')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 35 節')

  // ── ⑥ 排完整班:其餘經 API 依計畫排入(每科一天一節,不觸發 H2/H10)──
  for (let i = 0; i < SUBJECTS.length; i++) {
    for (let d = 1; d <= 5; d++) {
      const r = await page.request.post(`/api/timetables/${ttId}/entries`, {
        data: { course_assignment_id: aIds[i], weekday: d, period_no: SLOTS[i], span: 1 },
      })
      expect(r.status(), `${SUBJECTS[i]} 週${d} 節次${SLOTS[i]}`).toBe(201)
    }
  }
  await page.reload()
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR} 學年度第 1 學期` }).click()

  // 未排清單歸零(驗收①)
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 0 節')
  await expect(page.getByTestId('wb-tray-empty')).toBeVisible()
  await page.screenshot({ path: `${SHOTS}/wb-3-full.png` })

  // ── ⑦ 三視角一致(驗收②):班級視角排的課,教師視角立即可見 ──
  await page.getByTestId('wb-view-teacher').click()
  await page.getByTestId('wb-teacher').click()
  await page.locator('.n-base-select-option', { hasText: '王師' }).first().click()
  // 王師:301 國文(週一~週五第一節)+ 302 數學二(週五第七節)
  await expect(cell(page, 1, 2)).toContainText('國文')
  await expect(cell(page, 5, 9)).toContainText('數學二')
  await page.screenshot({ path: `${SHOTS}/wb-4-teacher-view.png` })

  await deleteSemesterByYearTerm(page, YEAR, 1)
})

/**
 * #8:未排課務清單超過一個畫面高度時,捲到底部的卡片拖不進課表格。
 * 原因是清單跟著整頁變長,捲到底部時左側課表格已經被捲出畫面,沒有可以放開的目標。
 * 修法是清單限高自己捲動 + 卡片 sticky,課表格永遠留在畫面上。
 */
const YEAR_TRAY = 152

test('排課工作台:未排課務很多時,清單自己捲動,最底下的卡片仍拖得進課表', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await page.setViewportSize({ width: 1280, height: 720 })

  await deleteSemesterByYearTerm(page, YEAR_TRAY, 1)
  const sem = await (await page.request.post('/api/semesters', {
    data: { academic_year: YEAR_TRAY, term: 1, template_key: 'junior_high' },
  })).json()
  const sid = sem.id
  const post = async (url: string, data: object) =>
    (await page.request.post(url, { data })).json()

  // 一個班、12 筆各 1 節的課務:卡片數量穩定超過一個畫面高度
  const klass = await post(`/api/class-units?semester_id=${sid}`,
    { grade: 3, name: '301', track: 'junior_high' })
  const names = ['甲科', '乙科', '丙科', '丁科', '戊科', '己科',
    '庚科', '辛科', '壬科', '癸科', '子科', '丑科']
  for (const name of names) {
    const subject = await post(`/api/subjects?semester_id=${sid}`, { name })
    const teacher = await post(`/api/teachers?semester_id=${sid}`, { name: `${name}師` })
    await post(`/api/assignments?semester_id=${sid}`, {
      class_id: klass.id, subject_id: subject.id, periods_per_week: 1,
      teachers: [{ teacher_id: teacher.id, is_lead: true }], block_rules: [],
    })
  }
  await post(`/api/timetables?semester_id=${sid}`, { name: '草稿A' })

  await page.goto('/scheduling/workbench')
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR_TRAY} 學年度第 1 學期` }).click()
  const trayList = page.getByTestId('wb-tray-list')
  await expect(trayList).toBeVisible()
  await expect(page.getByTestId(`wb-tray-${names[0]}`)).toBeVisible()

  // ① 清單自己有捲軸(不是把整頁撐長)
  const scrollable = await trayList.evaluate((el) => el.scrollHeight > el.clientHeight + 1)
  expect(scrollable, '課務多時清單應該自己捲動').toBeTruthy()

  // ② 捲到清單底部之後,左側課表格仍在畫面內
  await trayList.evaluate((el) => { el.scrollTop = el.scrollHeight })
  const last = page.getByTestId(`wb-tray-${names[names.length - 1]}`)
  await expect(last).toBeInViewport()
  const target = cell(page, 3, SLOTS[0])
  await expect(target).toBeInViewport()

  // ③ 最底下那張卡片拖得進課表格
  await dragDrop(page, last, target)
  await expect(target).toContainText(names[names.length - 1])

  await deleteSemesterByYearTerm(page, YEAR_TRAY, 1)
})

/**
 * 年級檢視(v1.7.3,LINE 社群老師):同一年級各班的課表並排,科任老師同時教好幾個班時一起看。
 * 每一班的課只能排進自己的課表;拖到別班會寫出是哪一班的課。
 */
const YEAR_GRADE = 190

test('排課工作台:年級檢視並排各班課表,拖進自己班、別班擋下、衝堂照常檢查', async ({ page }) => {
  test.setTimeout(120_000)
  await login(page)
  await page.request.patch('/api/wizard/state', { data: { completed: true } })
  await page.setViewportSize({ width: 1600, height: 900 })

  await deleteSemesterByYearTerm(page, YEAR_GRADE, 1)
  const sem = await (await page.request.post('/api/semesters', {
    data: { academic_year: YEAR_GRADE, term: 1, template_key: 'junior_high' },
  })).json()
  const sid = sem.id
  const post = async (url: string, data: object) =>
    (await page.request.post(url, { data })).json()

  const c201 = await post(`/api/class-units?semester_id=${sid}`, { grade: 2, name: '201', track: 'junior_high' })
  const c301 = await post(`/api/class-units?semester_id=${sid}`, { grade: 3, name: '301', track: 'junior_high' })
  const c302 = await post(`/api/class-units?semester_id=${sid}`, { grade: 3, name: '302', track: 'junior_high' })
  const fang = await post(`/api/teachers?semester_id=${sid}`, { name: '方師' })
  const lin = await post(`/api/teachers?semester_id=${sid}`, { name: '林師' })
  const music = await post(`/api/subjects?semester_id=${sid}`, { name: '音樂' })
  const chinese = await post(`/api/subjects?semester_id=${sid}`, { name: '國文' })
  const assign = (classId: number, subjectId: number, teacherId: number, n: number) =>
    post(`/api/assignments?semester_id=${sid}`, {
      class_id: classId, subject_id: subjectId, periods_per_week: n,
      teachers: [{ teacher_id: teacherId, is_lead: true }], block_rules: [],
    })
  // 方師教 301、302 兩班音樂(用來看跨班衝堂);二年級的課不該出現在三年級
  await assign(c301.id, chinese.id, lin.id, 5)
  await assign(c301.id, music.id, fang.id, 2)
  await assign(c302.id, music.id, fang.id, 2)
  await assign(c201.id, chinese.id, lin.id, 5)
  await post(`/api/timetables?semester_id=${sid}`, { name: '草稿A' })

  await page.goto('/scheduling/workbench')
  await page.locator('.n-base-selection').first().click()
  await page.locator('.n-base-select-option', { hasText: `${YEAR_GRADE} 學年度第 1 學期` }).click()
  await expect(page.getByTestId('wb-class')).toBeVisible()

  // ── ① 切到年級、選三年級:301、302 並排,201 不出現 ──
  await page.getByTestId('wb-mode-grade').click()
  await page.getByTestId('wb-grade').click()
  await page.locator('.n-base-select-option', { hasText: '3 年級' }).click()
  const b301 = page.getByTestId('wb-board-301')
  const b302 = page.getByTestId('wb-board-302')
  await expect(b301).toBeVisible()
  await expect(b302).toBeVisible()
  await expect(page.getByTestId('wb-board-201')).toHaveCount(0)
  // 寬螢幕一排兩班
  const [box1, box2] = [await b301.boundingBox(), await b302.boundingBox()]
  expect(Math.abs(box1!.y - box2!.y), '301、302 應該並排在同一列').toBeLessThan(2)
  // 未排課務只有三年級:國文 5 + 音樂 2 + 音樂 2
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 9 節')
  const music301 = page.getByTestId('wb-tray-音樂').filter({ hasText: '301' })
  const music302 = page.getByTestId('wb-tray-音樂').filter({ hasText: '302' })
  await expect(music301).toContainText('301 · 方師 · 剩 2 節')

  // ── ② 301 音樂拖進 301 週一第一節 ──
  const at = (board: Locator, w: number, p: number) =>
    board.locator(`[data-weekday="${w}"][data-period="${p}"]`)
  await dragDrop(page, music301, at(b301, 1, 2))
  await expect(at(b301, 1, 2)).toContainText('音樂')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 8 節')

  // ── ③ 302 音樂拖到 302 同一節:方師衝堂,紅框只出現在 302 那張 ──
  const d1 = await dragOver(page, music302, at(b302, 1, 2))
  await expect(at(b302, 1, 2)).toHaveClass(/is-conflict/)
  await expect(at(b302, 1, 2)).toContainText('方師')
  await expect(b302).toHaveClass(/is-target/)
  await expect(b301).toHaveClass(/is-other/)
  await page.screenshot({ path: `${SHOTS}/wb-grade-1-conflict.png` })
  await d1.end()

  // ── ④ 302 音樂拖到 301 的空格:寫出是 302 的課,放下也不會排進去 ──
  const wrong = at(b301, 1, 3)
  const d2 = await dragOver(page, music302, wrong)
  await expect(wrong).toHaveClass(/is-conflict/)
  await expect(wrong).toContainText('這是 302 的課')
  await wrong.dispatchEvent('drop', { dataTransfer: d2.dt })
  await expect(page.getByText('這是 302 的課,請排進那一班的課表')).toBeVisible()
  await expect(wrong).not.toContainText('音樂')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 8 節')

  // ── ⑤ 302 音樂拖進 302 週一第二節:排得進去 ──
  await dragDrop(page, music302, at(b302, 1, 3))
  await expect(at(b302, 1, 3)).toContainText('音樂')
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 7 節')

  // ── ⑥ 搜尋老師:只留方師的課;剩餘節數仍算整個年級 ──
  await page.getByTestId('wb-tray-search').locator('input').fill('方師')
  await expect(page.getByTestId('wb-tray-國文')).toHaveCount(0)
  await expect(page.getByTestId('wb-tray-音樂')).toHaveCount(2)
  await expect(page.getByTestId('wb-remaining')).toHaveText('剩 7 節')
  await page.screenshot({ path: `${SHOTS}/wb-grade-2-search.png`, fullPage: true })

  // ── ⑦ 手機寬度:各班改成上下排列 ──
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(async () => {
    const [m1, m2] = [await b301.boundingBox(), await b302.boundingBox()]
    expect(m2!.y).toBeGreaterThan(m1!.y + m1!.height - 1)
  }).toPass()
  await page.screenshot({ path: `${SHOTS}/wb-grade-3-mobile.png`, fullPage: true })
  await page.setViewportSize({ width: 1600, height: 900 })

  // ── ⑧ 切回單班:只看一班,未排課務也只算這一班 ──
  await page.getByTestId('wb-mode-single').click()
  await expect(page.getByTestId('wb-boards')).toHaveCount(0)
  await expect(page.getByTestId('wb-class')).toBeVisible()

  await deleteSemesterByYearTerm(page, YEAR_GRADE, 1)
})
