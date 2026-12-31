// 配課(排課單位 / 配課 / 鐘點統計)API 型別與呼叫封裝。

import { apiGet, apiPost, apiPut, request } from '@/api/client'
import type { RoomType } from '@/api/basedata'

export interface ClassBrief {
  id: number
  name: string
  grade: number
}
export interface SchedulingUnit {
  id: number
  semester_id: number
  unit_type: 'single' | 'group' | 'alternate'
  name: string
  classes: ClassBrief[]
}
/** 單雙週(v1.3.0):odd = 只上單週、even = 只上雙週;null = 每週都上 */
export type WeekParity = 'odd' | 'even'
export const WEEK_LABELS: Record<WeekParity, string> = { odd: '單週', even: '雙週' }
export interface AssignmentTeacher {
  teacher_id: number
  is_lead: boolean
  name: string
}
export interface BlockRule {
  id?: number
  block_size: number
  count_per_week: number
}
export interface Assignment {
  id: number
  semester_id: number
  scheduling_unit: SchedulingUnit
  subject: { id: number; name: string }
  periods_per_week: number
  required_room_type: RoomType | null
  room_id: number | null
  lock_room: boolean
  teachers: AssignmentTeacher[]
  block_rules: BlockRule[]
  week_parity: WeekParity | null
}
export interface TeacherLoad {
  teacher_id: number
  name: string
  base_periods: number
  admin_reduction: number
  target: number
  assigned: number
  delta: number
  max_overtime: number // 超鐘點上限(節);0 = 學校未設限
  over_limit: boolean  // delta 已超過上限
  tutoring?: boolean   // 寒暑假輔導學期(v1.4.22):不比應授、不算超鐘點
}
export interface ClassLoad {
  class_id: number
  name: string
  grade: number
  assigned: number
  capacity: number
  over_capacity: boolean
}

export interface AssignmentPayload {
  class_id?: number | null
  scheduling_unit_id?: number | null
  subject_id: number
  periods_per_week: number
  teachers: { teacher_id: number; is_lead: boolean }[]
  block_rules: { block_size: number; count_per_week: number }[]
  required_room_type?: RoomType | null
  room_id?: number | null
  lock_room?: boolean
  week_parity?: WeekParity | null
}

// ── 跑班群組 ──
export const listGroups = (semesterId: number) =>
  apiGet<SchedulingUnit[]>(`/scheduling-units?semester_id=${semesterId}`)
export const createGroup = (semesterId: number, body: { name: string; class_ids: number[] }) =>
  apiPost<SchedulingUnit>(`/scheduling-units?semester_id=${semesterId}`, body)
export const deleteGroup = (id: number) => request<void>('DELETE', `/scheduling-units/${id}`)

// ── 單雙週組(v1.3.0):一個班,單週一筆、雙週一筆,同一格隔週輪流 ──
export const listAlternates = (semesterId: number) =>
  apiGet<SchedulingUnit[]>(`/alternate-units?semester_id=${semesterId}`)
export const createAlternate = (semesterId: number, body: { class_id: number; name?: string }) =>
  apiPost<SchedulingUnit>(`/alternate-units?semester_id=${semesterId}`, body)

// ── 配課 ──
export const listAssignments = (semesterId: number) =>
  apiGet<Assignment[]>(`/assignments?semester_id=${semesterId}`)
export const createAssignment = (semesterId: number, body: AssignmentPayload) =>
  apiPost<Assignment>(`/assignments?semester_id=${semesterId}`, body)
export const updateAssignment = (id: number, body: AssignmentPayload) =>
  request<Assignment>('PATCH', `/assignments/${id}`, body)
export const deleteAssignment = (id: number) => request<void>('DELETE', `/assignments/${id}`)
/** 批次清除場地類型(v1.9.20):只清類型,指定場地不變 */
export const clearRoomType = (semesterId: number, assignmentIds: number[]) =>
  apiPost<{ cleared: number }>(`/assignments/clear-room-type?semester_id=${semesterId}`,
    { assignment_ids: assignmentIds })

// ── 統計 ──
export const teacherLoad = (semesterId: number) =>
  apiGet<TeacherLoad[]>(`/assignments/teacher-load?semester_id=${semesterId}`)
export const classLoad = (semesterId: number) =>
  apiGet<ClassLoad[]>(`/assignments/class-load?semester_id=${semesterId}`)

// ── 超鐘點明細與畢業試算(v1.7.7):年級由高到低、同一班先標滿 ──
export interface OvertimeItem {
  assignment_id: number
  class_label: string
  subject_name: string
  periods: number
  overtime_periods: number
  graduating: boolean
}
export interface TeacherOvertime {
  teacher_id: number
  name: string
  target: number
  assigned: number
  overtime: number
  after_graduation: number
  items: OvertimeItem[]
  marked: number // 課表上指定的超鐘點節數(v1.9.7)
  marked_slots: string[] // 「週一第三節」…
}
export interface GradeOption {
  key: string
  label: string
  graduating_default: boolean
}
export interface OvertimeReport {
  tutoring: boolean
  grades: GradeOption[]
  graduating: string[]
  teachers: TeacherOvertime[]
  marks_in_use: boolean // v1.9.9:學期裡有人在課表上標過超鐘點節次(沒有就不列那一欄)
}
/** graduating 不給 = 用預設(各學制最高年級);給空陣列 = 不選任何年級 */
export function overtimeQuery(semesterId: number, graduating?: string[]): string {
  const p = new URLSearchParams({ semester_id: String(semesterId) })
  if (graduating !== undefined) {
    if (graduating.length === 0) p.append('graduating', '')
    for (const g of graduating) p.append('graduating', g)
  }
  return p.toString()
}
export const getOvertime = (semesterId: number, graduating?: string[]) =>
  apiGet<OvertimeReport>(`/assignments/overtime?${overtimeQuery(semesterId, graduating)}`)

// ── 排課相關的校務設定(管理員)──
export interface SchedulingSettings {
  /** 超鐘點上限(節):教師配課最多可超出應授節數幾節。0 = 不限制 */
  max_overtime: number
}
export const getSchedulingSettings = () =>
  apiGet<SchedulingSettings>('/settings/scheduling')
export const saveSchedulingSettings = (body: SchedulingSettings) =>
  apiPut<SchedulingSettings>('/settings/scheduling', body)

// ── 示範資料(管理員,僅限全新系統)──
export interface DemoDataStatus {
  available: boolean
  reason: string
  school_name: string
}
export interface DemoDataResult {
  semester_id: number
  school_name: string
  classes: number
  teachers: number
  subjects: number
  rooms: number
  assignments: number
  total_periods: number
  max_overtime_used: number
  under_target: number
}
export const demoDataStatus = () => apiGet<DemoDataStatus>('/demo-data')
export const loadDemoData = () => apiPost<DemoDataResult>('/demo-data')

// ── 學校資訊(管理員)──
export interface SchoolSettings {
  /** 校名。顯示於介面、匯出課表、通知信與 A4 公告單 */
  school_name: string
}
export const getSchoolSettings = () => apiGet<SchoolSettings>('/settings/school')
export const saveSchoolSettings = (body: SchoolSettings) =>
  apiPut<SchoolSettings>('/settings/school', body)
