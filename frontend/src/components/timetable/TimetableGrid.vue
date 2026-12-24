<script setup lang="ts">
import { computed } from 'vue'
import type { CardMark, DragData, DropFeedback, GridEntry, PeriodCell } from './types'

const props = withDefaults(defineProps<{
  periods: PeriodCell[]
  entries?: GridEntry[]
  numWeekdays?: number
  readonly?: boolean
  dragging?: DragData | null // 父層告知目前拖曳中的內容(供 check feedback)
  feedback?: DropFeedback | null // 父層回填的可放/衝突判定
  dayLabels?: Record<number, string> | null // 表頭改寫成日期(某一週實際課表,v1.4.15)
  compact?: boolean // 精簡:欄寬、格高縮小,排課工作台的年級檢視兩班並排用(v1.7.3)
  // 點選互換用的卡片標記(以格位 id 為鍵,v1.9.0 導師調整課表):
  // selected 選中的那節、ok 可以和它互換、no 不能換、fixed 不能動(科任、鎖定…)
  marks?: Record<string, CardMark> | null
  titles?: Record<string, string> | null // 卡片滑過去的說明(不能換的原因)
}>(), {
  entries: () => [],
  numWeekdays: undefined,
  readonly: false,
  dragging: null,
  feedback: null,
  dayLabels: null,
  compact: false,
  marks: null,
  titles: null,
})

const emit = defineEmits<{
  dragstart: [data: DragData]
  dragend: []
  check: [payload: { weekday: number; period_no: number; data: DragData | null }]
  drop: [payload: { weekday: number; period_no: number; data: DragData | null }]
  select: [entry: GridEntry]
}>()

const WEEKDAY_LABELS = ['一', '二', '三', '四', '五', '六', '日']

const weekdays = computed(() => {
  const max = props.numWeekdays ?? Math.max(5, ...props.periods.map((p) => p.weekday))
  return Array.from({ length: max }, (_, i) => i + 1)
})
const periodNos = computed(() =>
  [...new Set(props.periods.map((p) => p.period_no))].sort((a, b) => a - b))

const periodMap = computed(() => {
  const m = new Map<string, PeriodCell>()
  for (const p of props.periods) m.set(`${p.weekday}-${p.period_no}`, p)
  return m
})
// 各節次的代表資訊(取任一天),用於左欄的節次名稱與時間
const periodInfo = computed(() => {
  const m = new Map<number, PeriodCell>()
  for (const p of props.periods) if (!m.has(p.period_no)) m.set(p.period_no, p)
  return m
})
const entryMap = computed(() => {
  const m = new Map<string, GridEntry>()
  for (const e of props.entries) {
    const k = `${e.weekday}-${e.period_no}`
    if (!m.has(k)) m.set(k, e) // 代表卡片(拖曳、點選用):單雙週那一格取單週那堂
  }
  return m
})
// 單雙週的格子:單週、雙週兩堂上下並列(v1.3.0)
const weekMap = computed(() => {
  const m = new Map<string, GridEntry[]>()
  for (const e of props.entries) {
    if (!e.week) continue
    const k = `${e.weekday}-${e.period_no}`
    m.set(k, [...(m.get(k) ?? []), e].sort((a, b) => (a.week === '單' ? -1 : 1) - (b.week === '單' ? -1 : 1)))
  }
  return m
})
// 連堂佔用的下方格位(跳過不渲染)
const coveredSet = computed(() => {
  const s = new Set<string>()
  const nos = periodNos.value
  for (const e of props.entries) {
    const span = e.span ?? 1
    if (span <= 1) continue
    const idx = nos.indexOf(e.period_no)
    for (let k = 1; k < span; k++) {
      const pp = nos[idx + k]
      if (pp !== undefined) s.add(`${e.weekday}-${pp}`)
    }
  }
  return s
})

function fmt(t?: string | null): string {
  return t ? t.slice(0, 5) : ''
}
function weekdayLabel(w: number): string {
  return props.dayLabels?.[w] ?? `星期${WEEKDAY_LABELS[w - 1] ?? w}`
}
function periodLabelName(p: number): string {
  return periodInfo.value.get(p)?.name ?? `第${p}節`
}
function periodTime(p: number): string {
  const info = periodInfo.value.get(p)
  if (!info?.start_time) return ''
  return `${fmt(info.start_time)}-${fmt(info.end_time)}`
}
function key(w: number, p: number): string {
  return `${w}-${p}`
}
function periodAt(w: number, p: number): PeriodCell | undefined {
  return periodMap.value.get(key(w, p))
}
function entryAt(w: number, p: number): GridEntry | undefined {
  const weeks = weekMap.value.get(key(w, p))
  return weeks?.[0] ?? entryMap.value.get(key(w, p))
}
function weeksAt(w: number, p: number): GridEntry[] {
  return weekMap.value.get(key(w, p)) ?? []
}
function isCovered(w: number, p: number): boolean {
  return coveredSet.value.has(key(w, p))
}
function isRegular(w: number, p: number): boolean {
  return periodAt(w, p)?.type === 'regular'
}
function cardDraggable(e: GridEntry): boolean {
  return !props.readonly && !e.locked
}
function cellStyle(w: number, p: number, rowIdx: number) {
  const e = entryAt(w, p)
  const span = e?.span ?? 1
  return {
    gridColumn: `${w + 1}`,
    gridRow: span > 1 ? `${rowIdx + 2} / span ${span}` : `${rowIdx + 2}`,
  }
}
function cellClass(w: number, p: number) {
  const period = periodAt(w, p)
  const fb = props.feedback
  const isFbCell = fb && fb.weekday === w && fb.period_no === p
  return {
    'is-nodef': !period,
    'is-blocked': !!period && period.type !== 'regular',
    'is-regular': !!period && period.type === 'regular',
    'has-entry': !!entryAt(w, p),
    'is-droppable': !!isFbCell && fb!.ok,
    'is-conflict': !!isFbCell && !fb!.ok,
  }
}
function feedbackReason(w: number, p: number): string | null {
  const fb = props.feedback
  if (fb && !fb.ok && fb.weekday === w && fb.period_no === p) return fb.reason ?? '衝突'
  return null
}

function onCardDragStart(e: GridEntry, ev: DragEvent) {
  if (!cardDraggable(e)) {
    ev.preventDefault()
    return
  }
  const data: DragData = { source: 'grid', entryId: e.id }
  ev.dataTransfer?.setData('application/json', JSON.stringify(data))
  if (ev.dataTransfer) ev.dataTransfer.effectAllowed = 'move'
  emit('dragstart', data)
}
function onCellCheck(w: number, p: number, ev: DragEvent) {
  if (props.readonly || !isRegular(w, p) || entryAt(w, p)) return
  ev.preventDefault() // 允許放下
  emit('check', { weekday: w, period_no: p, data: props.dragging })
}
function onCellDrop(w: number, p: number, ev: DragEvent) {
  if (props.readonly || !isRegular(w, p) || entryAt(w, p)) return
  ev.preventDefault()
  let data: DragData | null = props.dragging
  const raw = ev.dataTransfer?.getData('application/json')
  if (raw) {
    try {
      data = JSON.parse(raw) as DragData
    } catch {
      /* 保留 props.dragging */
    }
  }
  emit('drop', { weekday: w, period_no: p, data })
  emit('dragend')
}
</script>

<template>
  <div class="tg-wrap" :class="{ 'tg-compact': compact }">
    <div
      class="tg-grid"
      :style="{ gridTemplateColumns: compact
        ? `56px repeat(${weekdays.length}, minmax(64px, 1fr))`
        : `92px repeat(${weekdays.length}, minmax(88px, 1fr))` }"
    >
      <div class="tg-corner" :style="{ gridColumn: '1', gridRow: '1' }" />
      <div
        v-for="w in weekdays" :key="`h${w}`" class="tg-head"
        :style="{ gridColumn: `${w + 1}`, gridRow: '1' }"
      >
        {{ weekdayLabel(w) }}
      </div>

      <template v-for="(p, i) in periodNos" :key="`p${p}`">
        <div class="tg-period" :style="{ gridColumn: '1', gridRow: `${i + 2}` }">
          <div class="tg-period-name">{{ periodLabelName(p) }}</div>
          <div class="tg-period-time">{{ periodTime(p) }}</div>
        </div>

        <template v-for="w in weekdays" :key="`${w}-${p}`">
          <div
            v-if="!isCovered(w, p)"
            class="tg-cell" :class="cellClass(w, p)" :style="cellStyle(w, p, i)"
            :data-weekday="w" :data-period="p"
            @dragenter="onCellCheck(w, p, $event)"
            @dragover="onCellCheck(w, p, $event)"
            @drop="onCellDrop(w, p, $event)"
          >
            <div
              v-if="entryAt(w, p)"
              class="tg-card"
              :class="{
                'is-locked': entryAt(w, p)!.locked,
                [`is-change-${entryAt(w, p)!.change}`]: !!entryAt(w, p)!.change,
                [`is-mark-${marks?.[String(entryAt(w, p)!.id)]}`]: !!marks?.[String(entryAt(w, p)!.id)],
              }"
              :data-change="entryAt(w, p)!.change"
              :data-mark="marks?.[String(entryAt(w, p)!.id)]"
              :data-entry-id="entryAt(w, p)!.id"
              :title="titles?.[String(entryAt(w, p)!.id)]"
              :draggable="cardDraggable(entryAt(w, p)!)"
              @dragstart="onCardDragStart(entryAt(w, p)!, $event)"
              @dragend="emit('dragend')"
              @click="emit('select', entryAt(w, p)!)"
            >
              <span v-if="entryAt(w, p)!.locked" class="tg-lock" title="已鎖定">🔒</span>
              <span v-if="entryAt(w, p)!.badge" class="tg-badge" data-testid="tg-badge">
                {{ entryAt(w, p)!.badge }}
              </span>
              <template v-if="weeksAt(w, p).length">
                <div
                  v-for="x in weeksAt(w, p)" :key="x.id" class="tg-week-line" data-testid="tg-week"
                >
                  <span class="tg-week-tag">{{ x.week }}</span>
                  <span class="tg-subject">{{ x.subject }}</span>
                  <span v-if="x.teacher" class="tg-teacher">{{ x.teacher }}</span>
                </div>
              </template>
              <template v-else>
                <div class="tg-subject">{{ entryAt(w, p)!.subject }}</div>
                <div v-if="entryAt(w, p)!.teacher" class="tg-teacher">{{ entryAt(w, p)!.teacher }}</div>
                <div v-if="entryAt(w, p)!.room" class="tg-room">{{ entryAt(w, p)!.room }}</div>
              </template>
              <div v-if="entryAt(w, p)!.note" class="tg-note" data-testid="tg-note">{{ entryAt(w, p)!.note }}</div>
            </div>
            <div
              v-else-if="!isRegular(w, p)" class="tg-blocked-label"
              :class="{ 'has-label': !!periodAt(w, p)?.label }" data-testid="tg-blocked-label"
            >
              {{ periodAt(w, p)?.label || periodAt(w, p)?.name || '—' }}
            </div>
            <div v-else-if="feedbackReason(w, p)" class="tg-reason" :title="feedbackReason(w, p)!">
              {{ feedbackReason(w, p) }}
            </div>
          </div>
        </template>
      </template>
    </div>
  </div>
</template>

<style scoped>
.tg-wrap { overflow-x: auto; }
.tg-grid {
  display: grid;
  gap: 4px;
  min-width: max-content;
}
.tg-corner { }
.tg-head {
  text-align: center; font-weight: 600; padding: 6px 4px;
  background: rgba(128, 128, 128, 0.1); border-radius: 4px;
}
.tg-period {
  display: flex; flex-direction: column; justify-content: center;
  padding: 4px 6px; background: rgba(128, 128, 128, 0.06); border-radius: 4px;
}
.tg-period-name { font-size: 13px; font-weight: 600; }
.tg-period-time { font-size: 11px; opacity: 0.6; }
.tg-cell {
  min-height: 56px; border: 1px solid var(--n-border-color, #e2e2e2);
  border-radius: 4px; padding: 2px;
}
.tg-cell.is-blocked, .tg-cell.is-nodef {
  background: repeating-linear-gradient(45deg, rgba(128,128,128,0.06),
    rgba(128,128,128,0.06) 6px, rgba(128,128,128,0.12) 6px, rgba(128,128,128,0.12) 12px);
}
.tg-cell.is-droppable { outline: 2px solid #0d7a43; outline-offset: -2px; }  /* 主色,見 src/theme.ts */
.tg-cell.is-conflict { outline: 2px solid #d03050; outline-offset: -2px; background: rgba(208,48,80,0.06); }
.tg-blocked-label { font-size: 12px; opacity: 0.55; text-align: center; padding-top: 14px; }
/* 不排課格子自己的名稱(v1.9.11,如「教學研究」):比整列名稱清楚一點 */
.tg-blocked-label.has-label { opacity: 0.85; font-weight: 600; }
.tg-reason { font-size: 12px; color: #d03050; text-align: center; padding-top: 12px; }
.tg-card {
  height: 100%; box-sizing: border-box; border-radius: 4px; padding: 4px 6px;
  background: rgba(24, 160, 88, 0.12); border: 1px solid rgba(24, 160, 88, 0.4);
  cursor: grab; position: relative;
}
.tg-card.is-locked { background: rgba(128, 128, 128, 0.15); border-color: rgba(128,128,128,0.45); cursor: default; }
.tg-lock { position: absolute; top: 2px; right: 4px; font-size: 11px; }
.tg-badge {
  position: absolute; top: 2px; right: 3px; padding: 0 4px; border-radius: 3px;
  background: #d03050; color: #fff; font-size: 11px; font-weight: 700; line-height: 16px;
}
.tg-subject { font-weight: 600; font-size: 13px; }
.tg-teacher { font-size: 12px; opacity: 0.85; }
.tg-room { font-size: 11px; opacity: 0.65; }
.tg-note { font-size: 11px; font-weight: 600; color: #b45309; }
.tg-week-line { display: flex; align-items: baseline; gap: 4px; flex-wrap: wrap; line-height: 1.35; }
.tg-week-line + .tg-week-line { border-top: 1px dashed rgba(24, 160, 88, 0.45); margin-top: 2px; padding-top: 2px; }
/* 某一週實際課表的異動(v1.4.15):顏色與教師週總表一致 */
.tg-card.is-change-cover { background: rgba(31, 79, 216, 0.12); border-color: rgba(31, 79, 216, 0.6); }
.tg-card.is-change-cover .tg-note { color: #1f4fd8; }
.tg-card.is-change-swap { background: rgba(208, 0, 0, 0.10); border-color: rgba(208, 0, 0, 0.55); }
.tg-card.is-change-swap .tg-note { color: #d00000; }
.tg-card.is-change-off { background: rgba(128, 128, 128, 0.10); border: 1px dashed rgba(128, 128, 128, 0.6); }
.tg-card.is-change-off .tg-subject, .tg-card.is-change-off .tg-teacher { text-decoration: line-through; opacity: 0.6; }
.tg-card.is-change-off .tg-note { color: inherit; opacity: 0.8; }
.tg-card.is-change-pending { background: rgba(192, 88, 0, 0.10); border-color: rgba(192, 88, 0, 0.6); }
.tg-card.is-change-pending .tg-subject, .tg-card.is-change-pending .tg-teacher { text-decoration: line-through; }
.tg-card.is-change-pending .tg-note { color: #c05800; }
/* 點選互換(v1.9.0):選中的那節、可以換的、不能換的、不能動的 */
.tg-card.is-mark-selected { outline: 3px solid #0d7a43; outline-offset: -1px; background: rgba(24, 160, 88, 0.28); cursor: pointer; }
.tg-card.is-mark-ok { outline: 2px dashed #0d7a43; outline-offset: -1px; cursor: pointer; }
.tg-card.is-mark-movable { cursor: pointer; }
.tg-card.is-mark-no { opacity: 0.45; cursor: not-allowed; }
.tg-card.is-mark-fixed { background: rgba(128, 128, 128, 0.12); border-color: rgba(128, 128, 128, 0.4); cursor: default; }
/* 精簡模式欄寬固定在卡片寬度內:衝堂原因等長字自動換行,不把整張課表撐寬 */
.tg-compact .tg-grid { gap: 3px; min-width: 0; }
.tg-compact .tg-reason {
  padding-top: 2px; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.tg-compact .tg-cell { min-height: 44px; }
.tg-compact .tg-head { padding: 4px 2px; font-size: 13px; }
.tg-compact .tg-period { padding: 2px 4px; }
.tg-compact .tg-period-name { font-size: 12px; }
.tg-compact .tg-period-time { display: none; }
.tg-compact .tg-card { padding: 2px 4px; }
.tg-compact .tg-subject { font-size: 12px; }
.tg-compact .tg-teacher { font-size: 11px; }
.tg-compact .tg-room, .tg-compact .tg-reason { font-size: 11px; }
.tg-compact .tg-subject, .tg-compact .tg-teacher { overflow-wrap: anywhere; }
.tg-week-tag {
  font-size: 11px; font-weight: 700; border-radius: 3px; padding: 0 3px;
  background: rgba(24, 160, 88, 0.22);
}
</style>
