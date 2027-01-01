<script setup lang="ts">
// 巡堂紀錄查詢(v1.9.22):依日期與關鍵字(班級、老師、科目、巡堂人員)查,要紙本再列印。
// 教學組長、教務主任看全部;被指定的巡堂人員只看得到自己填的(後端把關)。
import {
  NAlert, NButton, NDataTable, NDatePicker, NEmpty, NInput, NPopconfirm, NSelect, NSpace, NText, useMessage,
} from 'naive-ui'
import type { DataTableColumns } from 'naive-ui'
import { computed, h, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { ApiError } from '@/api/client'
import { deletePatrolRecord, listPatrolRecords, openPatrolRecords } from '@/api/patrol'
import type { PatrolRecord } from '@/api/patrol'
import { defaultSemester, listSemesters } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import { publishedSemesters } from '@/api/timetables'
import { usePatrolStore } from '@/stores/patrol'
import { shortDate } from '@/views/substitution/logText'
import PatrolSetup from './PatrolSetup.vue'

const DAY = 86_400_000
const router = useRouter()
const message = useMessage()
const patrol = usePatrolStore()
const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const midnight = new Date(new Date().setHours(0, 0, 0, 0)).getTime()
const range = ref<[number, number]>([midnight - 6 * DAY, midnight])
const keyword = ref('')
const rows = ref<PatrolRecord[]>([])
const truncated = ref(false)
const loading = ref(false)
const error = ref('')
const ready = ref(false)

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
function iso(ts: number): string {
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
function clock(iso8601: string): string {
  const d = new Date(iso8601)
  return `${d.getMonth() + 1}/${d.getDate()} ${d.toTimeString().slice(0, 5)}`
}

// 列印用的是畫面上這次查詢的條件,不是改到一半還沒查的
const shown = ref({ from: '', to: '', q: '' })
let latest = 0
async function search() {
  if (sid.value === null) return
  const mine = ++latest
  loading.value = true
  error.value = ''
  const cond = { from: iso(range.value[0]), to: iso(range.value[1]), q: keyword.value.trim() }
  try {
    const r = await listPatrolRecords(sid.value, cond.from, cond.to, cond.q)
    if (mine !== latest) return
    rows.value = r.records
    truncated.value = r.truncated
    shown.value = cond
  } catch (e) {
    if (mine !== latest) return
    rows.value = []
    error.value = (e as ApiError).status === 403
      ? '學校目前沒有開放手機巡堂,或您不是巡堂人員。' : (e as ApiError).message || '查詢失敗'
  } finally {
    if (mine === latest) loading.value = false
  }
}
function onRange(v: [number, number] | null) {
  if (!v) return
  range.value = v
  void search()
}
function onSemester(id: number) {
  sid.value = id
  void search()
}
function print() {
  if (sid.value !== null) openPatrolRecords(sid.value, shown.value.from, shown.value.to, shown.value.q)
}
async function remove(r: PatrolRecord) {
  try {
    await deletePatrolRecord(r.id)
    message.success('已刪除這筆紀錄')
  } catch (e) {
    message.error((e as ApiError).message || '刪除失敗')
  }
  await search()
}

const columns = computed<DataTableColumns<PatrolRecord>>(() => [
  { title: '日期', key: 'date', width: 110, render: (r) => shortDate(r.date) },
  { title: '節次', key: 'period_name', width: 80 },
  { title: '班級', key: 'target_name', width: 90 },
  { title: '科目', key: 'subject', width: 110 },
  { title: '教師', key: 'teacher', width: 110 },
  { title: '授課情形', key: 'teaching', width: 130, render: (r) => r.teaching.join('、') },
  { title: '學生學習', key: 'learning', width: 130, render: (r) => r.learning.join('、') },
  { title: '備註', key: 'remark', minWidth: 120, render: (r) => [r.note, r.remark].filter(Boolean).join(';') },
  {
    title: '巡堂人員', key: 'patroller_name', width: 120,
    render: (r) => h('div', [r.patroller_name, h('div', { class: 'clock' }, clock(r.created_at))]),
  },
  {
    title: '', key: 'actions', width: 70,
    render: (r) => (r.is_mine || patrol.access?.can_setup
      ? h(NPopconfirm, { onPositiveClick: () => remove(r) }, {
        trigger: () => h(NButton, { size: 'tiny', 'data-testid': 'pt-delete' }, { default: () => '刪除' }),
        default: () => `刪除 ${shortDate(r.date)} ${r.period_name} ${r.target_name} 的紀錄?`,
      }) : null),
  },
])

onMounted(async () => {
  await patrol.fetch()
  ready.value = true
  try {
    semesters.value = await (patrol.access?.can_view_all ? listSemesters() : publishedSemesters())
  } catch (e) {
    error.value = (e as ApiError).message || '無法載入學期'
  }
  if (semesters.value.length) onSemester(defaultSemester(semesters.value).id)
})
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center">
      <h2 style="margin: 0">巡堂紀錄</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        placeholder="選擇學期" @update:value="onSemester"
      />
      <n-button
        v-if="patrol.access?.can_patrol" type="primary" data-testid="pt-go"
        @click="router.push({ name: 'patrol' })"
      >
        開始巡堂
      </n-button>
    </n-space>

    <PatrolSetup v-if="ready && patrol.access?.can_setup" @change="patrol.fetch()" />

    <n-space align="center">
      <n-date-picker
        :value="range" type="daterange" :clearable="false" data-testid="pt-range" @update:value="onRange"
      />
      <n-input
        v-model:value="keyword" clearable placeholder="班級、老師、科目或巡堂人員" style="width: 240px"
        :input-props="{ 'aria-label': '搜尋巡堂紀錄' }" data-testid="pt-keyword"
        @keyup.enter="search" @clear="keyword = ''; search()"
      />
      <n-button data-testid="pt-search" @click="search">查詢</n-button>
      <n-button :disabled="!rows.length" data-testid="pt-print" @click="print">列印</n-button>
      <n-text v-if="!error" depth="3" data-testid="pt-count">共 {{ rows.length }} 筆</n-text>
    </n-space>

    <n-text v-if="patrol.access && !patrol.access.can_view_all" depth="3">這裡只列出您自己填的紀錄。</n-text>
    <n-alert v-if="truncated" type="warning" :bordered="false">
      筆數太多,只列出最近的 {{ rows.length }} 筆;請縮短日期範圍。
    </n-alert>
    <n-alert v-if="error" type="error" :bordered="false" data-testid="pt-error">{{ error }}</n-alert>
    <n-empty v-else-if="!loading && !rows.length" description="這段期間沒有巡堂紀錄" data-testid="pt-empty" />
    <n-data-table
      v-else :columns="columns" :data="rows" :loading="loading" size="small" :scroll-x="1080"
      :row-key="(r: PatrolRecord) => r.id" :pagination="{ pageSize: 50 }" data-testid="pt-table"
    />
  </n-space>
</template>

<style scoped>
:deep(.clock) { font-size: 12px; color: #666; }
</style>
