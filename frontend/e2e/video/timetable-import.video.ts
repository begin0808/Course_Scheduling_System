import path from 'node:path'
import { expect, test } from '@playwright/test'
import { loginAsAdmin } from '../demo-school'
import { Director, loadScript } from './director'

// 操作示範影片 16:學期中導入課表(v1.9.12 匯入已排好的課表)。
// 請用 scripts/video/build_video.py timetable-import 執行。
// 起點是有已發布國中課表(115-1,701~703)的示範站。錄影前先把 115-1 複製成「116 學年度第 2 學期」
// (只帶節次表與基礎資料,不帶配課、課表),當作「科目、教師、班級已經匯好」的學校;
// 講稿 fixtures 的 timetable.xlsx 是 115-1 已發布課表一節一列的內容(就是「原本的課表」)。
// 錄完會留下 116-2 與它發布的「匯入課表」;要重錄先在「學期與節次表」刪掉 116-2。

const OUT = process.env.VIDEO_OUT ?? ''
const BASE = process.env.E2E_BASE_URL || 'http://localhost:8120'
const SIZE = { width: 1280, height: 720 }
const SOURCE = '115 學年度第 1 學期'
const LABEL = '116 學年度第 2 學期'
const DRAFT = '匯入課表'

test.use({ baseURL: BASE })

test('錄影:學期中導入課表', async ({ browser }) => {
  test.setTimeout(600_000)
  expect(OUT, '請用 scripts/video/build_video.py 執行').toBeTruthy()
  const script = loadScript('timetable-import')
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: SIZE, recordVideo: { dir: OUT, size: SIZE }, locale: 'zh-TW',
  })
  const page = await ctx.newPage()
  const d = new Director(page, OUT)
  d.markStart()
  await Director.setup(page)
  await loginAsAdmin(page)

  // 準備:115-1 → 116-2(年級不進位,班名與課表檔一致)
  const sems = await (await page.request.get('/api/semesters')).json() as { id: number; label: string }[]
  expect(sems.some((s) => s.label === LABEL), `示範站已有 ${LABEL}:請先在頁面上刪掉`).toBeFalsy()
  const src = sems.find((s) => s.label === SOURCE)
  expect(src, `示範站沒有 ${SOURCE}`).toBeTruthy()
  const made = await page.request.post(`/api/semesters/${src!.id}/copy`, {
    data: {
      academic_year: 116, term: 2, start_date: '2028-02-14', end_date: '2028-06-30',
      grade_promotion: false, assignments: false, timetable: false,
    },
  })
  expect(made.ok(), await made.text()).toBeTruthy()

  // 各頁預設選今天所在的學期(115-1):每頁都明確選 116-2
  const semester = async () => {
    const sel = page.locator('.n-select').first()
    await expect(sel).toBeVisible({ timeout: 20_000 })
    if (!((await sel.textContent()) ?? '').includes(LABEL)) await d.pick(sel, LABEL)
    await page.waitForLoadState('networkidle')
  }

  await d.sync()
  await d.seg('intro', async () => {
    await d.card(script.title, script.subtitle)
  })
  await page.goto('/')
  await page.waitForLoadState('networkidle')

  await d.seg('base', async () => {
    await page.waitForTimeout(500)
    await d.menu('基礎資料', '教師/班級/科目/場地')
    await semester()
    await expect(page.getByTestId('teacher-row').first()).toBeVisible({ timeout: 20_000 })
    await d.point(page.getByTestId('teacher-row').first(), 1200)
    await d.click(page.locator('.n-tabs-tab', { hasText: '班級' }).first())
    await expect(page.getByTestId('class-row').first()).toBeVisible({ timeout: 20_000 })
    await d.point(page.getByTestId('class-row').first(), 1000)
  })
  await d.seg('open', async () => {
    await d.click(page.locator('.n-tabs-tab', { hasText: '批次匯入' }).first())
    await d.click(page.locator('.n-radio-button', { hasText: '課表' }).first())
    await expect(page.getByTestId('import-timetable-hint')).toBeVisible()
    await d.point(page.getByTestId('import-timetable-hint'), 1500)
    await d.click(page.getByRole('button', { name: /下載「課表」範本/ }))
  })
  await d.seg('sheet', async () => {
    await d.sheet(script.fixtures!['timetable.xlsx'])
  })
  const ok = page.getByTestId('import-ok')
  await d.seg('upload', async () => {
    await d.hideSheet()
    const [chooser] = await Promise.all([
      page.waitForEvent('filechooser'),
      d.click(page.getByRole('button', { name: '選擇檔案' })),
    ])
    await chooser.setFiles(path.join(OUT, 'timetable.xlsx'))
    await page.waitForTimeout(500)
    await d.click(page.getByRole('button', { name: '開始匯入' }))
    await expect(ok).toBeVisible({ timeout: 30_000 })
  })
  await d.seg('result', async () => {
    // 說明在頁面最下方,會被字幕擋住:下方先留一點空白,才捲得到畫面中間
    const notes = page.getByTestId('import-notes')
    await notes.evaluate((e) => { (e.parentElement as HTMLElement).style.paddingBottom = '240px' })
    await notes.evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'smooth' }))
    await page.waitForTimeout(600)
    await d.point(ok, 1500)
    await d.point(page.getByTestId('import-notes'), 2500)
  })
  await d.seg('check', async () => {
    await d.menu('排課作業', '排課工作台')
    await semester()
    await expect(page.getByTestId('wb-tray')).toBeVisible({ timeout: 20_000 })
    const draftSel = page.locator('.n-select').filter({ hasText: /草稿|匯入課表/ }).first()
    if (!((await draftSel.textContent()) ?? '').includes(DRAFT)) await d.pick(draftSel, DRAFT)
    await d.click(page.getByTestId('wb-mode-grade'))
    await expect(page.getByTestId('wb-board-701')).toBeVisible({ timeout: 20_000 })
    await page.waitForTimeout(800)
    await d.point(page.getByTestId('wb-boards'), 2000)
  })
  const row = page.getByTestId(`v-row-${DRAFT}`)
  await d.seg('publish', async () => {
    await d.menu('排課作業', '版本與發布')
    await semester()
    await expect(row).toBeVisible({ timeout: 20_000 })
    await d.click(row.getByTestId('v-publish'))
    const force = page.getByTestId('v-force-publish')
    await expect(page.getByTestId(`v-status-${DRAFT}`).filter({ hasText: '已發布' }).or(force)).toBeVisible()
    if (await force.isVisible()) await d.click(force)
    await expect(page.getByTestId(`v-status-${DRAFT}`)).toHaveText('已發布', { timeout: 20_000 })
    await d.point(page.getByTestId(`v-status-${DRAFT}`), 1200)
  })
  await d.seg('outro', async () => {
    await d.card('學期中導入課表', '之後的請假與調代課,請看影片 04、05')
  })

  d.save()
  const video = page.video()
  await ctx.close()
  await video?.saveAs(`${OUT}/screen.webm`)
})
