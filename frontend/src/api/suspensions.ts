// 停課日(v1.4.19):全校、年級或指定班級,整天或第幾節到第幾節不上課。

import { apiDelete, apiGet, apiPost, apiPut } from '@/api/client'

export interface Suspension {
  id: number
  start_date: string
  end_date: string
  whole_school: boolean
  class_ids: number[]
  all_day: boolean
  from_ordinal: number | null
  to_ordinal: number | null
  reason: string
  target_text: string // 「全校」「七年級」「701、801」
  period_text: string // 「整天」「第 5~7 節」
  created_by_name: string
}

export interface SuspensionIn {
  start_date: string
  end_date: string
  whole_school: boolean
  class_ids: number[]
  all_day: boolean
  from_ordinal: number | null
  to_ordinal: number | null
  reason: string
}

export interface SuspensionSaved {
  item: Suspension
  /** 停課時段裡已經安排好的請假節次、調課補課、代導(系統不自動改) */
  conflicts: string[]
}

export const listSuspensions = (semesterId: number) =>
  apiGet<Suspension[]>(`/suspensions?semester_id=${semesterId}`)
export const createSuspension = (semesterId: number, body: SuspensionIn) =>
  apiPost<SuspensionSaved>(`/suspensions?semester_id=${semesterId}`, body)
export const updateSuspension = (id: number, body: SuspensionIn) =>
  apiPut<SuspensionSaved>(`/suspensions/${id}`, body)
export const deleteSuspension = (id: number) => apiDelete<void>(`/suspensions/${id}`)

// ── 停課空出來的老師(v1.7.9):排監考、督課用 ──
export interface FreedLesson {
  date: string
  period_name: string
  start_time: string | null
  end_time: string | null
  teacher_id: number
  teacher_name: string
  class_names: string
  subject_name: string
  homeroom: boolean // 停課班級的導師(可能要隨隊)
  on_leave: boolean // 當天這個時段請假,不能用
}
export interface FreedTeacher {
  teacher_id: number
  teacher_name: string
  periods: number // 空出幾節(不含請假的節次)
  homeroom: boolean
  lessons: FreedLesson[]
}
export interface FreedReport {
  published: boolean
  lessons: FreedLesson[]
  teachers: FreedTeacher[]
}
export const getFreedTeachers = (id: number) =>
  apiGet<FreedReport>(`/suspensions/${id}/freed-teachers`)

export interface FreedSlot {
  key: string
  date: string
  period_name: string
  time: string
  lessons: FreedLesson[]
}
/** 依節次分組(同一天、同一節、同一時間);順序沿用後端(日期、時間) */
export function groupBySlot(lessons: FreedLesson[]): FreedSlot[] {
  const out: FreedSlot[] = []
  for (const x of lessons) {
    const time = x.start_time && x.end_time ? `${x.start_time.slice(0, 5)}~${x.end_time.slice(0, 5)}` : ''
    const key = `${x.date}|${x.period_name}|${time}`
    let slot = out.find((s) => s.key === key)
    if (!slot) {
      slot = { key, date: x.date, period_name: x.period_name, time, lessons: [] }
      out.push(slot)
    }
    slot.lessons.push(x)
  }
  return out
}
