import { describe, expect, it } from 'vitest'
import type { FreeTeacher } from '@/api/substitutionLog'
import { freeLabel, pickFree, subjectsOf } from './freeTeachers'

const t = (name: string, subjects: string[], at_school: boolean): FreeTeacher =>
  ({ teacher_id: name.length, name, subjects, is_external: false, at_school, note: '' })
const free = [t('陳師', ['國文', '閱讀'], true), t('林師', ['英語'], false), t('周師', [], true)]

describe('空堂查詢的篩選', () => {
  it('沒選條件就全部列出', () => {
    expect(pickFree(free, null, false)).toHaveLength(3)
  })
  it('依科目、依當天是否在校', () => {
    expect(pickFree(free, '國文', false).map((x) => x.name)).toEqual(['陳師'])
    expect(pickFree(free, null, true).map((x) => x.name)).toEqual(['陳師', '周師'])
    expect(pickFree(free, '英語', true)).toEqual([])
  })
  it('標籤寫出科目、外聘與停課空出來', () => {
    expect(freeLabel(free[0])).toBe('陳師(國文、閱讀)')
    expect(freeLabel(free[2])).toBe('周師')
    expect(freeLabel({ ...free[1], is_external: true, note: '原本的課停課(校慶)' }))
      .toBe('林師(英語) · 外聘 · 原本的課停課(校慶)')
  })
  it('科目不重複', () => {
    const p = { period_no: 1, name: '第一節', start: null, end: null, free, busy: [] }
    expect(subjectsOf({ date: '', message: '', sections: [{ table_name: '', periods: [p, p] }] }))
      .toEqual(['國文', '閱讀', '英語'])
    expect(subjectsOf(null)).toEqual([])
  })
})
