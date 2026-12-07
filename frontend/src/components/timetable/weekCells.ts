// 某一週實際課表(v1.4.15)→ 課表格子。後端已套用調代課,這裡只負責對到格線:
// 班級課表直接用節次;教師課表依「第幾節」對到目前格線那一天的一般課節次。
import type { TimetableWeek } from '@/api/timetables'
import type { GridEntry, PeriodCell } from './types'

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

export function weekEntries(week: TimetableWeek, periods: PeriodCell[]): GridEntry[] {
  const regular = (weekday: number) => periods
    .filter((p) => p.weekday === weekday && p.type === 'regular')
    .sort((a, b) => a.period_no - b.period_no)
  const out: GridEntry[] = []
  for (const c of week.cells) {
    const periodNo = c.period_no ?? regular(c.weekday)[c.ordinal - 1]?.period_no
    if (periodNo === undefined) continue
    out.push({
      id: `${c.date}-${c.ordinal}`,
      weekday: c.weekday,
      period_no: periodNo,
      span: 1,
      subject: c.subject,
      teacher: c.teacher || undefined,
      room: c.room || undefined,
      note: c.note || undefined,
      change: c.kind === 'normal' ? undefined : c.kind,
    })
  }
  return out
}

/** 表頭「11/23(一)」 */
export function dayLabels(week: TimetableWeek): Record<number, string> {
  const out: Record<number, string> = {}
  week.dates.forEach((iso, i) => {
    const [, m, d] = iso.split('-').map(Number)
    out[i + 1] = `${m}/${d}(${WEEKDAYS[i]})`
  })
  return out
}

/**
 * 「看某一週」右上的標籤:調代課的格子數,加上上課日對調的天數(v1.8.4)。
 * 對調那天的格子本身是「正常」的課(只是換成另一天的課表),所以要另外算 notes。
 */
export function weekChangeText(week: TimetableWeek): { text: string; changed: boolean } {
  const cells = week.cells.filter((c) => c.kind !== 'normal').length
  const swapDays = week.notes?.length ?? 0
  const parts = [
    ...(cells ? [`${cells} 節異動`] : []),
    ...(swapDays ? [`${swapDays} 天上課日對調`] : []),
  ]
  return parts.length
    ? { text: `這週有 ${parts.join('、')}`, changed: true }
    : { text: '這週沒有異動', changed: false }
}
