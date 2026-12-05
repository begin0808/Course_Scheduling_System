// 上課日對調(v1.7.10):兩天整天、上午或下午對調課表;全校、年級或指定班級。

import { apiDelete, apiGet, apiPost, apiPut } from '@/api/client'

export type DayPart = 'all_day' | 'morning' | 'afternoon'

export const DAY_PART_LABELS: Record<DayPart, string> = {
  all_day: '整天',
  morning: '上午',
  afternoon: '下午',
}

export interface DaySwap {
  id: number
  date_a: string
  date_b: string
  part: DayPart
  whole_school: boolean
  class_ids: number[]
  reason: string
  target_text: string // 「全校」「七年級」「801、802」
  part_text: string // 「整天」「上午」「下午」
  text: string // 「12/9(三) 與 12/11(五) 整天對調」
  created_by_name: string
}

export interface DaySwapIn {
  date_a: string
  date_b: string
  part: DayPart
  whole_school: boolean
  class_ids: number[]
  reason: string
}

export interface DaySwapCheck {
  /** 老師同一節要上兩堂、換過來的課落在不可排時段、那一天沒有這一節 */
  problems: string[]
  /** 那兩天已經登記的請假與調課(照原本的課表列出的,要重新處理) */
  conflicts: string[]
  published: boolean
}

export interface DaySwapSaved extends DaySwapCheck {
  item: DaySwap
}

export const listDaySwaps = (semesterId: number) =>
  apiGet<DaySwap[]>(`/day-swaps?semester_id=${semesterId}`)
export const checkDaySwap = (semesterId: number, body: DaySwapIn, swapId?: number | null) =>
  apiPost<DaySwapCheck>(
    `/day-swaps/check?semester_id=${semesterId}${swapId ? `&swap_id=${swapId}` : ''}`, body)
export const createDaySwap = (semesterId: number, body: DaySwapIn) =>
  apiPost<DaySwapSaved>(`/day-swaps?semester_id=${semesterId}`, body)
export const updateDaySwap = (id: number, body: DaySwapIn) =>
  apiPut<DaySwapSaved>(`/day-swaps/${id}`, body)
export const deleteDaySwap = (id: number) => apiDelete<void>(`/day-swaps/${id}`)
