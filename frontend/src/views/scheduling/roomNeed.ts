// 配課的場地欄怎麼寫、哪些課會被自動排課挑教室(v1.9.20)。
import type { Assignment } from '@/api/assignments'
import { ROOM_TYPE_LABELS } from '@/api/basedata'
import type { Room, RoomType } from '@/api/basedata'

type RoomNeed = Pick<Assignment, 'id' | 'required_room_type' | 'room_id' | 'subject'>

/** 填了場地類型、又沒有指定場地:自動排課會從該類型的場地挑一間。 */
export const picksRoom = (a: Pick<RoomNeed, 'required_room_type' | 'room_id'>): boolean =>
  !!a.required_room_type && a.room_id === null

export function roomText(a: RoomNeed, rooms: Pick<Room, 'id' | 'name'>[]): string {
  if (a.room_id !== null) return rooms.find((r) => r.id === a.room_id)?.name ?? '—'
  return a.required_room_type ? `${ROOM_TYPE_LABELS[a.required_room_type]}(自動挑一間)` : '—'
}

export interface SubjectGroup { subjectId: number; name: string; ids: number[] }

/** 會被挑教室的課,依場地類型 → 科目分組,供批次清除時勾選。 */
export function groupByType(items: RoomNeed[]): Map<RoomType, SubjectGroup[]> {
  const out = new Map<RoomType, SubjectGroup[]>()
  for (const a of items) {
    if (!picksRoom(a)) continue
    const groups = out.get(a.required_room_type!) ?? []
    const g = groups.find((x) => x.subjectId === a.subject.id)
    if (g) g.ids.push(a.id)
    else groups.push({ subjectId: a.subject.id, name: a.subject.name, ids: [a.id] })
    out.set(a.required_room_type!, groups)
  }
  return out
}
