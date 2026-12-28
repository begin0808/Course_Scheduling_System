import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 15:節次表進階設定(上下課時間、固定用途的格子名稱 v1.9.11、多套節次表、
// 新增節次表自己取名 v1.9.15)。請用 scripts/video/build_video.py period-tables 執行。
// 起點是有國小學期(115-2,seed_elementary.py 建的 301、302、501、502)的示範站。
// 錄影前先把 115-2 複製成「116 學年度第 1 學期」(只帶節次表與基礎資料,不帶課表),
// 在這個沒有課表的學期示範,改節次表才不會碰到已經排好的課。
// 錄完會留下 116-1;要重錄先在「學期與節次表」刪掉它。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const SOURCE = '115 學年度第 2 學期'
const LABEL = '116 學年度第 1 學期'
const NEW_TABLE = '三年級節次表'
// 國小節次表的列:0 早自習、1~4 第一~四節、5 午休、6~8 第五~七節;欄:1~5 = 週一~週五
const ROW = { morning: 0, first: 1, lunch: 5, p6: 7, p7: 8 }
const AFTERNOON = [6, 7, 8]

test.use({ baseURL: BASE })

test('錄影:節次表進階設定', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('period-tables')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  // 準備:115-2 → 116-1(年級不進位,301 仍是三年級)
  const sems = await (await page.request.get('/api/semesters')).json() as { id: number; label: string }[]
  expect(sems.some((s) => s.label === LABEL), `示範站已有 ${LABEL}:請先在頁面上刪掉`).toBeFalsy()
  const src = sems.find((s) => s.label === SOURCE)
  expect(src, `示範站沒有 ${SOURCE}:請先跑 seed_elementary.py`).toBeTruthy()
  const made = await page.request.post(`/api/semesters/${src!.id}/copy`, {
    data: {
      academic_year: 116, term: 1, start_date: '2027-08-30', end_date: '2028-01-19',
      grade_promotion: false, assignments: false, timetable: false,
    },
  })
  expect(made.ok(), await made.text()).toBeTruthy()

  const rows = page.locator('table.period-grid tbody tr')
  const cell = (row: number, weekday: number) => rows.nth(row).locator('td').nth(weekday)
  const setType = async (row: number, weekday: number, type: string) => {
    await d.click(cell(row, weekday).locator('.cell'))
    await d.click(page.locator('.n-base-select-option', { hasText: type }).first())
    await page.waitForTimeout(300)
  }
  const setTime = async (input: ReturnType<typeof page.locator>, value: string) => {
    await d.click(input)
    await input.press('Control+A')
    await input.pressSequentially(value, { delay: 90 })
  }
  const save = async () => {
    await d.click(page.getByRole('button', { name: '儲存' }))
    await expect(page.getByText('節次表已儲存')).toBeVisible({ timeout: 20_000 })
  }
  const card = page.locator('.n-card').filter({ has: page.locator('strong', { hasText: LABEL }) }).first()
  const toCard = async () => {
    await expect(card).toBeVisible({ timeout: 20_000 })
    await card.evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'smooth' }))
    await page.waitForTimeout(600)
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  await d.seg('open', async () => {
    await page.waitForTimeout(500)
    await d.menu('基礎資料', '學期與節次表')
    await toCard()
    await d.click(card.getByRole('button', { name: '編輯節次表' }).first())
    await expect(rows.first()).toBeVisible({ timeout: 20_000 })
  })
  await d.seg('time', async () => {
    const inputs = cell(ROW.first, 0).locator('input')
    await d.point(inputs.nth(0), 800)
    await setTime(inputs.nth(1), '08:40')
    await setTime(inputs.nth(2), '09:20')
  })
  await d.seg('types', async () => {
    await d.click(cell(ROW.first, 3).locator('.cell'))
    await expect(page.locator('.n-base-select-option').first()).toBeVisible()
    await page.waitForTimeout(1800)
    // 選單按 Esc 關不掉:點回原本的「一般課」關閉(內容不變)
    await d.click(page.locator('.n-base-select-option', { hasText: '一般課' }).first())
    await expect(page.locator('.n-base-select-option')).toHaveCount(0)
    await d.point(cell(ROW.morning, 1), 1200)
    await d.point(cell(ROW.lunch, 1), 1200)
  })
  await d.seg('club', async () => {
    for (const r of [ROW.p6, ROW.p7]) {
      await setType(r, 5, '固定用途')
      await d.type(cell(r, 5).getByTestId('pt-cell-label').locator('input'), '社團')
    }
  })
  await d.seg('club-teacher', async () => {
    await d.point(cell(ROW.p6, 5), 1500)
    await d.point(cell(ROW.p7, 5), 1500)
  })
  await d.seg('save', async () => {
    await save()
  })

  const addModal = page.locator('.n-modal').filter({ hasText: '新增節次表' })
  await d.seg('add', async () => {
    await d.click(page.getByRole('button', { name: '返回' }))
    await toCard()
    await d.click(card.getByRole('button', { name: '+ 新增節次表' }))
    await expect(addModal).toBeVisible()
    await d.type(page.getByTestId('pt-add-name').locator('input'), NEW_TABLE)
    await d.point(page.getByTestId('pt-add-source'), 2500)
  })
  await d.seg('edit2', async () => {
    await d.click(page.getByTestId('pt-add-create'))
    await expect(card.getByTestId(`pt-rename-${NEW_TABLE}`)).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(500)
    // 「編輯節次表」和「改名」在同一列:從改名按鈕往上找到那一列
    const line = card.getByTestId(`pt-rename-${NEW_TABLE}`).locator('xpath=../..')
    await d.click(line.getByRole('button', { name: '編輯節次表' }))
    await expect(page.getByRole('heading', { name: `節次表:${NEW_TABLE}` })).toBeVisible({ timeout: 20_000 })
    for (const r of AFTERNOON) await setType(r, 2, '固定用途')
    await save()
  })
  await d.seg('assign', async () => {
    await d.menu('基礎資料', '教師/班級/科目/場地')
    await d.pick(page.locator('.n-select').first(), LABEL)
    await d.click(page.locator('.n-tabs-tab', { hasText: '班級' }))
    const row = page.getByTestId('class-row').filter({ hasText: '301' }).first()
    await expect(row).toBeVisible({ timeout: 20_000 })
    await d.click(row.getByRole('button', { name: '編輯', exact: true }))
    await d.pick(page.getByTestId('class-period-table'), NEW_TABLE)
    await d.click(page.getByTestId('class-save'))
    await expect(row).toContainText(NEW_TABLE, { timeout: 20_000 })
    await d.point(row, 1500)
  })
  await d.seg('outro', async () => {
    await d.card('節次表進階設定', '下一支影片:16 學期中導入課表')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
