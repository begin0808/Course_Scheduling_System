// 課表上指定的超鐘點節次(v1.9.7):組長在教師課表逐格標「超」,匯出時加註「(超)」。

import { apiGet, apiPut } from '@/api/client'

export interface SlotRef {
  weekday: number
  period_no: number
}
export interface TeacherSlots {
  teacher_id: number
  name: string
  overtime: number | null // 依配課算的超鐘點節數;教師角色看不到(null)
  marked: number | null // 已標、而且那一格還有課的節數
  slots: SlotRef[] // 算數的標記
  stale: SlotRef[] // 課表重新發布後,那一格已經沒有這位老師的課
  updated_at: string | null // v1.9.8:最後修改時間(從沒標過為 null)
  updated_by: string | null
}
// v1.9.8:整個學期的超鐘點節次鎖定;鎖定後不能改,要改先解鎖
export interface OvertimeLock {
  locked: boolean
  locked_at: string | null
  locked_by: string | null
}

export const listOvertimeSlots = (semesterId: number) =>
  apiGet<TeacherSlots[]>(`/overtime-slots?semester_id=${semesterId}`)
export const putOvertimeSlots = (semesterId: number, teacherId: number, slots: SlotRef[]) =>
  apiPut<TeacherSlots>(`/overtime-slots/${teacherId}?semester_id=${semesterId}`, { slots })
export const getOvertimeLock = (semesterId: number) =>
  apiGet<OvertimeLock>(`/overtime-slots/lock?semester_id=${semesterId}`)
export const putOvertimeLock = (semesterId: number, locked: boolean) =>
  apiPut<OvertimeLock>(`/overtime-slots/lock?semester_id=${semesterId}`, { locked })
