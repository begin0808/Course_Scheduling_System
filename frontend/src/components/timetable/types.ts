// TimetableGrid 元件的共用型別。此元件為純展示+事件元件,不含商業邏輯:
// 拖曳中的內容、衝突判定、放下結果一律由父層決定並以 props/events 溝通。

export interface PeriodCell {
  weekday: number // 1=週一 …
  period_no: number // 當日節次順序(含休息時段)
  name: string // 顯示名稱,如「第一節」「午休」
  type: string // 'regular'(可排課)| morning/lunch/homeroom/reserved(反灰)
  label?: string // 不排課格子自己的名稱(v1.9.11),有填就取代整列的名稱
  start_time?: string | null // 'HH:MM' 或 'HH:MM:SS'
  end_time?: string | null
}

export interface GridEntry {
  id: number | string
  weekday: number
  period_no: number
  subject: string
  teacher?: string
  room?: string
  note?: string // 補充說明,如跨節次表的實際上課時間「11:10–11:50」
  locked?: boolean
  span?: number // 連堂長度(佔用連續節數),預設 1
  // 單雙週(v1.3.0):'單' / '雙'。同一格有單週、雙週兩堂時,格子裡上下各列一行
  week?: '單' | '雙'
  // 某一週實際課表(v1.4.15)的異動:off 原本的課沒上(劃線)、pending 請假待處理、
  // cover 代課/併班、swap 調課。沒有異動時不設
  change?: 'off' | 'pending' | 'cover' | 'swap'
  // 卡片右上角的小標籤(v1.9.7 課表上指定的超鐘點節次:「超」)
  badge?: string
}

// 拖曳中的內容(對元件不透明,僅用於回傳給父層決策)
export interface DragData {
  source: 'tray' | 'grid'
  entryId?: number | string
  [k: string]: unknown
}

export interface DropTarget {
  weekday: number
  period_no: number
}

// 父層在拖曳過程回填的可放/衝突判定,元件據此渲染綠框/紅框與原因
export interface DropFeedback extends DropTarget {
  ok: boolean
  reason?: string
}

export interface DragEventPayload extends DropTarget {
  data: DragData | null
}

// 點選互換用的卡片標記(v1.9.0 導師調整課表):
// selected 選中的那節、ok 可以和它互換、no 不能和它換、movable 可以選、fixed 不能動
export type CardMark = 'selected' | 'ok' | 'no' | 'movable' | 'fixed'
