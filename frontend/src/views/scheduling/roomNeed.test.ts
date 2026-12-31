import { describe, expect, it } from 'vitest'
import type { RoomType } from '@/api/basedata'
import { groupByType, picksRoom, roomText } from './roomNeed'

const rooms = [{ id: 9, name: '體育館' }]
const item = (id: number, sub: [number, string], type: RoomType | null, room: number | null = null) =>
  ({ id, subject: { id: sub[0], name: sub[1] }, required_room_type: type, room_id: room })

describe('配課的場地', () => {
  it('留空不挑教室;填了類型才挑;已指定場地就用指定的', () => {
    const [none, typed, fixed] = [
      item(1, [1, '國文'], null), item(2, [1, '國文'], 'normal'), item(3, [2, '體育'], 'special', 9),
    ]
    expect([none, typed, fixed].map(picksRoom)).toEqual([false, true, false])
    expect([none, typed, fixed].map((a) => roomText(a, rooms)))
      .toEqual(['—', '普通教室(自動挑一間)', '體育館'])
  })

  it('依類型、科目分組,不含已指定場地與留空的課', () => {
    const groups = groupByType([
      item(1, [1, '國文'], 'normal'), item(2, [2, '英文'], 'normal'), item(3, [1, '國文'], 'normal'),
      item(4, [3, '理化'], 'special'), item(5, [1, '國文'], null), item(6, [4, '體育'], 'special', 9),
    ])
    expect(groups.get('normal')).toEqual([
      { subjectId: 1, name: '國文', ids: [1, 3] }, { subjectId: 2, name: '英文', ids: [2] },
    ])
    expect(groups.get('special')).toEqual([{ subjectId: 3, name: '理化', ids: [4] }])
  })
})
