// 排課工作台的未排課務清單與年級檢視(v1.7.3)。純函式,方便單元測試。
//
// 單班模式只看一個班;年級模式(國小常說的「學年」)一次看同一年級的各班,
// 科任老師同時教好幾個班時,排課才看得到誰卡在哪一節。

import type { Assignment } from '@/api/assignments'
import type { ClassUnit } from '@/api/basedata'
import type { PeriodTable } from '@/api/semesters'

// pair:單雙週組的另一週那筆。兩筆一起排進同一格,清單上合成一張卡片(v1.3.0)
export interface TrayItem { a: Assignment; remaining: number; span: number; pair?: Assignment }

/**
 * 下一張卡片排幾節:照配課的連堂規則,找第一條還沒排滿、剩下節數也夠的(v1.8.2)。
 * 以前只看第一條規則,「4連堂×1、2連堂×1」排完 4 連堂後剩下的 2 節變成單節,
 * 拖進去的兩個單節和連堂規則對不上,自動排課就排不出來。
 */
export function nextSpan(a: Assignment, placedSpans: number[], remaining: number): number {
  for (const b of a.block_rules) {
    const done = placedSpans.filter((s) => s === b.block_size).length
    if (done < b.count_per_week && remaining >= b.block_size) return b.block_size
  }
  return 1
}

/**
 * 這些班級的未排課務(剩餘節數 > 0)。年級模式依班級順序排列,同一班照配課順序。
 * placed:每筆配課已排的格位各佔幾節(連堂一格算一個數字,例如 [4, 1])。
 */
export function trayItemsFor(
  assignments: Assignment[], classIds: number[], placed: Map<number, number[]>,
): TrayItem[] {
  const order = new Map(classIds.map((id, i) => [id, i]))
  const rank = (a: Assignment) =>
    Math.min(...a.scheduling_unit.classes.map((c) => order.get(c.id) ?? Infinity))
  const mine = assignments.filter((a) => a.scheduling_unit.classes.some((c) => order.has(c.id)))
  const items: TrayItem[] = []
  for (const a of mine) {
    if (a.week_parity === 'even' && mine.some(
      (o) => o.scheduling_unit.id === a.scheduling_unit.id && o.week_parity === 'odd')) continue
    const spans = placed.get(a.id) ?? []
    const remaining = a.periods_per_week - spans.reduce((n, s) => n + s, 0)
    const span = nextSpan(a, spans, remaining)
    const pair = a.week_parity === 'odd'
      ? mine.find((o) => o.scheduling_unit.id === a.scheduling_unit.id && o.week_parity === 'even')
      : undefined
    items.push({ a, remaining, span, pair })
  }
  // sort 是穩定排序:同一班維持配課順序
  return items.filter((x) => x.remaining > 0).sort((x, y) => rank(x.a) - rank(y.a))
}

export function trayTitle(item: TrayItem): string {
  if (item.a.week_parity && item.pair) return `單 ${item.a.subject.name}/雙 ${item.pair.subject.name}`
  if (item.a.week_parity) return `${item.a.week_parity === 'odd' ? '單' : '雙'} ${item.a.subject.name}`
  return item.a.subject.name
}

export function trayTeachers(item: TrayItem): string {
  const names = (a: Assignment) => a.teachers.map((t) => t.name).join('、')
  return item.pair ? `${names(item.a)}/${names(item.pair)}` : names(item.a)
}

/** 卡片上的班級名稱(年級模式才顯示;跑班群組列出各班)。 */
export function trayClasses(item: TrayItem): string {
  return item.a.scheduling_unit.classes.map((c) => c.name).join('、')
}

/** 搜尋老師、科目或班級;空字串全部符合。 */
export function matchTray(item: TrayItem, q: string): boolean {
  const s = q.trim()
  if (!s) return true
  return [trayTitle(item), trayTeachers(item), trayClasses(item)].some((t) => t.includes(s))
}

/** 學期裡有班級的年級(由小到大)。 */
export function gradesOf(classes: ClassUnit[]): number[] {
  return [...new Set(classes.map((c) => c.grade))].sort((a, b) => a - b)
}

/** 同一年級的各班,照班級清單的順序。 */
export function classesInGrade(classes: ClassUnit[], grade: number | null): ClassUnit[] {
  return grade === null ? [] : classes.filter((c) => c.grade === grade)
}

/** 班級用的節次表:有指定用指定的,否則用學期預設表(與後端 resolve_period_table 相同)。 */
export function periodTableOf(
  c: ClassUnit, tables: PeriodTable[], fallback: PeriodTable | null,
): PeriodTable | null {
  return tables.find((t) => t.id === c.period_table_id) ?? fallback
}

/** 這堂課可以排進這個班的課表嗎?一個班的課只能排在自己的課表(跑班群組可排在任一成員班)。 */
export function belongsTo(a: Assignment | undefined, classId: number): boolean {
  return !!a && a.scheduling_unit.classes.some((c) => c.id === classId)
}
