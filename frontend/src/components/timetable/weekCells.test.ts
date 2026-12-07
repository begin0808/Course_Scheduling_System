import { describe, expect, it } from 'vitest'
import type { TimetableWeek } from '@/api/timetables'
import type { PeriodCell } from './types'
import { dayLabels, weekChangeText, weekEntries } from './weekCells'

const periods: PeriodCell[] = [
  { weekday: 3, period_no: 1, name: '早自習', type: 'morning' },
  { weekday: 3, period_no: 2, name: '第一節', type: 'regular' },
  { weekday: 3, period_no: 3, name: '第二節', type: 'regular' },
]

function week(cells: Partial<TimetableWeek['cells'][number]>[]): TimetableWeek {
  return {
    monday: '2026-11-23',
    dates: ['2026-11-23', '2026-11-24', '2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29'],
    cells: cells.map((c) => ({
      date: '2026-11-25', weekday: 3, ordinal: 1, period_no: null, subject: '701 國文',
      teacher: '', room: '', kind: 'normal', note: '', ...c,
    })),
  }
}

describe('weekEntries', () => {
  it('教師課表依第幾節對到一般課節次(跳過早自習)', () => {
    const got = weekEntries(week([{ ordinal: 2, kind: 'cover', note: '代王師' }]), periods)
    expect(got).toHaveLength(1)
    expect(got[0]).toMatchObject({ weekday: 3, period_no: 3, change: 'cover', note: '代王師' })
  })

  it('班級課表直接用節次;沒有異動時不設 change', () => {
    const got = weekEntries(week([{ period_no: 2, subject: '國文', teacher: '王師' }]), periods)
    expect(got[0]).toMatchObject({ period_no: 2, teacher: '王師' })
    expect(got[0].change).toBeUndefined()
    expect(got[0].note).toBeUndefined()
  })

  it('對不到格線的節次略過', () => {
    expect(weekEntries(week([{ ordinal: 5 }]), periods)).toEqual([])
  })

  it('表頭寫日期', () => {
    expect(dayLabels(week([]))[3]).toBe('11/25(三)')
  })
})

describe('weekChangeText', () => {
  it('沒有異動', () => {
    expect(weekChangeText(week([{}]))).toEqual({ text: '這週沒有異動', changed: false })
  })

  it('只有上課日對調:格子都是正常的課,也要算異動', () => {
    const w = { ...week([{}]), notes: [{ date: '2026-11-25', text: '上午對調:上 11/27(五) 的課' }] }
    expect(weekChangeText(w)).toEqual({ text: '這週有 1 天上課日對調', changed: true })
  })

  it('調代課和上課日對調都有', () => {
    const w = { ...week([{ kind: 'cover' }, { kind: 'swap' }, {}]), notes: [{ date: '2026-11-25', text: '對調' }] }
    expect(weekChangeText(w).text).toBe('這週有 2 節異動、1 天上課日對調')
  })
})
