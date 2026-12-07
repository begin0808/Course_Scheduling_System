// 國小導師調整課表(v1.9.0):組長開放一份草稿和期間,國小導師把自己班、自己的兩節課互換。

import { apiGet, apiPost, apiPut, type ApiError } from '@/api/client'
import type { PeriodTable } from '@/api/semesters'
import type { ScheduleEntry } from '@/api/timetables'

/** upcoming 還沒開始 / open 開放中 / closed 已截止 / published 那份草稿已發布或封存 */
export type WindowState = 'upcoming' | 'open' | 'closed' | 'published'

export const WINDOW_STATE_LABELS: Record<WindowState, string> = {
  upcoming: '還沒開始',
  open: '開放中',
  closed: '已截止',
  published: '已發布',
}

export interface HomeroomWindow {
  timetable_id: number
  timetable_name: string
  opens_at: string // ISO,學校時區(+08:00)
  closes_at: string
  state: WindowState
  updated_by_name: string
}

export type RosterStatus =
  | 'ok' | 'no_teacher' | 'teacher_inactive' | 'no_account' | 'disabled' | 'must_change'

export const ROSTER_STATUS_LABELS: Record<RosterStatus, string> = {
  ok: '可以使用',
  no_teacher: '還沒設導師',
  teacher_inactive: '教師資料不在職',
  no_account: '還沒有帳號',
  disabled: '帳號已停用',
  must_change: '還沒改過初始密碼',
}

export interface RosterRow {
  class_id: number
  class_name: string
  grade: number
  teacher_id: number | null
  teacher_name: string | null
  status: RosterStatus
  username: string | null
  swap_count: number
}

export interface HomeroomAdmin {
  window: HomeroomWindow | null
  roster: RosterRow[]
}

export interface HomeroomSwap {
  id: number
  class_id: number
  class_name: string
  teacher_name: string
  text: string // 「星期一第一節國語 和 星期二第二節數學 互換」
  a_weekday: number
  a_period_no: number
  b_weekday: number
  b_period_no: number
  a_subject: string
  b_subject: string
  span: number
  created_at: string
  reverted_at: string | null
  reverted_by_name: string | null
}

export interface MyHomeroom {
  semester_id: number | null
  semester_name: string
  classes: { id: number; name: string }[]
  window: HomeroomWindow | null
}

export interface HomeroomEntry extends ScheduleEntry {
  movable: boolean
  blocked_reason: string | null
}

export interface MyClassTimetable {
  class_id: number
  class_name: string
  window: HomeroomWindow
  period_table: PeriodTable
  entries: HomeroomEntry[]
  swaps: HomeroomSwap[]
}

export interface SwapOption {
  entry_id: number
  ok: boolean
  reason: string | null
  conflicts: string[]
}

// ── 組長 ──
export const getHomeroomAdmin = (semesterId: number) =>
  apiGet<HomeroomAdmin>(`/homeroom-window?semester_id=${semesterId}`)

export const setHomeroomWindow = (
  semesterId: number, body: { timetable_id: number; opens_at: string; closes_at: string },
) => apiPut<HomeroomAdmin>(`/homeroom-window?semester_id=${semesterId}`, body)

export const closeHomeroomWindow = (semesterId: number) =>
  apiPost<HomeroomAdmin>(`/homeroom-window/close?semester_id=${semesterId}`)

export const listHomeroomSwaps = (semesterId: number) =>
  apiGet<HomeroomSwap[]>(`/homeroom-swaps?semester_id=${semesterId}`)

export const revertHomeroomSwap = (id: number) =>
  apiPost<HomeroomSwap>(`/homeroom-swaps/${id}/revert`)

export const revertHomeroomClass = (semesterId: number, classId: number) =>
  apiPost<{ reverted: number }>(
    `/homeroom-swaps/revert-class?semester_id=${semesterId}`, { class_id: classId })

// ── 導師 ──
export const getMyHomeroom = (semesterId?: number) =>
  apiGet<MyHomeroom>(semesterId ? `/my-homeroom?semester_id=${semesterId}` : '/my-homeroom')

export const getMyClassTimetable = (semesterId: number, classId: number) =>
  apiGet<MyClassTimetable>(`/my-homeroom/classes/${classId}?semester_id=${semesterId}`)

export const getSwapOptions = (semesterId: number, classId: number, entryId: number) =>
  apiGet<SwapOption[]>(
    `/my-homeroom/classes/${classId}/options?semester_id=${semesterId}&entry_id=${entryId}`)

export const swapMyLessons = (semesterId: number, classId: number, a: number, b: number) =>
  apiPost<MyClassTimetable>(
    `/my-homeroom/classes/${classId}/swap?semester_id=${semesterId}`,
    { entry_a_id: a, entry_b_id: b })

/** 409 的錯誤內容是 {message, conflicts};其他錯誤是一句話 */
export function swapErrorText(e: unknown): string {
  const detail = (e as ApiError).detail as unknown
  if (detail && typeof detail === 'object') {
    const d = detail as { message?: string; conflicts?: string[] }
    return [d.message, ...(d.conflicts ?? [])].filter(Boolean).join(';')
  }
  return (e as Error).message
}

/** 「12/20(六) 23:59」 */
export function whenText(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso)
  if (!m) return iso
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  const wd = '日一二三四五六'[d.getDay()]
  return `${Number(m[2])}/${Number(m[3])}(${wd}) ${m[4]}:${m[5]}`
}
