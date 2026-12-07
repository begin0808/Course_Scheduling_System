import { describe, expect, it } from 'vitest'
import type { Assignment } from '@/api/assignments'
import type { ClassUnit } from '@/api/basedata'
import type { PeriodTable } from '@/api/semesters'
import {
  belongsTo, classesInGrade, gradesOf, matchTray, nextSpan, periodTableOf, trayClasses,
  trayItemsFor,
} from './workbenchTray'

function cls(id: number, grade: number, name: string, periodTableId: number | null = null): ClassUnit {
  return {
    id, semester_id: 1, grade, name, track: 'elementary', department: null, student_count: null,
    homeroom_teacher_id: null, homeroom_teacher: null, period_table_id: periodTableId,
  } as ClassUnit
}
let nextId = 1
function asg(
  classes: ClassUnit[], subject: string, teacher: string, periods: number,
  opts: { unitId?: number; parity?: 'odd' | 'even'; block?: number; blocks?: number[] } = {},
): Assignment {
  const id = nextId++
  return {
    id, semester_id: 1,
    scheduling_unit: {
      id: opts.unitId ?? 1000 + id, semester_id: 1,
      unit_type: classes.length > 1 ? 'group' : opts.parity ? 'alternate' : 'single',
      name: classes.map((c) => c.name).join(''),
      classes: classes.map((c) => ({ id: c.id, name: c.name, grade: c.grade })),
    },
    subject: { id, name: subject }, periods_per_week: periods,
    required_room_type: null, room_id: null, lock_room: false,
    teachers: [{ teacher_id: id, is_lead: true, name: teacher }],
    block_rules: (opts.blocks ?? (opts.block ? [opts.block] : []))
      .map((size) => ({ block_size: size, count_per_week: 1 })),
    week_parity: opts.parity ?? null,
  }
}

const c31 = cls(31, 3, '甲班')
const c32 = cls(32, 3, '乙班')
const c41 = cls(41, 4, '甲班')
const classes = [c31, c32, c41]

describe('年級檢視的未排課務', () => {
  it('只列這個年級各班的課,依班級順序排列,同一班照配課順序', () => {
    const a1 = asg([c32], '音樂', '方老師', 2)
    const a2 = asg([c31], '國語', '甲導師', 5)
    const a3 = asg([c41], '自然', '四年級老師', 3)
    const a4 = asg([c31], '英語', '張老師', 1)
    const items = trayItemsFor([a1, a2, a3, a4], [31, 32], new Map())
    expect(items.map((x) => x.a.subject.name)).toEqual(['國語', '英語', '音樂'])
  })

  it('扣掉已排節數,排完的不列;剩下的節數不夠連堂就改成單節', () => {
    const a1 = asg([c31], '國語', '甲導師', 5)
    const a2 = asg([c31], '藝文', '李老師', 3, { block: 2 })
    const a3 = asg([c32], '體育', '陳老師', 2)
    const placed = new Map([[a1.id, [1, 1, 1, 1, 1]], [a2.id, [2]]])
    const items = trayItemsFor([a1, a2, a3], [31, 32], placed)
    expect(items.map((x) => [x.a.subject.name, x.remaining, x.span])).toEqual([
      ['藝文', 1, 1], ['體育', 2, 1],
    ])
  })

  it('兩條連堂規則:4 連堂排好後,下一張是 2 連堂(v1.8.2)', () => {
    const a = asg([c31], '自然', '謝老師', 6, { blocks: [4, 2] })
    expect(trayItemsFor([a], [31], new Map()).map((x) => x.span)).toEqual([4])
    const items = trayItemsFor([a], [31], new Map([[a.id, [4]]]))
    expect(items.map((x) => [x.remaining, x.span])).toEqual([[2, 2]])
    // 先排 2 連堂也一樣:接著是 4 連堂
    expect(nextSpan(a, [2], 4)).toBe(4)
    // 兩條都排完,剩下的才是單節
    const b = asg([c31], '藝文', '李老師', 7, { blocks: [4, 2] })
    expect(nextSpan(b, [4, 2], 1)).toBe(1)
  })

  it('跑班群組只列一次,卡片寫出各班;單雙週組合成一張卡片', () => {
    const g = asg([c31, c32], '社團', '王老師', 1)
    const odd = asg([c32], '音樂', '方老師', 1, { unitId: 77, parity: 'odd' })
    const even = asg([c32], '美勞', '林老師', 1, { unitId: 77, parity: 'even' })
    const items = trayItemsFor([g, odd, even], [31, 32], new Map())
    expect(items).toHaveLength(2)
    expect(trayClasses(items[0])).toBe('甲班、乙班')
    expect(items[1].pair?.subject.name).toBe('美勞')
  })

  it('搜尋老師、科目或班級', () => {
    const items = trayItemsFor(
      [asg([c31], '國語', '甲導師', 5), asg([c32], '音樂', '方老師', 2)], [31, 32], new Map())
    expect(items.filter((x) => matchTray(x, '方')).map((x) => x.a.subject.name)).toEqual(['音樂'])
    expect(items.filter((x) => matchTray(x, '國語'))).toHaveLength(1)
    expect(items.filter((x) => matchTray(x, '乙班'))).toHaveLength(1)
    expect(items.filter((x) => matchTray(x, '  '))).toHaveLength(2)
  })
})

describe('年級與班級', () => {
  it('列出有班級的年級,年級裡的班照原本順序', () => {
    expect(gradesOf([c41, c31, c32])).toEqual([3, 4])
    expect(classesInGrade(classes, 3).map((c) => c.id)).toEqual([31, 32])
    expect(classesInGrade(classes, null)).toEqual([])
  })

  it('班級有指定節次表就用指定的,否則用學期預設表', () => {
    const def = { id: 1, is_default: true } as PeriodTable
    const other = { id: 2, is_default: false } as PeriodTable
    expect(periodTableOf(cls(1, 3, 'x', 2), [def, other], def)).toBe(other)
    expect(periodTableOf(cls(1, 3, 'x'), [def, other], def)).toBe(def)
    expect(periodTableOf(cls(1, 3, 'x', 99), [def, other], def)).toBe(def)
  })

  it('一個班的課只能排進自己的課表;跑班群組可排在任一成員班', () => {
    const own = asg([c31], '國語', '甲導師', 5)
    const g = asg([c31, c32], '社團', '王老師', 1)
    expect(belongsTo(own, 31)).toBe(true)
    expect(belongsTo(own, 32)).toBe(false)
    expect(belongsTo(g, 32)).toBe(true)
    expect(belongsTo(undefined, 31)).toBe(false)
  })
})
