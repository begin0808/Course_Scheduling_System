import { describe, expect, it } from 'vitest'
import {
  badgeFor, changedText, lockText, markStatus, slotKey, splitSpans,
} from './overtimeCells'
import type { GridEntry } from './types'

const e = (over: Partial<GridEntry> = {}): GridEntry => ({
  id: 1, weekday: 3, period_no: 2, subject: '國文', ...over,
})
const name = (p: number) => `第${p}節`

describe('splitSpans', () => {
  it('連堂拆成每一節一張', () => {
    const out = splitSpans([e({ span: 2 }), e({ id: 2, period_no: 5 })])
    expect(out.map((x) => [x.id, x.period_no, x.span])).toEqual([
      ['1-0', 2, 1], ['1-1', 3, 1], [2, 5, undefined],
    ])
  })
})

describe('badgeFor', () => {
  it('沒標就沒有標籤', () => {
    expect(badgeFor(e(), new Set(), name)).toBeUndefined()
  })
  it('整堂都標寫「超」', () => {
    expect(badgeFor(e({ span: 2 }), new Set([slotKey(3, 2), slotKey(3, 3)]), name)).toBe('超')
  })
  it('連堂只標一節,寫出哪一節', () => {
    expect(badgeFor(e({ span: 2 }), new Set([slotKey(3, 3)]), name)).toBe('超 第3節')
  })
})

describe('markStatus', () => {
  it('剛好', () => {
    expect(markStatus(2, 2)).toEqual({ type: 'success', text: '超鐘點 2 節,課表已標 2 節' })
  })
  it('還差', () => {
    expect(markStatus(3, 1).type).toBe('warning')
    expect(markStatus(3, 1).text).toContain('還差 2 節')
  })
  it('多標', () => {
    expect(markStatus(1, 1.5).text).toContain('多標了 0.5 節')
  })
  it('依配課沒有超鐘點卻有標記', () => {
    expect(markStatus(0, 1).type).toBe('error')
  })
})

describe('lockText / changedText (v1.9.8)', () => {
  // 不帶時區的時間 = 瀏覽器當地時間,測試不受時區影響
  it('寫出哪天、誰鎖的', () => {
    expect(lockText('2026-12-24T10:00:00', '王組長')).toBe('已於 12/24 由王組長鎖定')
    expect(lockText(null, null)).toBe('已鎖定')
  })
  it('最後修改', () => {
    expect(changedText('2026-12-20T08:30:00', '王組長')).toBe('最後修改:12/20 王組長')
    expect(changedText(null, null)).toBe('')
  })
})
