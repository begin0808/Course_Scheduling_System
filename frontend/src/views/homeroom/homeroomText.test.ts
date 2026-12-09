import { describe, expect, it } from 'vitest'
import type { HomeroomEntry } from '@/api/homeroomSwaps'
import { defaultWindow, slotName, swapMarks, toGridEntries, toLocalInput } from './homeroomText'

function entry(id: number, blocked: string | null = null): HomeroomEntry {
  return {
    id, course_assignment_id: id, weekday: 1, period_no: id + 1, span: 1, locked: false,
    subject: `科${id}`, teachers: ['王導'], classes: ['101'], unit_type: 'single', unit_name: '101',
    room: null, teacher_ids: [1], class_ids: [1], room_id: null,
    movable: blocked === null, blocked_reason: blocked,
  }
}

describe('toGridEntries', () => {
  it('分組課同一節併成一格,兩個科目、兩位老師都看得到', () => {
    const group = (id: number, subject: string, teacher: string): HomeroomEntry => ({
      ...entry(id, '分組課,不能調整'), period_no: 3, subject, teachers: [teacher],
      unit_type: 'group', unit_name: '三年級本土語文',
    })
    const got = toGridEntries([entry(1), group(5, '閩南語', '甲師'), group(6, '客家語', '乙師')])
    expect(got).toHaveLength(2)
    const cell = got.find((g) => g.period_no === 3)!
    expect(cell).toMatchObject({ id: 5, subject: '閩南語／客家語', teacher: '甲師／乙師' })
  })
})

describe('swapMarks', () => {
  const entries = [entry(1), entry(2), entry(3), entry(4, '李科任老師的課,不能調整')]

  it('還沒選:自己的課可以選,科任的課不能動', () => {
    const { marks, titles } = swapMarks(entries, true, null, null)
    expect(marks).toEqual({ 1: 'movable', 2: 'movable', 3: 'movable', 4: 'fixed' })
    expect(titles[4]).toBe('李科任老師的課,不能調整')
  })

  it('選了一節:能換的、不能換的(寫原因)分開標', () => {
    const { marks, titles } = swapMarks(entries, true, 1, [
      { entry_id: 2, ok: true, reason: null, conflicts: [] },
      { entry_id: 3, ok: false, reason: '換過去會違反排課規則', conflicts: ['達每日上限 2 節'] },
      { entry_id: 4, ok: false, reason: '李科任老師的課,不能調整', conflicts: [] },
    ])
    expect(marks).toEqual({ 1: 'selected', 2: 'ok', 3: 'no', 4: 'fixed' })
    expect(titles[3]).toBe('換過去會違反排課規則;達每日上限 2 節')
  })

  it('不能調整時不標記,只留不能動的原因', () => {
    const { marks, titles } = swapMarks(entries, false, null, null)
    expect(marks).toEqual({})
    expect(Object.keys(titles)).toEqual(['4'])
  })
})

describe('時間與節次', () => {
  it('節次照節次表的名稱', () => {
    const periods = [{ weekday: 1, period_no: 2, name: '第一節' }]
    expect(slotName(periods, 1, 2)).toBe('星期一第一節')
    expect(slotName(periods, 2, 5)).toBe('星期二第 5 節')
  })

  it('送給後端的時間到分', () => {
    expect(toLocalInput(new Date(2026, 11, 20, 23, 59, 30).getTime())).toBe('2026-12-20T23:59')
  })

  it('預設開放到 7 天後的 23:59', () => {
    const [start, end] = defaultWindow(new Date(2026, 11, 8, 14, 5, 12))
    expect(toLocalInput(start)).toBe('2026-12-08T14:05')
    expect(toLocalInput(end)).toBe('2026-12-15T23:59')
  })
})
