import { expect, test } from '@playwright/test'

/**
 * 升級後瀏覽器要拿到新版畫面(v1.9.5,組長回報:升級到新版,複製學期的視窗還是舊的)。
 * 主頁(index.html,含各頁網址回退)每次都要向伺服器確認;/assets/ 檔名帶雜湊,照常快取。
 */
test('主頁每次向伺服器確認新版,程式檔照常快取', async ({ request }) => {
  for (const path of ['/', '/settings/semesters']) {
    const r = await request.get(path)
    expect(r.status()).toBe(200)
    expect(r.headers()['cache-control']).toBe('no-cache')
  }
  const html = await (await request.get('/')).text()
  const asset = html.match(/\/assets\/[^"']+\.js/)?.[0]
  expect(asset).toBeTruthy()
  const r = await request.get(asset!)
  expect(r.status()).toBe(200)
  expect(r.headers()['cache-control'] ?? '').not.toContain('no-cache')
})
