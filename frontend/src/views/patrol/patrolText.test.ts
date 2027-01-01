import { describe, expect, it } from 'vitest'
import type { PatrolRecord, RoundSection } from '@/api/patrol'
import { cellTitle, groupRecords, periodToShow, recordSummary } from './patrolText'

const period = (period_no: number) => ({ period_no, name: `第${period_no}節`, start: '', end: '', cells: [] })
const section = (over: Partial<RoundSection>): RoundSection => ({
  table_name: '', state: 'in_class', message: '', now_label: '', current: 2,
  periods: [period(1), period(2), period(3)], ...over,
})
const record = (over: Partial<PatrolRecord>): PatrolRecord => ({
  id: 1, date: '2027-01-04', period_no: 1, period_name: '第一節', target: 'c1', target_name: '701',
  subject: '國文', teacher: '王師', room: '', note: '', teaching: [], learning: [], remark: '',
  patroller_name: '校長', is_mine: true, created_at: '', ...over,
})

describe('巡堂要顯示哪一節', () => {
  it('預設現在這一節;自己選過就用選的', () => {
    expect(periodToShow(section({}), undefined)?.period_no).toBe(2)
    expect(periodToShow(section({}), 1)?.period_no).toBe(1)
    expect(periodToShow(section({}), 99)?.period_no).toBe(2)
  })
  it('放學後看最後一節(補填);不是今天看第一節;沒有節次就沒有', () => {
    expect(periodToShow(section({ state: 'after_school', current: null }), undefined)?.period_no).toBe(3)
    expect(periodToShow(section({ state: '', current: null }), undefined)?.period_no).toBe(1)
    expect(periodToShow(section({ current: null, periods: [] }), undefined)).toBeNull()
  })
})

describe('巡堂文字', () => {
  it('社團寫出是哪一社;班級只寫班名', () => {
    expect(cellTitle({ name: '社團', subject: '桌球社', is_group: true })).toBe('社團 桌球社')
    expect(cellTitle({ name: '701', subject: '國文', is_group: false })).toBe('701')
  })
  it('摘要把選項與備註接起來', () => {
    expect(recordSummary(record({ teaching: ['正常教學'], learning: ['秩序良好'], remark: '分組' })))
      .toBe('正常教學、秩序良好、分組')
    expect(recordSummary(record({ remark: '只有備註' }))).toBe('只有備註')
  })
  it('列印時同一天同一節放在一起', () => {
    const g = groupRecords([
      record({ id: 1 }), record({ id: 2, target_name: '702' }),
      record({ id: 3, period_name: '第二節' }), record({ id: 4, date: '2027-01-05' }),
    ])
    expect(g.map((x) => x.rows.length)).toEqual([2, 1, 1])
  })
})
