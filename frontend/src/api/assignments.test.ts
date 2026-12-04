import { describe, expect, it } from 'vitest'
import { overtimeQuery } from './assignments'

describe('overtimeQuery(超鐘點畢業試算的查詢參數)', () => {
  it('沒選過 → 不帶 graduating,由後端用預設(各學制最高年級)', () => {
    expect(overtimeQuery(3)).toBe('semester_id=3')
  })
  it('清空 → 帶空字串,表示不試算畢業', () => {
    expect(overtimeQuery(3, [])).toBe('semester_id=3&graduating=')
  })
  it('多個年級 → 重複帶 graduating', () => {
    expect(overtimeQuery(3, ['junior_high-9', 'senior_high-3']))
      .toBe('semester_id=3&graduating=junior_high-9&graduating=senior_high-3')
  })
})
