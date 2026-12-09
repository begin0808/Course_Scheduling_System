// 國小導師調整課表(v1.9.0)的畫面邏輯:卡片標記、時間格式。

import { mergeGroups } from '@/components/timetable/groupCells'
import type { CardMark, GridEntry } from '@/components/timetable/types'
import type { HomeroomEntry, SwapOption } from '@/api/homeroomSwaps'

/** 跑班同一節的各組併成一格「科目A／科目B」(v1.9.2);卡片 id 用第一組的,標記也照它。 */
export function toGridEntries(entries: HomeroomEntry[]): GridEntry[] {
  return mergeGroups(entries).map((e) => ({
    id: e.id, weekday: e.weekday, period_no: e.period_no, span: e.span, locked: e.locked,
    subject: e.subject, teacher: e.teachers.join('、'), room: e.room ?? undefined,
  }))
}

/**
 * 每張卡片的標記與滑過去的說明。
 * - 不能調整(還沒開放、已截止):只把不能動的原因寫在說明裡。
 * - 還沒選:能選的標 movable,不能動的標 fixed。
 * - 選了一節:選中的 selected,能換的 ok,不能換的 no(說明寫原因)。
 */
export function swapMarks(
  entries: HomeroomEntry[], editable: boolean, selected: number | null,
  options: SwapOption[] | null,
): { marks: Record<string, CardMark>; titles: Record<string, string> } {
  const marks: Record<string, CardMark> = {}
  const titles: Record<string, string> = {}
  const byId = new Map((options ?? []).map((o) => [o.entry_id, o]))
  for (const e of entries) {
    const k = String(e.id)
    if (e.blocked_reason) {
      titles[k] = e.blocked_reason
      if (editable) marks[k] = 'fixed'
      continue
    }
    if (!editable) continue
    if (selected === null) {
      marks[k] = 'movable'
    } else if (e.id === selected) {
      marks[k] = 'selected'
      titles[k] = '再點一次取消'
    } else {
      const o = byId.get(e.id)
      if (!o) {
        marks[k] = 'movable'
      } else if (o.ok) {
        marks[k] = 'ok'
        titles[k] = '點這節就和選的那節互換'
      } else {
        marks[k] = 'no'
        titles[k] = [o.reason, ...o.conflicts].filter(Boolean).join(';')
      }
    }
  }
  return { marks, titles }
}

const WEEKDAY = '一二三四五六日'

/** 格位的位置「星期一第一節」(照這班的節次表)。 */
export function slotName(
  periods: { weekday: number; period_no: number; name: string }[], weekday: number, periodNo: number,
): string {
  const p = periods.find((x) => x.weekday === weekday && x.period_no === periodNo)
  return `星期${WEEKDAY[weekday - 1] ?? weekday}${p?.name ?? `第 ${periodNo} 節`}`
}

/** 日期時間選擇器的毫秒 → 送給後端的「2026-12-20T23:59」(學校時區,不帶時區)。 */
export function toLocalInput(ts: number): string {
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 預設開放期間:現在起,到 7 天後的 23:59。 */
export function defaultWindow(now: Date = new Date()): [number, number] {
  const start = new Date(now)
  start.setSeconds(0, 0)
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7, 23, 59)
  return [start.getTime(), end.getTime()]
}
