import { describe, expect, it } from 'vitest'
import { keepSelection } from './keepSelection'

describe('keepSelection', () => {
  const items = [{ id: 1 }, { id: 2 }, { id: 3 }]

  it('自動排課完成重新載入:剛才選的草稿還在就留著', () => {
    expect(keepSelection([...items, { id: 4 }], 2)).toBe(2)
  })

  it('選的那份不見了(或還沒選)才換成第一份', () => {
    expect(keepSelection(items, 9)).toBe(1)
    expect(keepSelection(items, null)).toBe(1)
    expect(keepSelection([], 2)).toBeNull()
  })
})
