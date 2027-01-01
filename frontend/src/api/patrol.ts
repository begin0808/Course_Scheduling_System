// 手機/平板巡堂(v1.9.22)
import { apiDelete, apiGet, apiPost, apiPut } from '@/api/client'

export interface PatrolAccess {
  enabled: boolean // 學校有沒有開放
  can_view_all: boolean
  can_setup: boolean
  can_patrol: boolean
}
export interface PatrolSetup {
  enabled: boolean
  teaching_options: string[]
  learning_options: string[]
  user_ids: number[]
  candidates: { id: number; display_name: string; username: string }[]
}
export interface RoundCell {
  target: string // 「c12」班級 /「a34」社團這類大型跑班的一組
  name: string
  subject: string // 空 = 這一節沒有課
  teacher: string
  room: string
  note: string // 代課/調課/併班/自習/停課/請假待處理
  is_group: boolean
}
export interface RoundPeriod {
  period_no: number
  name: string
  start: string
  end: string
  cells: RoundCell[]
}
export interface RoundSection {
  table_name: string // 全校只有一套節次表時為空
  state: string // in_class / upcoming / …;不是今天時為空
  message: string
  now_label: string
  current: number | null // 現在這一節(下課時為下一節)
  periods: RoundPeriod[]
}
export interface PatrolRecord {
  id: number
  date: string
  period_no: number
  period_name: string
  target: string
  target_name: string
  subject: string
  teacher: string
  room: string
  note: string
  teaching: string[]
  learning: string[]
  remark: string
  patroller_name: string
  is_mine: boolean
  created_at: string
}
export interface Round {
  date: string
  weekday: number
  time: string
  title: string
  legend: string
  teaching_options: string[]
  learning_options: string[]
  message: string
  note: string
  sections: RoundSection[]
  records: PatrolRecord[]
}
export interface PatrolRecordInput {
  date: string
  period_no: number
  target: string
  teaching: string[]
  learning: string[]
  remark: string
}

export const getPatrolAccess = () => apiGet<PatrolAccess>('/patrol/access')
export const getPatrolSetup = () => apiGet<PatrolSetup>('/patrol/setup')
export const setPatrolEnabled = (enabled: boolean) =>
  apiPut<PatrolSetup>('/patrol/enabled', { enabled })
export const savePatrolSetup = (
  body: Pick<PatrolSetup, 'teaching_options' | 'learning_options' | 'user_ids'>,
) => apiPut<PatrolSetup>('/patrol/setup', body)

export const getRound = (semesterId: number, opts: { date?: string; at?: string } = {}) => {
  const q = new URLSearchParams({ semester_id: String(semesterId), ...opts })
  return apiGet<Round>(`/patrol/round?${q}`)
}
export const savePatrolRecord = (semesterId: number, body: PatrolRecordInput) =>
  apiPost<PatrolRecord>(`/patrol/records?semester_id=${semesterId}`, body)
export const deletePatrolRecord = (id: number) => apiDelete<void>(`/patrol/records/${id}`)
export const listPatrolRecords = (semesterId: number, from: string, to: string, q = '') => {
  const p = new URLSearchParams({
    semester_id: String(semesterId), date_from: from, date_to: to, q,
  })
  return apiGet<{ title: string; records: PatrolRecord[]; truncated: boolean }>(`/patrol/records?${p}`)
}

/** 列印「這一節」:一班一列的直式清單(新分頁) */
export function openPatrolPeriod(semesterId: number, date: string, time: string) {
  const q = new URLSearchParams({ semester_id: String(semesterId), at: `${date}T${time}:00` })
  window.open(`/patrol-period/print?${q}`, '_blank')
}
/** 列印查詢到的巡堂紀錄(新分頁) */
export function openPatrolRecords(semesterId: number, from: string, to: string, q: string) {
  const p = new URLSearchParams({ semester_id: String(semesterId), from, to, q })
  window.open(`/patrol-records/print?${p}`, '_blank')
}
