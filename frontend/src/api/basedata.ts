// 基礎資料(教師/科目/場地/班級)API 型別與呼叫封裝。

import { apiGet, apiPost, request } from '@/api/client'

export type RoomType = 'normal' | 'special' | 'workshop' | 'outdoor'
export type ClassTrack = 'elementary' | 'junior_high' | 'senior_high' | 'comprehensive' | 'vocational'
export type TeacherRuleType = 'unavailable' | 'avoid' | 'prefer'

export interface SubjectBrief {
  id: number
  name: string
}
export interface Subject {
  id: number
  semester_id: number
  name: string
  /** 排列順序(v1.9.15):小的在前 */
  sort_order?: number
  domain: string | null
  required_room_type: RoomType | null
  default_block_size: number
  /** 主科(國英數等):自動排課會盡量把主科排在上午 */
  is_major: boolean
  /** 人資網對應(v1.9.13):國教署選單的類別/領域/科目/子科目;都空白 = 匯出時自動猜 */
  hr_category?: string | null
  hr_domain?: string | null
  hr_subject?: string | null
  hr_sub_subject?: string | null
}
/** 人資網對應的下拉選單(類別 → 領域 → 科目 → 子科目),value 以 | 串起整條路徑 */
export interface HrOption {
  label: string
  value: string
  children?: HrOption[]
}
export interface SubjectHrOptions {
  options: HrOption[]
  /** 還沒設定的科目,系統依名稱猜的對應(subject id → 路徑) */
  guesses: Record<string, string>
}
export const HR_SEP = '|'
/** 科目存的四個欄位 → 下拉選單的路徑;沒設定回 null */
export function hrPath(s: Partial<Subject>): string | null {
  if (!s.hr_category || !s.hr_domain || !s.hr_subject) return null
  return [s.hr_category, s.hr_domain, s.hr_subject, s.hr_sub_subject].filter(Boolean).join(HR_SEP)
}
/** 路徑 → 畫面上顯示的文字 */
export const hrText = (path: string) => path.split(HR_SEP).join(' ／ ')
export interface Teacher {
  id: number
  semester_id: number
  name: string
  /** 排列順序(v1.9.15):小的在前 */
  sort_order?: number
  base_periods: number
  admin_title: string | null
  admin_reduction: number
  is_external: boolean
  is_active: boolean
  subjects: SubjectBrief[]
  email: string | null
  phone: string | null
  line_id: string | null
  user_id: number | null
}
export interface BindableAccount {
  id: number
  username: string
  display_name: string
}
export interface TeacherTimeRule {
  id?: number
  weekday: number
  period_no: number
  rule_type: TeacherRuleType
}
export interface Room {
  id: number
  semester_id: number
  name: string
  /** 排列順序(v1.9.15):小的在前 */
  sort_order?: number
  room_type: RoomType
  capacity: number | null
  subjects: SubjectBrief[]
}
export interface ClassUnit {
  id: number
  semester_id: number
  grade: number
  name: string
  /** 排列順序(v1.9.15):小的在前 */
  sort_order?: number
  track: ClassTrack
  department: string | null
  student_count: number | null
  homeroom_teacher_id: number | null
  homeroom_teacher: SubjectBrief | null
  period_table_id: number | null
}

/** 調整順序(v1.9.15):照 ids 的先後重排這幾筆,其他資料位置不動 */
export type SortKind = 'subjects' | 'teachers' | 'rooms' | 'class-units'
export const setSortOrder = (kind: SortKind, ids: number[]) =>
  request<void>('PUT', '/sort-order', { kind, ids })

/**
 * 把清單裡某一筆移到新位置,回傳新的 id 順序(給 setSortOrder)。
 * sameGroup:只能在同一組裡移動(班級只能在同一年級裡前後調)。
 */
export function movedIds<T extends { id: number }>(
  items: T[], id: number, target: number, sameGroup?: (a: T, b: T) => boolean,
): number[] | null {
  const from = items.findIndex((x) => x.id === id)
  if (from < 0) return null
  let members = items
  if (sameGroup) members = items.filter((x) => sameGroup(x, items[from]))
  const pos = members.findIndex((x) => x.id === id)
  const to = Math.max(0, Math.min(members.length - 1, target))
  if (to === pos) return null
  const ids = members.map((x) => x.id)
  ids.splice(pos, 1)
  ids.splice(to, 0, id)
  return ids
}

export const ROOM_TYPE_LABELS: Record<RoomType, string> = {
  normal: '普通教室',
  special: '專科教室',
  workshop: '實習工場',
  outdoor: '戶外',
}
export const TRACK_LABELS: Record<ClassTrack, string> = {
  elementary: '國小',
  junior_high: '國中',
  senior_high: '普通型高中',
  comprehensive: '綜合型高中',
  vocational: '技術型高中',
}
export const RULE_TYPE_LABELS: Record<TeacherRuleType, string> = {
  unavailable: '不可排',
  avoid: '盡量避開',
  prefer: '偏好',
}

// ── 科目 ──
export const listSubjects = (semesterId: number, q?: string) =>
  apiGet<Subject[]>(`/subjects?semester_id=${semesterId}${q ? `&q=${encodeURIComponent(q)}` : ''}`)
export const createSubject = (semesterId: number, body: Partial<Subject>) =>
  apiPost<Subject>(`/subjects?semester_id=${semesterId}`, body)
export const updateSubject = (id: number, body: Partial<Subject>) =>
  request<Subject>('PATCH', `/subjects/${id}`, body)
export const deleteSubject = (id: number) => request<void>('DELETE', `/subjects/${id}`)
export const getSubjectHrOptions = (semesterId: number) =>
  apiGet<SubjectHrOptions>(`/subjects/hr-options?semester_id=${semesterId}`)

// ── 教師 ──
export const listTeachers = (semesterId: number, q?: string) =>
  apiGet<Teacher[]>(`/teachers?semester_id=${semesterId}${q ? `&q=${encodeURIComponent(q)}` : ''}`)
export const createTeacher = (semesterId: number, body: Record<string, unknown>) =>
  apiPost<Teacher>(`/teachers?semester_id=${semesterId}`, body)
export const updateTeacher = (id: number, body: Record<string, unknown>) =>
  request<Teacher>('PATCH', `/teachers/${id}`, body)
export const deleteTeacher = (id: number) => request<void>('DELETE', `/teachers/${id}`)
export const listBindableAccounts = (semesterId: number, currentTeacherId?: number) =>
  apiGet<BindableAccount[]>(
    `/teachers/bindable-accounts?semester_id=${semesterId}` +
      (currentTeacherId ? `&current_teacher_id=${currentTeacherId}` : ''),
  )
/** 教師的登入帳號(事後補開、重設密碼;建好即綁定該教師) */
export interface TeacherAccount {
  id: number
  username: string
  display_name: string
  must_change_password: boolean
  is_active: boolean // 停用後無法登入,帳號與歷史資料仍保留
  /** 密碼留空時系統產生的初始密碼,只在建立/重設這次回應出現(v1.6.0) */
  initial_password?: string | null
}

/** 刪除教師會連帶失去的東西(刪除前先讓使用者看清楚) */
export interface TeacherDeleteImpact {
  teacher_id: number
  teacher_name: string
  leave_requests: number
  substitutions: number
  assignments: number
  homeroom_classes: number
  account_username: string
}
// 密碼沒填就不送,由系統產生初始密碼(v1.6.0)
export const createTeacherAccount = (teacherId: number, username: string, password?: string | null) =>
  apiPost<TeacherAccount>(`/teachers/${teacherId}/account`, password ? { username, password } : { username })
export const getTeacherAccount = (teacherId: number) =>
  apiGet<TeacherAccount | null>(`/teachers/${teacherId}/account`)
export const setTeacherAccountActive = (teacherId: number, isActive: boolean) =>
  apiPost<TeacherAccount>(`/teachers/${teacherId}/account/active`, { is_active: isActive })
export const getTeacherDeleteImpact = (teacherId: number) =>
  apiGet<TeacherDeleteImpact>(`/teachers/${teacherId}/delete-impact`)
export const resetTeacherPassword = (teacherId: number, password?: string | null) =>
  apiPost<TeacherAccount>(`/teachers/${teacherId}/account/reset-password`,
    password ? { password } : {})
export const getTimeRules = (id: number) => apiGet<TeacherTimeRule[]>(`/teachers/${id}/time-rules`)
export const replaceTimeRules = (id: number, rules: TeacherTimeRule[]) =>
  request<TeacherTimeRule[]>('PUT', `/teachers/${id}/time-rules`, rules)

/** 這位教師在草稿/已發布課表中,落在「不可排」時段的一節課。 */
export interface TimeRuleConflict {
  timetable_id: number
  timetable_name: string
  timetable_status: string
  weekday: number
  period_no: number
  text: string // 「週三第二節 701 國文」
}
export const getTimeRuleConflicts = (id: number) =>
  apiGet<TimeRuleConflict[]>(`/teachers/${id}/time-rules/conflicts`)

// ── 場地 ──
export const listRooms = (semesterId: number, q?: string) =>
  apiGet<Room[]>(`/rooms?semester_id=${semesterId}${q ? `&q=${encodeURIComponent(q)}` : ''}`)
export const createRoom = (semesterId: number, body: Record<string, unknown>) =>
  apiPost<Room>(`/rooms?semester_id=${semesterId}`, body)
export const updateRoom = (id: number, body: Record<string, unknown>) =>
  request<Room>('PATCH', `/rooms/${id}`, body)
export const deleteRoom = (id: number) => request<void>('DELETE', `/rooms/${id}`)

// ── 班級 ──
export const listClassUnits = (semesterId: number, q?: string) =>
  apiGet<ClassUnit[]>(
    `/class-units?semester_id=${semesterId}${q ? `&q=${encodeURIComponent(q)}` : ''}`,
  )
export const createClassUnit = (semesterId: number, body: Record<string, unknown>) =>
  apiPost<ClassUnit>(`/class-units?semester_id=${semesterId}`, body)
export const updateClassUnit = (id: number, body: Record<string, unknown>) =>
  request<ClassUnit>('PATCH', `/class-units/${id}`, body)
export const deleteClassUnit = (id: number) => request<void>('DELETE', `/class-units/${id}`)
