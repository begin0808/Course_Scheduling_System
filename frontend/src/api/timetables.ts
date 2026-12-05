// 課表(草稿、格位、衝突檢查)API 型別與呼叫封裝。

import { apiGet, apiPost, request } from '@/api/client'
import type { PeriodTable } from '@/api/semesters'

export interface ScheduleEntry {
  id: number
  course_assignment_id: number
  weekday: number
  period_no: number
  span: number
  locked: boolean
  subject: string
  teachers: string[]
  classes: string[]
  unit_type: 'single' | 'group' | 'alternate'
  unit_name: string
  room: string | null
  teacher_ids: number[]
  class_ids: number[]
  room_id: number | null
  week_parity?: 'odd' | 'even' | null // 單雙週(v1.3.0)
}
export interface TimetableBrief {
  id: number
  semester_id: number
  name: string
  status: string
  entry_count: number
  locked_count: number // 其中鎖定的格數(v1.7.8)
}
export interface Timetable {
  id: number
  semester_id: number
  name: string
  status: string
  entries: ScheduleEntry[]
  stale_affected?: number // 發布後:依舊課表展開、今日之後的調代課數(>0 需重新檢視)
  swap_unlinked?: number // 發布後:補課那一節在新課表找不到同一堂課的調課數(v1.4.18)
}
export interface Conflict {
  code: string
  message: string
}
export interface CheckResponse {
  ok: boolean
  conflicts: Conflict[]
}

// ── 版本管理與發布 ──
export interface UnplacedItem {
  course_assignment_id: number
  subject: string
  classes: string[]
  teachers: string[]
  required: number
  placed: number
  remaining: number
  reason: string  // 自動排課當時 solver 說的「為什麼排不下」;手動未排完則為空
}
export interface Completeness {
  required: number
  placed: number
  remaining: number
  complete: boolean
  unplaced: UnplacedItem[]
}

/** 課表檢查出來的一項硬約束違規(教師衝堂、落在不可排時段…)。未排完不在此列。 */
export interface CheckIssue {
  code: string
  label: string
  message: string
}
export interface TimetableCheck {
  ok: boolean
  issues: CheckIssue[]
  completeness: Completeness
}

// ── 全員唯讀查詢 ──
export interface PublicSemester {
  id: number
  label: string
  start_date?: string | null
  end_date?: string | null
}
export interface NamedBrief { id: number; name: string }
export interface PublicClass {
  id: number
  name: string
  grade: number
  period_table_id: number | null
}
export interface PublishedTimetable {
  id: number
  semester_id: number
  semester_label: string
  name: string
  status: string
  entries: ScheduleEntry[]
  classes: PublicClass[]
  teachers: NamedBrief[]
  rooms: NamedBrief[]
  period_tables: PeriodTable[]
}

export const STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  published: '已發布',
  archived: '已封存',
}

export const listTimetables = (semesterId: number) =>
  apiGet<TimetableBrief[]>(`/timetables?semester_id=${semesterId}`)
export const createTimetable = (semesterId: number, name: string) =>
  apiPost<Timetable>(`/timetables?semester_id=${semesterId}`, { name })
export const getTimetable = (id: number) => apiGet<Timetable>(`/timetables/${id}`)
export const deleteTimetable = (id: number) => request<void>('DELETE', `/timetables/${id}`)

export const checkConflict = (
  timetableId: number,
  body: {
    course_assignment_id: number
    weekday: number
    period_no: number
    span?: number
    ignore_entry_id?: number
  },
) => apiPost<CheckResponse>(`/timetables/${timetableId}/check-conflict`, body)

export const placeEntry = (
  timetableId: number,
  body: { course_assignment_id: number; weekday: number; period_no: number; span?: number },
) => apiPost<Timetable>(`/timetables/${timetableId}/entries`, body)

export const moveEntry = (
  timetableId: number,
  entryId: number,
  body: { weekday: number; period_no: number },
) => request<Timetable>('PATCH', `/timetables/${timetableId}/entries/${entryId}`, body)

export const deleteEntry = (timetableId: number, entryId: number) =>
  request<void>('DELETE', `/timetables/${timetableId}/entries/${entryId}`)

export const lockEntry = (timetableId: number, entryId: number, locked: boolean) =>
  apiPost<Timetable>(`/timetables/${timetableId}/entries/${entryId}/lock?locked=${locked}`)

/** 一次鎖定/解鎖多格(v1.7.8);entryIds 不給 = 整份草稿已排的課 */
export const lockEntries = (timetableId: number, locked: boolean, entryIds?: number[]) =>
  apiPost<Timetable>(`/timetables/${timetableId}/lock-entries`, {
    locked, ...(entryIds ? { entry_ids: entryIds } : {}),
  })

export const getClassPeriodTable = (classId: number) =>
  apiGet<PeriodTable>(`/class-units/${classId}/period-table`)

export const renameTimetable = (id: number, name: string) =>
  request<Timetable>('PATCH', `/timetables/${id}`, { name })
export const duplicateTimetable = (id: number, name: string) =>
  apiPost<Timetable>(`/timetables/${id}/duplicate`, { name })
export const getCompleteness = (id: number) =>
  apiGet<Completeness>(`/timetables/${id}/completeness`)
export const checkTimetable = (id: number) => apiGet<TimetableCheck>(`/timetables/${id}/check`)
export const publishTimetable = (id: number, force = false) =>
  apiPost<Timetable>(`/timetables/${id}/publish${force ? '?force=true' : ''}`)

export const publishedSemesters = () => apiGet<PublicSemester[]>('/published/semesters')
export const getPublishedTimetable = (semesterId: number) =>
  apiGet<PublishedTimetable | null>(`/published/timetable?semester_id=${semesterId}`)
export const getMyTeacher = (semesterId: number) =>
  apiGet<NamedBrief | null>(`/published/my-teacher?semester_id=${semesterId}`)

/** 發布被擋(409)時,detail 內含完整性報告。 */
export function publishReport(detail: unknown): Completeness | null {
  if (detail && typeof detail === 'object' && 'completeness' in detail) {
    return (detail as { completeness: Completeness }).completeness
  }
  return null
}

/** 發布被擋(409)時,detail 內的違規清單(沒有違規、只是未排完時為空陣列)。 */
export function publishIssues(detail: unknown): CheckIssue[] {
  if (detail && typeof detail === 'object' && 'issues' in detail) {
    return (detail as { issues: CheckIssue[] }).issues ?? []
  }
  return []
}

/** place/move 失敗時後端回 409,detail 可能是字串或 { message, conflicts }。 */
export function conflictText(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (detail && typeof detail === 'object' && 'conflicts' in detail) {
    const d = detail as { message?: string; conflicts?: Conflict[] }
    const first = d.conflicts?.[0]?.message
    return first ? first : (d.message ?? '無法排入')
  }
  return '無法排入'
}

// ── 某一週實際課表(v1.4.15):已套用調代課,有異動的格子標出種類 ──
export type WeekChange = 'normal' | 'off' | 'pending' | 'cover' | 'swap'
export interface WeekCell {
  date: string
  weekday: number
  ordinal: number // 第幾節(只數一般課)
  period_no: number | null // 班級課表有;教師課表為 null,依第幾節對到格線
  subject: string
  teacher: string
  room: string
  kind: WeekChange
  note: string
}
export interface TimetableWeek {
  monday: string
  dates: string[]
  cells: WeekCell[]
  /** 某一天的說明(v1.7.10 上課日對調:「上午對調:上 12/11(五) 的課」) */
  notes?: { date: string; text: string }[]
}
export const getPublishedWeek = (
  semesterId: number, view: 'class' | 'teacher', targetId: number, on: string,
) =>
  apiGet<TimetableWeek>(
    `/published/week?semester_id=${semesterId}&view=${view}&target_id=${targetId}&on=${on}`)
