// 課表上指定的超鐘點節次(v1.9.7):教師課表上哪幾格標「超」、已標的節數對不對。
import type { GridEntry } from './types'

export const slotKey = (weekday: number, periodNo: number) => `${weekday}-${periodNo}`

/** 標記模式:連堂拆成每一節一張卡片,每一節可以分開標。 */
export function splitSpans(entries: GridEntry[]): GridEntry[] {
  return entries.flatMap((e) => {
    const span = e.span ?? 1
    if (span <= 1) return [e]
    return Array.from({ length: span }, (_, k) => ({
      ...e, id: `${e.id}-${k}`, period_no: e.period_no + k, span: 1,
    }))
  })
}

/**
 * 一般檢視的「超」標籤:整堂都標了寫「超」;連堂只標了其中幾節,寫出是哪幾節。
 * `name(periodNo)` 回傳節次名稱(第三節)。
 */
export function badgeFor(
  e: GridEntry, marked: Set<string>, name: (periodNo: number) => string,
): string | undefined {
  const span = e.span ?? 1
  const hit: number[] = []
  for (let k = 0; k < span; k++) {
    if (marked.has(slotKey(e.weekday, e.period_no + k))) hit.push(e.period_no + k)
  }
  if (hit.length === 0) return undefined
  if (hit.length === span) return '超'
  return `超 ${hit.map(name).join('、')}`
}

const num = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(1))

/** 已標幾節 vs 超鐘點幾節。只提醒、不擋。 */
export function markStatus(overtime: number, marked: number): {
  type: 'success' | 'warning' | 'error' | 'default'
  text: string
} {
  const head = `超鐘點 ${num(overtime)} 節,課表已標 ${num(marked)} 節`
  if (overtime <= 0 && marked <= 0) return { type: 'default', text: head }
  if (overtime <= 0) return { type: 'error', text: `${head}(依配課目前沒有超鐘點)` }
  if (marked === overtime) return { type: 'success', text: head }
  if (marked < overtime) return { type: 'warning', text: `${head},還差 ${num(overtime - marked)} 節` }
  return { type: 'error', text: `${head},多標了 ${num(marked - overtime)} 節` }
}

/** 「12/24」:日期用瀏覽器所在時區(學校電腦)。 */
function md(iso: string): string {
  const d = new Date(iso)
  return `${d.getMonth() + 1}/${d.getDate()}`
}

/** v1.9.8:「已於 12/24 由王組長鎖定」。 */
export function lockText(at: string | null, by: string | null): string {
  const when = at ? `已於 ${md(at)} ` : '已'
  return `${when}${by ? `由${by}` : ''}鎖定`
}

/** v1.9.8:「最後修改:12/20 王組長」。從沒標過回空字串。 */
export function changedText(at: string | null, by: string | null): string {
  if (!at) return ''
  return `最後修改:${md(at)}${by ? ` ${by}` : ''}`
}
