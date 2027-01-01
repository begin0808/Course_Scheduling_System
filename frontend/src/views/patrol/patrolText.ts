import type { PatrolRecord, RoundCell, RoundPeriod, RoundSection } from '@/api/patrol'

/** 巡堂紀錄對到畫面上的哪一格 */
export const cellKey = (periodNo: number, target: string): string => `${periodNo}|${target}`

/** 格子與紀錄的名稱:班級寫班名;社團這類跑班寫「社團 桌球社」 */
export function cellTitle(c: Pick<RoundCell, 'name' | 'subject' | 'is_group'>): string {
  return c.is_group ? `${c.name} ${c.subject}` : c.name
}

/** 這套節次表要顯示哪一節:自己選過的 → 現在這一節 → 放學後是最後一節,其餘第一節 */
export function periodToShow(s: RoundSection, picked: number | undefined): RoundPeriod | null {
  const find = (no: number | null | undefined) => s.periods.find((p) => p.period_no === no)
  const fallback = s.state === 'after_school' ? s.periods[s.periods.length - 1] : s.periods[0]
  return find(picked) ?? find(s.current) ?? fallback ?? null
}

/** 已填的摘要:「正常教學、秩序良好」 */
export function recordSummary(r: Pick<PatrolRecord, 'teaching' | 'learning' | 'remark'>): string {
  return [...r.teaching, ...r.learning, ...(r.remark ? [r.remark] : [])].join('、')
}

/** 列印用:同一天同一節的紀錄放在一起(紀錄已依日期、節次排好) */
export function groupRecords(
  records: PatrolRecord[],
): { date: string; period_name: string; rows: PatrolRecord[] }[] {
  const out: { date: string; period_name: string; rows: PatrolRecord[] }[] = []
  for (const r of records) {
    const last = out[out.length - 1]
    if (last && last.date === r.date && last.period_name === r.period_name) last.rows.push(r)
    else out.push({ date: r.date, period_name: r.period_name, rows: [r] })
  }
  return out
}
