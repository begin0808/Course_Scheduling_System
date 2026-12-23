#!/usr/bin/env node
// 把教學組長操作手冊(docs/index.html)印成 A4 PDF。
//
// 用意:老師想下載、列印整本手冊。PDF 不放進 repo(每次改手冊都會多一份好幾 MB 的檔案),
// 而是由 .github/workflows/manual-pdf.yml 產生後掛在 GitHub Release 上;
// 手冊開頭的「下載 PDF 版」連到 releases/latest/download/,永遠是最新的一份。
//
// 用法(需要先在 frontend/ 執行過 npm ci 與 npx playwright install chromium):
//   node scripts/build_manual_pdf.mjs [輸出路徑]
// 預設輸出 dist-manual/Course_Scheduling_System-manual.pdf

import { createRequire } from 'node:module'
import { mkdirSync, readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const repo = resolve(dirname(fileURLToPath(import.meta.url)), '..')
// playwright 裝在 frontend/node_modules(e2e 測試用的那一份),從那裡載入
const require = createRequire(resolve(repo, 'frontend', 'package.json'))
const { chromium } = require('playwright')

const src = resolve(repo, 'docs', 'index.html')
const out = resolve(process.argv[2] ?? resolve(repo, 'dist-manual', 'Course_Scheduling_System-manual.pdf'))

// 頁尾寫上對應版本與更新日期(取自手冊開頭的「對應系統 vX · 更新於 YYYY-MM-DD」)
const m = readFileSync(src, 'utf8').match(/對應系統 (v[\d.]+) · 更新於 (\d{4}-\d{2}-\d{2})/)
if (!m) throw new Error('docs/index.html 找不到「對應系統 vX · 更新於 YYYY-MM-DD」')
const [, version, updated] = m

const browser = await chromium.launch()
try {
  const page = await browser.newPage({ colorScheme: 'light' })
  await page.goto(pathToFileURL(src).href, { waitUntil: 'networkidle' })
  // 截圖預設「捲到才載入」,印之前全部載入
  await page.evaluate(async () => {
    document.documentElement.setAttribute('data-theme', 'light')
    for (const img of document.querySelectorAll('img[loading="lazy"]')) img.loading = 'eager'
    await Promise.all(
      [...document.images].map((img) =>
        img.complete ? null : new Promise((ok) => { img.onload = img.onerror = ok }),
      ),
    )
  })
  const blank = await page.evaluate(() => [...document.images].filter((i) => !i.naturalWidth).map((i) => i.src))
  if (blank.length) throw new Error(`有截圖載入失敗:\n${blank.join('\n')}`)

  await page.emulateMedia({ media: 'print' })
  mkdirSync(dirname(out), { recursive: true })
  await page.pdf({
    path: out,
    format: 'A4',
    printBackground: true,
    preferCSSPageSize: true,
    outline: true, // PDF 書籤(依章節標題)
    tagged: true,
    displayHeaderFooter: true,
    headerTemplate: '<span></span>',
    footerTemplate: `<div style="width:100%;font-size:8px;color:#888;padding:0 12mm;display:flex;justify-content:space-between;font-family:'Noto Sans CJK TC','Microsoft JhengHei',sans-serif">
      <span>排課與調代課系統 · 教學組長操作手冊 · 對應 ${version} · 更新於 ${updated}</span>
      <span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>`,
  })
  console.log(`已產生 ${out}(對應 ${version},更新於 ${updated})`)
} finally {
  await browser.close()
}
