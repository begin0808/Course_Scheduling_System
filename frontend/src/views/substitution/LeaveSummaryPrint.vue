<script setup lang="ts">
// 假單調代課總表列印頁(v1.9.14):一張假單印一張 A4,給教務處留存。
// 個別的調課單、代課單是發給老師的;這張把同一張假單的每一節怎麼處理、誰接手、
// 哪天補課、代課怎麼計費整理在一起。請好幾天的假也印在同一張。
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import type { ApiError } from '@/api/client'
import { getLeaveSummary } from '@/api/leaves'
import type { AffectedPeriod, LeaveSummary } from '@/api/leaves'
import { listSubstitutionTypes } from '@/api/substitutions'
import { shortDate } from './logText'

const route = useRoute()
const data = ref<LeaveSummary | null>(null)
const types = ref<Record<string, string>>({})
const error = ref('')
const loading = ref(true)
const printedAt = new Date().toLocaleString('zh-TW', { hour12: false })

const leave = computed(() => data.value?.leave ?? null)
// 已取消的節次(假單改短、調課取消)不上總表
const periods = computed(() =>
  (leave.value?.affected_periods ?? []).filter((p) => p.status !== 'cancelled'))
const covers = computed(() =>
  (leave.value?.homeroom_covers ?? []).filter((c) => c.status !== 'cancelled'))

const hhmm = (t: string | null) => (t ? t.slice(0, 5) : '')

const leaveRange = computed(() => {
  const l = leave.value
  if (!l) return ''
  if (l.start_date === l.end_date) {
    if (!l.start_time && !l.end_time) return `${shortDate(l.start_date)} 全天`
    return `${shortDate(l.start_date)} ${hhmm(l.start_time)}~${hhmm(l.end_time)}`
  }
  const from = `${shortDate(l.start_date)} ${hhmm(l.start_time)}`.trim()
  const to = `${shortDate(l.end_date)} ${hhmm(l.end_time)}`.trim()
  return `${from} ~ ${to}`
})

const counts = computed(() => {
  const by: Record<string, number> = {}
  for (const p of periods.value) {
    const key = p.sub_type ? (types.value[p.sub_type] ?? p.sub_type) : '尚未安排'
    by[key] = (by[key] ?? 0) + 1
  }
  return Object.entries(by).map(([k, n]) => `${k} ${n} 節`).join('、')
})

function disposition(p: AffectedPeriod): string {
  if (!p.sub_type) return p.is_past ? '待補登' : '尚未安排'
  if (p.sub_type === 'swap' && p.tri_teacher_name) return '三角調課'
  return types.value[p.sub_type] ?? p.sub_type
}

function makeup(p: AffectedPeriod): string {
  if (p.sub_type !== 'swap' || !p.swap_date) return ''
  const name = leave.value?.teacher_name ?? ''
  const back = `${name} ${shortDate(p.swap_date)} ${p.swap_period_name}補課`
  if (!p.tri_teacher_name) return back
  // 三角調課:乙來上這一節,丙去上乙空出來的那一節,請假的老師再補丙的課
  const tri = p.tri_date ? `${shortDate(p.tri_date)} ${p.tri_period_name}` : p.tri_period_name
  return `${p.tri_teacher_name} ${tri}代${p.handler_name};${back}`
}

function billing(p: AffectedPeriod): string {
  if (p.sub_type !== 'substitute') return ''
  const hours = p.counts_toward_hours === false ? '(鐘點不計)' : ''
  return `${p.funding_source || ''}${hours}`
}

function coverHandler(c: { handler_name: string | null; no_cover: boolean; is_past: boolean }) {
  if (c.handler_name) return c.handler_name
  if (c.no_cover) return '不需代導'
  return c.is_past ? '待補登' : '尚未安排'
}

function doPrint() {
  window.print()
}
function doClose() {
  window.close()
}

onMounted(async () => {
  const id = Number(route.query.leave_id)
  try {
    const [summary, t] = await Promise.all([getLeaveSummary(id), listSubstitutionTypes()])
    data.value = summary
    types.value = t
  } catch (e) {
    error.value = (e as ApiError).message || '無法產生總表'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="sheet">
    <div class="no-print toolbar">
      <button type="button" data-testid="summary-print" @click="doPrint">列印</button>
      <button type="button" @click="doClose">關閉</button>
    </div>

    <p v-if="loading" class="empty">載入中…</p>
    <p v-else-if="error" class="empty" data-testid="summary-error">{{ error }}</p>

    <template v-else-if="leave && data">
      <header class="head">
        <h1 class="school">{{ data.school_name }}</h1>
        <h2 class="title">請假調代課總表</h2>
        <div class="meta"><span>{{ data.semester_label }}</span></div>
      </header>

      <table class="grid info" data-testid="summary-info">
        <tbody>
          <tr>
            <th>請假教師</th><td data-testid="summary-teacher">{{ leave.teacher_name }}</td>
            <th>假別</th><td>{{ leave.leave_type_label }}</td>
          </tr>
          <tr>
            <th>請假期間</th><td colspan="3" data-testid="summary-range">{{ leaveRange }}</td>
          </tr>
          <tr v-if="leave.reason">
            <th>事由</th><td colspan="3" class="left">{{ leave.reason }}</td>
          </tr>
          <tr v-if="leave.status === 'cancelled'">
            <th>狀態</th><td colspan="3" class="left">這張假單已取消</td>
          </tr>
        </tbody>
      </table>

      <p class="count" data-testid="summary-count">
        受影響的課共 {{ periods.length }} 節<template v-if="periods.length">:{{ counts }}</template>
      </p>

      <table v-if="periods.length" class="grid" data-testid="summary-table">
        <thead>
          <tr>
            <th style="width: 13%">日期</th>
            <th style="width: 9%">節次</th>
            <th style="width: 15%">班級 / 科目</th>
            <th style="width: 10%">處置</th>
            <th style="width: 11%">代課 / 調課教師</th>
            <th>補課日期與節次</th>
            <th style="width: 15%">計費方式</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in periods" :key="p.id" data-testid="summary-row">
            <td>{{ shortDate(p.date) }}</td>
            <td>{{ p.period_name }}</td>
            <td>{{ p.class_names }} {{ p.subject_name }}</td>
            <td :class="{ pending: !p.sub_type }">{{ disposition(p) }}</td>
            <td>{{ p.handler_name ?? '' }}</td>
            <td class="left">{{ makeup(p) }}</td>
            <td>{{ billing(p) }}</td>
          </tr>
        </tbody>
      </table>

      <table v-if="covers.length" class="grid covers" data-testid="summary-covers">
        <thead>
          <tr><th>代導日期</th><th>時段</th><th>班級</th><th>代導教師</th></tr>
        </thead>
        <tbody>
          <tr v-for="c in covers" :key="c.id">
            <td>{{ shortDate(c.date) }}</td>
            <td>{{ c.part_label }}</td>
            <td>{{ c.class_name }}</td>
            <td>{{ coverHandler(c) }}</td>
          </tr>
        </tbody>
      </table>

      <footer class="foot">
        <span>請假教師:__________　教學組長:__________　教務主任:__________</span>
      </footer>
      <p class="printed">登記人:{{ leave.created_by_name }}　列印時間:{{ printedAt }}</p>
    </template>
  </div>
</template>

<style scoped>
.sheet {
  max-width: 780px;
  margin: 0 auto;
  padding: 24px;
  color: #000;
  background: #fff;
  font-family: "Microsoft JhengHei", "PingFang TC", sans-serif;
}
.toolbar { display: flex; gap: 8px; justify-content: flex-end; margin-bottom: 16px; }
.toolbar button {
  padding: 6px 16px; cursor: pointer; border: 1px solid #888; border-radius: 4px; background: #f4f4f4;
}
.head { text-align: center; margin-bottom: 12px; }
.school { font-size: 22px; margin: 0 0 4px; }
.title { font-size: 18px; font-weight: 600; letter-spacing: 4px; margin: 0 0 6px; }
.meta { font-size: 14px; }
.grid { border-collapse: collapse; width: 100%; font-size: 13px; }
.grid th, .grid td { border: 1px solid #000; padding: 5px 6px; text-align: center; }
.grid th { background: #eee; }
.grid td.left { text-align: left; }
.grid td.pending { font-weight: 600; }
.info th { width: 14%; }
.count { font-size: 14px; margin: 12px 2px 6px; }
.grid.covers { margin-top: 14px; }
.empty { text-align: center; padding: 40px 0; font-size: 15px; }
.foot { margin-top: 28px; font-size: 14px; }
.printed { margin-top: 10px; font-size: 12px; color: #444; text-align: right; }

@media print {
  @page { size: A4; margin: 14mm; }
  .no-print { display: none !important; }
  .sheet { max-width: none; padding: 0; }
  .grid tr { break-inside: avoid; }
}
</style>
