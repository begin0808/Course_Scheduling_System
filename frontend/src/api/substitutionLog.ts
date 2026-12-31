// 今日調代課看板與調代課日誌(M4-4)。

import { apiGet, apiPut } from '@/api/client'
import { download } from '@/api/exports'
import type { CoverLog } from '@/api/homeroomCovers'

export interface LogEntry {
  affected_period_id: number
  date: string
  weekday: number
  period_no: number
  period_name: string
  start_time: string | null
  end_time: string | null
  class_names: string
  subject_name: string
  room_name: string
  absent_teacher_id: number
  absent_teacher_name: string
  leave_type: string
  leave_type_label: string
  status: string
  status_label: string
  disposed: boolean
  sub_type: string | null
  sub_type_label: string | null
  handler_teacher_id: number | null
  handler_name: string | null
  counts_toward_hours: boolean | null
  swap_date: string | null
  swap_period_name: string
  swap_class_names: string
  swap_subject_name: string
  note: string
  // leave:請假的那一節。swap_makeup:調課補課日被換來的那一節——原任教師是對調的老師、
  // 接手是回來補課的請假教師,swap_* 反過來指回請假那一節
  row_kind: 'leave' | 'swap_makeup'
  // 三角調課(v1.4.20):請假那一列另記丙與乙原本那一節;swap_makeup 列的 swap_* 是
  // 「來上的老師自己空出來的那一節」
  is_triangle: boolean
  tri_teacher_name: string
  tri_date: string | null
  tri_period_name: string
}

export interface DailyBoard {
  date: string
  weekday: number
  school_name: string
  semester_label: string
  entries: LogEntry[]
  homeroom_covers: CoverLog[] // 當天的代導(v1.4.0)
}

export interface LogFilters {
  teacherId?: number | null
  dateFrom?: string | null
  dateTo?: string | null
  leaveType?: string | null
}

export const getDailyBoard = (semesterId: number, on?: string | null): Promise<DailyBoard> =>
  apiGet(`/daily-board?semester_id=${semesterId}` + (on ? `&on=${on}` : ''))

export const getSubstitutionLog = (
  semesterId: number, f: LogFilters = {},
): Promise<LogEntry[]> => {
  const p = new URLSearchParams({ semester_id: String(semesterId) })
  if (f.teacherId) p.set('teacher_id', String(f.teacherId))
  if (f.dateFrom) p.set('date_from', f.dateFrom)
  if (f.dateTo) p.set('date_to', f.dateTo)
  if (f.leaveType) p.set('leave_type', f.leaveType)
  return apiGet(`/substitution-log?${p.toString()}`)
}

// ── 巡堂表(v1.2.12)──
export interface PatrolCell {
  subject: string
  teacher: string
  room: string
  note: string // 代課/調課/併班/自習/停課/請假待處理;大型群組為「見分組巡堂單」
}
export interface PatrolPage {
  date: string
  table_name: string // 全校只有一套節次表時為空
  first_ordinal: number
  last_ordinal: number
  classes: string[]
  rows: { ordinal: number; name: string; cells: PatrolCell[] }[]
  note?: string // 上課日對調(v1.7.10):「上午對調:上 12/11(五) 的課」
}
export interface PatrolGroupList {
  date: string
  group_name: string
  period_name: string
  items: { no: number; subject: string; teacher: string; room: string; note: string }[]
}
export interface PatrolSheets {
  title: string
  legend: string
  pages: PatrolPage[]
  group_lists: PatrolGroupList[]
}

export const getPatrolSheets = (semesterId: number, from: string, to: string): Promise<PatrolSheets> =>
  apiGet(`/patrol-sheets?semester_id=${semesterId}&date_from=${from}&date_to=${to}`)

/** 在新分頁開啟巡堂表列印頁(不套側邊欄) */
export function openPatrolSheets(semesterId: number, from: string, to: string = from) {
  window.open(`/patrol-sheets/print?semester_id=${semesterId}&from=${from}&to=${to}`, '_blank')
}

/** 巡堂表 Excel:內容與列印頁相同,下載後可自行增減欄位、填巡堂人員 */
export const exportPatrolSheets = (semesterId: number, from: string, to: string = from): Promise<void> =>
  download(`/patrol-sheets.xlsx?semester_id=${semesterId}&date_from=${from}&date_to=${to}`, '巡堂表.xlsx')

// ── 全校教師週總表(v1.4.14)──
export type TeacherWeekKind = 'normal' | 'off' | 'pending' | 'cover' | 'swap'
export interface TeacherWeekItem {
  text: string // 「801 數學」
  kind: TeacherWeekKind // off/pending 劃掉;cover 藍字;swap 紅字
  note: string // 「陳師代」「代王師」「調10/30_56」
}
export interface TeacherWeekSheets {
  title: string
  legend: string
  teachers: { id: number; name: string; role: string }[]
  weeks: {
    monday: string
    rows: { date: string; ordinal: number; period_name: string; cells: TeacherWeekItem[][] }[]
  }[]
}

export const getTeacherWeekSheets = (
  semesterId: number, from: string, weeks: number,
): Promise<TeacherWeekSheets> =>
  apiGet(`/teacher-week-sheets?semester_id=${semesterId}&date_from=${from}&weeks=${weeks}`)

/** 在新分頁開啟教師週總表列印頁(不套側邊欄) */
export function openTeacherWeekSheets(semesterId: number, from: string, weeks: number) {
  window.open(`/teacher-week/print?semester_id=${semesterId}&from=${from}&weeks=${weeks}`, '_blank')
}

/** 教師週總表 Excel:一週一個分頁,下載後可再修改 */
export const exportTeacherWeekSheets = (semesterId: number, from: string, weeks: number): Promise<void> =>
  download(
    `/teacher-week-sheets.xlsx?semester_id=${semesterId}&date_from=${from}&weeks=${weeks}`,
    '教師週總表.xlsx',
  )

export interface PatrolSettings {
  legend: string
}
export const getPatrolSettings = () => apiGet<PatrolSettings>('/settings/patrol')
export const savePatrolSettings = (body: PatrolSettings) =>
  apiPut<PatrolSettings>('/settings/patrol', body)

// ── 儀表板即時概況(v1.3.3)──
export interface LiveCell {
  class_name: string
  subject: string
  teacher: string
  room: string
  note: string // 代課/調課/併班/自習/停課/請假待處理
}
export interface LiveSection {
  table_name: string // 全校只有一套節次表時為空
  /** in_class 上課中 / upcoming 下課中(列下一節)/ before_school / after_school / no_class / no_times */
  state: string
  message: string
  now_label: string // 下課、早自習、午休…
  period_name: string
  start: string
  end: string
  cells: LiveCell[]
}
export interface LiveOverview {
  date: string
  weekday: number
  time: string
  message: string
  sections: LiveSection[]
}

/** 空堂查詢(v1.9.21) */
export interface FreeTeacher {
  teacher_id: number
  name: string
  subjects: string[]
  is_external: boolean
  at_school: boolean // 當天有課,已經在校
  note: string // 停課空出來的:「原本的課停課(…)」
}
export interface FreePeriod {
  period_no: number
  name: string
  start: string | null
  end: string | null
  free: FreeTeacher[]
  busy: { teacher_id: number; name: string; reason: string }[]
}
export interface FreeReport {
  date: string
  message: string // 查不出來的原因;有內容時 sections 為空
  sections: { table_name: string; periods: FreePeriod[] }[]
}
export const getFreeTeachers = (semesterId: number, date: string): Promise<FreeReport> =>
  apiGet(`/free-teachers?semester_id=${semesterId}&date=${date}`)

export const getLiveOverview = (semesterId: number): Promise<LiveOverview> =>
  apiGet(`/live-overview?semester_id=${semesterId}`)
