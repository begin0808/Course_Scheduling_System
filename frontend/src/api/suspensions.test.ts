import { describe, expect, it } from 'vitest'
import { groupBySlot } from './suspensions'
import type { FreedLesson } from './suspensions'

const lesson = (over: Partial<FreedLesson>): FreedLesson => ({
  date: '2026-12-09', period_name: '第一節', start_time: '08:20:00', end_time: '09:05:00',
  teacher_id: 1, teacher_name: '陳師', class_names: '901', subject_name: '國文',
  homeroom: false, on_leave: false, ...over,
})

describe('groupBySlot(停課空出來的老師依節次分組)', () => {
  it('同一天同一節的老師放在一起,順序照後端', () => {
    const slots = groupBySlot([
      lesson({}),
      lesson({ teacher_id: 2, teacher_name: '林師', class_names: '902' }),
      lesson({ period_name: '第二節', start_time: '09:15:00', end_time: '10:00:00' }),
    ])
    expect(slots.map((s) => [s.period_name, s.time, s.lessons.map((x) => x.teacher_name)])).toEqual([
      ['第一節', '08:20~09:05', ['陳師', '林師']],
      ['第二節', '09:15~10:00', ['陳師']],
    ])
  })
  it('不同天、或同名但時間不同(國中小兩部)分開', () => {
    const slots = groupBySlot([
      lesson({}),
      lesson({ start_time: '08:40:00', end_time: '09:20:00' }),
      lesson({ date: '2026-12-10' }),
    ])
    expect(slots).toHaveLength(3)
  })
  it('沒有時間時不寫時間', () => {
    expect(groupBySlot([lesson({ start_time: null, end_time: null })])[0].time).toBe('')
  })
})
