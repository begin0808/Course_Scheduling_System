<script setup lang="ts">
// 空堂查詢(v1.9.21):選一天,列出每一節有哪些老師有空。不必先登記請假,
// 協調代課、找人監考時先查得到人
import {
  NAlert, NDatePicker, NEmpty, NSelect, NSpace, NSpin, NSwitch, NTag, NText,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import { getFreeTeachers } from '@/api/substitutionLog'
import type { FreeReport } from '@/api/substitutionLog'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import { freeLabel, pickFree, subjectsOf } from './freeTeachers'

const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const now = new Date()
const dateTs = ref<number>(new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime())
const report = ref<FreeReport | null>(null)
const loading = ref(false)
const error = ref('')
const subject = ref<string | null>(null)
const atSchoolOnly = ref(false)
const showBusy = ref(false)

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const subjectOptions = computed(() =>
  subjectsOf(report.value).map((s) => ({ label: s, value: s })))

function toISODate(ts: number): string {
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
const weekdayText = computed(() => `星期${'日一二三四五六'[new Date(dateTs.value).getDay()]}`)
const hhmm = (t: string | null) => t?.slice(0, 5) ?? ''

// 連續換日期時,只採用最後一次查詢的結果
let latest = 0
async function reload() {
  if (sid.value === null) return
  const mine = ++latest
  loading.value = true
  error.value = ''
  try {
    const r = await getFreeTeachers(sid.value, toISODate(dateTs.value))
    if (mine !== latest) return
    report.value = r
    if (subject.value && !subjectsOf(r).includes(subject.value)) subject.value = null
  } catch (e) {
    if (mine !== latest) return
    report.value = null
    error.value = (e as ApiError).message || '查詢失敗'
  } finally {
    if (mine === latest) loading.value = false
  }
}
async function onSemesterChange(id: number) {
  sid.value = id
  await reload()
}
async function onDateChange(ts: number | null) {
  if (ts === null) return
  dateTs.value = ts
  await reload()
}

onMounted(async () => {
  semesters.value = await listSemesters()
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center">
      <h2 style="margin: 0">空堂查詢</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        placeholder="選擇學期" @update:value="onSemesterChange"
      />
      <n-date-picker
        :value="dateTs" type="date" data-testid="ft-date" @update:value="onDateChange"
      />
      <n-text>{{ weekdayText }}</n-text>
    </n-space>

    <n-text depth="3">
      依已發布課表列出這一天每一節有空的老師,已扣掉當天請假、已安排代課或調課,以及「時段規則」設為不可排的老師。
      要安排代課,請先登記請假,再到「調代課處理」指派。
    </n-text>

    <n-space align="center">
      <n-select
        v-model:value="subject" :options="subjectOptions" clearable filterable
        placeholder="全部科目" style="width: 180px" data-testid="ft-subject"
      />
      <n-switch
        v-model:value="atSchoolOnly" aria-label="只看當天已在校的老師" data-testid="ft-at-school"
      />
      <n-text>只看當天已在校的老師</n-text>
      <n-switch
        v-model:value="showBusy" aria-label="列出沒空的老師與原因" data-testid="ft-busy-switch"
      />
      <n-text>列出沒空的老師與原因</n-text>
    </n-space>

    <n-empty v-if="!semesters.length" description="請先建立學期" />
    <n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>
    <n-spin :show="loading">
      <n-empty
        v-if="report?.message" :description="report.message" data-testid="ft-message"
      />
      <n-space v-else-if="report" vertical size="large">
        <div v-for="s in report.sections" :key="s.table_name" data-testid="ft-section">
          <h3 v-if="s.table_name" class="table-name">{{ s.table_name }}</h3>
          <table class="data-table">
            <thead>
              <tr>
                <th class="col-period">節次</th>
                <th>有空的老師</th>
                <th v-if="showBusy">沒空的老師</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="p in s.periods" :key="p.period_no" data-testid="ft-row">
                <td>
                  {{ p.name }}
                  <n-text v-if="p.start" depth="3" class="clock">
                    {{ hhmm(p.start) }}–{{ hhmm(p.end) }}
                  </n-text>
                </td>
                <td>
                  <n-space size="small">
                    <n-tag
                      v-for="t in pickFree(p.free, subject, atSchoolOnly)" :key="t.teacher_id"
                      size="small" :type="t.at_school ? 'success' : 'default'"
                      data-testid="ft-free"
                    >
                      {{ freeLabel(t) }}
                    </n-tag>
                  </n-space>
                  <n-text v-if="!pickFree(p.free, subject, atSchoolOnly).length" depth="3">
                    沒有符合的老師
                  </n-text>
                </td>
                <td v-if="showBusy" data-testid="ft-busy">
                  <div v-for="t in p.busy" :key="t.teacher_id">
                    {{ t.name }}:<n-text depth="3">{{ t.reason }}</n-text>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <n-text depth="3">綠色:當天有課、已經在校。灰色:當天沒有課,要先確認能不能到校。</n-text>
      </n-space>
    </n-spin>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td {
  border: 1px solid var(--n-border-color, #e0e0e0); padding: 6px 10px; text-align: left;
  vertical-align: top;
}
.data-table th { background: rgba(128, 128, 128, 0.08); font-weight: 600; }
.col-period { width: 110px; }
.clock { display: block; font-size: 12px; }
.table-name { margin: 0 0 8px; }
</style>
