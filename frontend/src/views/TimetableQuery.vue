<script setup lang="ts">
import {
  NAlert, NButton, NButtonGroup, NCard, NDatePicker, NEmpty, NPopconfirm, NRadioButton,
  NRadioGroup, NSelect, NSpace, NTag, NText, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { crossTableNote, extraRows } from '@/components/timetable/crossTable'
import { mergeGroups } from '@/components/timetable/groupCells'
import {
  badgeFor, changedText, lockText, markStatus, slotKey, splitSpans,
} from '@/components/timetable/overtimeCells'
import { dayLabels, weekChangeText, weekEntries } from '@/components/timetable/weekCells'
import TimetableGrid from '@/components/timetable/TimetableGrid.vue'
import type { CardMark, GridEntry, PeriodCell } from '@/components/timetable/types'
import {
  getOvertimeLock, listOvertimeSlots, putOvertimeLock, putOvertimeSlots,
} from '@/api/overtimeSlots'
import type { OvertimeLock, SlotRef, TeacherSlots } from '@/api/overtimeSlots'
import {
  getMyTeacher, getPublishedTimetable, getPublishedWeek, publishedSemesters,
} from '@/api/timetables'
import type { NamedBrief, PublicSemester, PublishedTimetable, TimetableWeek } from '@/api/timetables'
import {
  exportBatchZip, exportSchoolPdf, exportSchoolWorkbook, exportTimetable,
} from '@/api/exports'
import type { ExportFmt } from '@/api/exports'
import { defaultSemester } from '@/api/semesters'
import { useAuthStore } from '@/stores/auth'

const semesters = ref<PublicSemester[]>([])
const sid = ref<number | null>(null)
const data = ref<PublishedTimetable | null>(null)
const me = ref<NamedBrief | null>(null)
const loading = ref(true)

const message = useMessage()
const auth = useAuthStore()
const canManage = computed(() =>
  auth.hasRole('admin') || auth.hasRole('scheduler') || auth.hasRole('director'))

const view = ref<'class' | 'teacher' | 'room'>('class')
const classId = ref<number | null>(null)
const teacherId = ref<number | null>(null)
const roomId = ref<number | null>(null)
const exporting = ref(false)

const targetId = computed(() =>
  view.value === 'class' ? classId.value
    : view.value === 'teacher' ? teacherId.value : roomId.value)

async function onExport(fmt: ExportFmt) {
  if (sid.value === null || targetId.value === null) return
  exporting.value = true
  try {
    await exportTimetable(sid.value, view.value, targetId.value, fmt)
  } catch (e) {
    message.error((e as Error).message || '匯出失敗')
  } finally {
    exporting.value = false
  }
}

// 全校匯出跟著目前的檢視走:班級視角出班級版,教師視角出教師版(使用者回報 #22)。
// 場地沒有這個需求,切到場地時不顯示這兩個按鈕。
const batchView = computed<'class' | 'teacher' | null>(() =>
  view.value === 'class' || view.value === 'teacher' ? view.value : null)
const batchLabel = computed(() => (batchView.value === 'teacher' ? '全校教師' : '全校班級'))

// 全校總表、批次 zip 都可以選 Excel 或 PDF(批次 PDF 是 LINE 社群組長要的,v1.4.6)。
// PDF 要在背景渲染,全校約十幾秒,按鈕轉圈並先說一聲,免得以為當掉。
type AllKind = 'school-xlsx' | 'school-pdf' | 'batch-xlsx' | 'batch-pdf'
const exportingAll = ref<AllKind | null>(null)

async function onExportAll(kind: AllKind) {
  if (sid.value === null || batchView.value === null) return
  exporting.value = true
  exportingAll.value = kind
  if (kind.endsWith('pdf')) message.info('正在產生 PDF,全校約需十幾秒,請稍候…')
  try {
    if (kind === 'school-xlsx') await exportSchoolWorkbook(sid.value, batchView.value)
    else if (kind === 'school-pdf') await exportSchoolPdf(sid.value, batchView.value)
    else await exportBatchZip(sid.value, batchView.value, kind === 'batch-pdf' ? 'pdf' : 'xlsx')
  } catch (e) {
    message.error((e as Error).message || '匯出失敗')
  } finally {
    exporting.value = false
    exportingAll.value = null
  }
}

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const classOptions = computed(() =>
  (data.value?.classes ?? []).map((c) => ({ label: `${c.grade}年${c.name}`, value: c.id })))
const teacherOptions = computed(() =>
  (data.value?.teachers ?? []).map((t) => ({ label: t.name, value: t.id })))
const roomOptions = computed(() =>
  (data.value?.rooms ?? []).map((r) => ({ label: r.name, value: r.id })))

async function load(id: number) {
  sid.value = id
  ;[data.value, me.value] = await Promise.all([getPublishedTimetable(id), getMyTeacher(id)])
  otRows.value = []
  otLock.value = null
  otMode.value = false
  if (data.value) {
    try {
      ;[otRows.value, otLock.value] = await Promise.all([
        listOvertimeSlots(id), getOvertimeLock(id),
      ])
    } catch {
      // 讀不到超鐘點標記不影響看課表
    }
  }
  const d = data.value
  if (!d) return
  classId.value = d.classes[0]?.id ?? null
  roomId.value = d.rooms[0]?.id ?? null
  // 教師登入且已綁定 → 預設顯示本人課表
  if (me.value) {
    view.value = 'teacher'
    teacherId.value = me.value.id
  } else {
    teacherId.value = d.teachers[0]?.id ?? null
  }
}

onMounted(async () => {
  try {
    semesters.value = await publishedSemesters()
    if (semesters.value.length) await load(defaultSemester(semesters.value).id)
  } finally {
    loading.value = false
  }
})

const defaultTable = computed(() => {
  const ts = data.value?.period_tables ?? []
  return ts.find((t) => t.is_default) ?? ts[0] ?? null
})
/** 班級視角用該班所屬節次表;教師/場地視角用學期預設表。 */
const activeTable = computed(() => {
  if (view.value === 'class' && classId.value) {
    const c = data.value?.classes.find((x) => x.id === classId.value)
    if (c?.period_table_id) {
      return data.value?.period_tables.find((t) => t.id === c.period_table_id) ?? defaultTable.value
    }
  }
  return defaultTable.value
})
const numWeekdays = computed(() => activeTable.value?.num_weekdays ?? 5)

const shownEntries = computed(() => {
  const all = data.value?.entries ?? []
  if (view.value === 'class') return classId.value ? all.filter((e) => e.class_ids.includes(classId.value!)) : []
  if (view.value === 'teacher') return teacherId.value ? all.filter((e) => e.teacher_ids.includes(teacherId.value!)) : []
  return roomId.value ? all.filter((e) => e.room_id === roomId.value) : []
})
/** 教師/場地視角:預設表沒有、但這位老師(這間場地)用得到的節次列要補上(如高中部的第八節)。 */
const periods = computed<PeriodCell[]>(() => {
  const base = (activeTable.value?.periods ?? []) as PeriodCell[]
  if (view.value === 'class') return base
  return [...base, ...extraRows(
    shownEntries.value, data.value?.classes ?? [], data.value?.period_tables ?? [], activeTable.value,
  ) as PeriodCell[]]
})

// ── 某一週實際課表(v1.4.15,老師建議):選了日期就看那一週調代課之後的樣子,異動標色 ──
const weekTs = ref<number | null>(null)
const weekData = ref<TimetableWeek | null>(null)
const weekError = ref('')
const weekMode = computed(() => weekTs.value !== null && view.value !== 'room')

function isoDate(ts: number): string {
  const d = new Date(ts)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
/** 「12/9(三)」 */
function shortDay(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}(${'日一二三四五六'[new Date(y, m - 1, d).getDay()]})`
}
function shiftWeek(n: number) {
  const base = weekTs.value ?? Date.now()
  const d = new Date(base)
  weekTs.value = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 7 * n).getTime()
}
function thisWeek() {
  const d = new Date()
  weekTs.value = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

async function loadWeek() {
  weekData.value = null
  weekError.value = ''
  if (!weekMode.value || sid.value === null || targetId.value === null) return
  const v = view.value as 'class' | 'teacher'
  try {
    weekData.value = await getPublishedWeek(sid.value, v, targetId.value, isoDate(weekTs.value!))
  } catch (e) {
    weekError.value = (e as Error).message || '無法載入這一週的課表'
  }
}
watch([sid, view, targetId, weekTs], loadWeek)

const weekLabels = computed(() => (weekMode.value && weekData.value ? dayLabels(weekData.value) : null))
const weekChanges = computed(() =>
  weekData.value ? weekChangeText(weekData.value) : { text: '', changed: false })

const fixedEntries = computed<GridEntry[]>(() => {
  // 跑班群組同一節的各組課併成一格(v1.4.13);教師課表本來就只有自己那一組
  const shown = view.value === 'teacher' ? shownEntries.value : mergeGroups(shownEntries.value)
  return shown.map((e) => ({
    id: e.id, weekday: e.weekday, period_no: e.period_no, span: e.span, locked: false,
    subject: e.subject,
    teacher: view.value === 'class' ? e.teachers.join('、') : e.classes.join('、'),
    room: e.room ?? undefined,
    // 教師/場地視角照預設節次表畫格線;另一套節次表的課要標出實際時間
    note: view.value === 'class' ? undefined : crossTableNote(
      e, data.value?.classes ?? [], data.value?.period_tables ?? [], activeTable.value),
    // 單雙週(v1.3.0):同一格單週、雙週兩堂上下並列
    week: e.week_parity === 'odd' ? '單' as const : e.week_parity === 'even' ? '雙' as const : undefined,
  }))
})

// ── 課表上指定的超鐘點節次(v1.9.7):學校慣例由超鐘點老師指定週課表哪幾節是固定超鐘點 ──
// 只在教師課表、固定課表顯示;組長(教學組長)可以點格子標記,改了就存
const otRows = ref<TeacherSlots[]>([])
const otMode = ref(false)
const otSaving = ref(false)
const canMarkOt = computed(() => auth.hasRole('admin') || auth.hasRole('scheduler'))
const otRow = computed(() =>
  view.value === 'teacher' && teacherId.value !== null
    ? otRows.value.find((r) => r.teacher_id === teacherId.value) ?? null
    : null)
const otShown = computed(() => !weekMode.value && otRow.value !== null)
const otMarked = computed(() =>
  new Set((otRow.value?.slots ?? []).map((x) => slotKey(x.weekday, x.period_no))))
const otStatus = computed(() =>
  markStatus(otRow.value?.overtime ?? 0, otRow.value?.marked ?? 0))
watch([teacherId, view, weekMode], () => { otMode.value = false })

// v1.9.8:組長確認大家都標好後鎖定整個學期,鎖定後不能改(避免誤點、學期中改來改去)
const otLock = ref<OvertimeLock | null>(null)
const otLocked = computed(() => otLock.value?.locked === true)
const otLockLabel = computed(() =>
  otLock.value ? lockText(otLock.value.locked_at, otLock.value.locked_by) : '')
const otChanged = computed(() =>
  otRow.value ? changedText(otRow.value.updated_at, otRow.value.updated_by) : '')
// 鎖定前提醒:還有幾位老師標的節數和超鐘點不一樣
const otUnfinished = computed(() =>
  otRows.value.filter((r) => r.overtime !== null && r.marked !== r.overtime).length)
const otLocking = ref(false)
// v1.9.9:學期裡沒人標過、也沒鎖定 = 學校沒這個慣例:不顯示「還差幾節」與鎖定,
// 只留一個不起眼的「標記超鐘點節次」按鈕給要用的組長(按下去就照常顯示)
const otInUse = computed(() =>
  otLocked.value || otRows.value.some((r) => r.slots.length > 0 || r.stale.length > 0))
const otFull = computed(() => otInUse.value || otMode.value)
async function setOtLock(locked: boolean) {
  if (sid.value === null) return
  otLocking.value = true
  try {
    otLock.value = await putOvertimeLock(sid.value, locked)
    if (locked) otMode.value = false
    message.success(locked ? '已鎖定超鐘點節次' : '已解鎖,可以修改超鐘點節次')
  } catch (e) {
    message.error((e as Error).message || '操作失敗')
  } finally {
    otLocking.value = false
  }
}

function periodName(p: number): string {
  return periods.value.find((x) => x.period_no === p)?.name ?? `第${p}節`
}
const otStaleText = computed(() =>
  (otRow.value?.stale ?? [])
    .map((x) => `週${'一二三四五六日'[x.weekday - 1]}${periodName(x.period_no)}`).join('、'))

const teacherEntries = computed<GridEntry[]>(() => {
  if (view.value !== 'teacher' || weekMode.value || !otRow.value) return fixedEntries.value
  const list = otMode.value ? splitSpans(fixedEntries.value) : fixedEntries.value
  return list.map((e) => ({ ...e, badge: badgeFor(e, otMarked.value, periodName) }))
})
const otCardMarks = computed<Record<string, CardMark> | null>(() => {
  if (!otMode.value) return null
  return Object.fromEntries(teacherEntries.value.map((e) => [
    String(e.id), otMarked.value.has(slotKey(e.weekday, e.period_no)) ? 'selected' : 'movable',
  ]))
})

async function saveOt(slots: SlotRef[]) {
  if (sid.value === null || teacherId.value === null) return
  otSaving.value = true
  try {
    const row = await putOvertimeSlots(sid.value, teacherId.value, slots)
    otRows.value = otRows.value.map((r) => (r.teacher_id === row.teacher_id ? row : r))
  } catch (e) {
    message.error((e as Error).message || '儲存失敗')
  } finally {
    otSaving.value = false
  }
}
function onCardSelect(e: GridEntry) {
  if (!otMode.value || otSaving.value || !otRow.value) return
  const key = slotKey(e.weekday, e.period_no)
  const cur = otRow.value.slots
  void saveOt(otMarked.value.has(key)
    ? cur.filter((x) => slotKey(x.weekday, x.period_no) !== key)
    : [...cur, { weekday: e.weekday, period_no: e.period_no }])
}
function clearStale() {
  if (otRow.value) void saveOt(otRow.value.slots)
}

const entries = computed<GridEntry[]>(() =>
  weekMode.value ? (weekData.value ? weekEntries(weekData.value, periods.value) : []) : teacherEntries.value)
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center" :wrap="true">
      <h1 style="margin: 0">課表查詢</h1>
      <n-select
        v-if="semesters.length > 1" :value="sid" :options="semesterOptions"
        style="width: 200px" @update:value="load"
      />
      <n-tag v-if="data" size="small" type="success">
        {{ data.semester_label }} · {{ data.name }}(已發布)
      </n-tag>
    </n-space>

    <n-card v-if="!loading && !data" size="small">
      <n-empty description="目前尚無已發布的課表" data-testid="tq-none" />
    </n-card>

    <template v-else-if="data">
      <n-space align="center" :wrap="true">
        <n-radio-group v-model:value="view">
          <n-radio-button value="class" data-testid="tq-view-class">班級</n-radio-button>
          <n-radio-button value="teacher" data-testid="tq-view-teacher">教師</n-radio-button>
          <n-radio-button value="room" data-testid="tq-view-room">場地</n-radio-button>
        </n-radio-group>
        <n-select
          v-if="view === 'class'" v-model:value="classId" data-testid="tq-class"
          :options="classOptions" style="width: 160px" filterable
        />
        <n-select
          v-else-if="view === 'teacher'" v-model:value="teacherId" data-testid="tq-teacher"
          :options="teacherOptions" style="width: 160px" filterable
        />
        <n-select
          v-else v-model:value="roomId" data-testid="tq-room"
          :options="roomOptions" style="width: 160px" filterable
        />
        <n-tag v-if="me && view === 'teacher' && teacherId === me.id" size="small" type="info">
          本人課表
        </n-tag>
      </n-space>

      <n-space v-if="view !== 'room'" align="center" :wrap="true">
        <n-text depth="3" style="font-size: 13px">看某一週(含調代課):</n-text>
        <n-date-picker
          v-model:value="weekTs" type="date" clearable style="width: 170px"
          placeholder="選日期,清空回固定課表" data-testid="tq-week"
        />
        <n-button-group size="small">
          <n-button data-testid="tq-week-prev" @click="shiftWeek(-1)">上一週</n-button>
          <n-button data-testid="tq-week-this" @click="thisWeek">本週</n-button>
          <n-button data-testid="tq-week-next" @click="shiftWeek(1)">下一週</n-button>
        </n-button-group>
        <n-button v-if="weekTs !== null" size="small" quaternary data-testid="tq-week-clear" @click="weekTs = null">
          回到固定課表
        </n-button>
        <template v-if="weekMode && weekData">
          <n-tag size="small" :type="weekChanges.changed ? 'warning' : 'default'" data-testid="tq-week-tag">
            {{ weekChanges.text }}
          </n-tag>
          <n-space size="small" style="font-size: 12px">
            <span style="color: #1f4fd8">藍:代課、併班</span>
            <span style="color: #d00000">紅:調課</span>
            <span><s>劃線</s>:原本的課沒上</span>
            <span style="color: #c05800">橘:請假還沒安排</span>
          </n-space>
        </template>
        <n-text v-if="weekError" type="error" style="font-size: 12px">{{ weekError }}</n-text>
      </n-space>
      <n-space v-if="weekMode && weekData?.notes?.length" vertical size="small">
        <n-tag
          v-for="n in weekData.notes" :key="n.date" type="info" size="small"
          data-testid="tq-week-swap"
        >
          {{ shortDay(n.date) }} {{ n.text }}
        </n-tag>
      </n-space>

      <n-space align="center" :wrap="true">
        <n-text depth="3" style="font-size: 13px">匯出目前課表:</n-text>
        <n-button-group>
          <n-button
            size="small" :disabled="targetId === null || exporting"
            data-testid="export-xlsx" @click="onExport('xlsx')"
          >
            Excel
          </n-button>
          <n-button
            size="small" :loading="exporting" :disabled="targetId === null"
            data-testid="export-pdf" @click="onExport('pdf')"
          >
            PDF
          </n-button>
          <n-button
            size="small" :loading="exporting" :disabled="targetId === null"
            data-testid="export-png" @click="onExport('png')"
          >
            PNG
          </n-button>
        </n-button-group>
        <template v-if="canManage && batchView">
          <n-text depth="3" style="font-size: 13px">{{ batchLabel }}:</n-text>
          <n-text depth="3" style="font-size: 13px">總表</n-text>
          <n-button-group>
            <n-button
              size="small" :disabled="exporting" :loading="exportingAll === 'school-xlsx'"
              data-testid="export-school" @click="onExportAll('school-xlsx')"
            >
              Excel
            </n-button>
            <n-button
              size="small" :disabled="exporting" :loading="exportingAll === 'school-pdf'"
              data-testid="export-school-pdf" @click="onExportAll('school-pdf')"
            >
              PDF
            </n-button>
          </n-button-group>
          <n-text depth="3" style="font-size: 13px">批次 zip</n-text>
          <n-button-group>
            <n-button
              size="small" :disabled="exporting" :loading="exportingAll === 'batch-xlsx'"
              data-testid="export-batch" @click="onExportAll('batch-xlsx')"
            >
              Excel
            </n-button>
            <n-button
              size="small" :disabled="exporting" :loading="exportingAll === 'batch-pdf'"
              data-testid="export-batch-pdf" @click="onExportAll('batch-pdf')"
            >
              PDF
            </n-button>
          </n-button-group>
          <n-text depth="3" style="font-size: 12px">
            {{ batchView === 'teacher'
              ? '總表:全部在一個檔;批次:每位在職教師一個檔(含沒排到課的)'
              : '總表:全部在一個檔;批次:每班一個檔' }}
          </n-text>
        </template>
      </n-space>

      <n-space
        v-if="otShown && otRow && (otFull || canMarkOt)" align="center" :wrap="true"
        data-testid="ot-bar"
      >
        <n-tag
          v-if="otFull && otRow.overtime !== null" size="small" :type="otStatus.type"
          data-testid="ot-status"
        >
          {{ otStatus.text }}
        </n-tag>
        <n-text v-else-if="otRow.slots.length" depth="3" style="font-size: 13px">
          標「超」的是超鐘點節次
        </n-text>
        <n-tag v-if="otLocked" size="small" type="info" data-testid="ot-locked">
          🔒 {{ otLockLabel }}
        </n-tag>
        <n-button
          v-if="canMarkOt && !otLocked" size="small" :type="otMode ? 'primary' : 'default'"
          :tertiary="!otFull" data-testid="ot-toggle" @click="otMode = !otMode"
        >
          {{ otMode ? '完成標記' : '標記超鐘點節次' }}
        </n-button>
        <n-popconfirm
          v-if="canMarkOt && otInUse && !otLocked && !otMode" @positive-click="setOtLock(true)"
        >
          <template #trigger>
            <n-button size="small" :loading="otLocking" data-testid="ot-lock">鎖定</n-button>
          </template>
          鎖定後,全校老師的超鐘點節次都不能再改,要改需先解鎖。
          <template v-if="otUnfinished > 0">
            <br>還有 {{ otUnfinished }} 位老師標的節數和超鐘點不一樣。
          </template>
          <br>確定鎖定?
        </n-popconfirm>
        <n-popconfirm v-if="canMarkOt && otLocked" @positive-click="setOtLock(false)">
          <template #trigger>
            <n-button size="small" :loading="otLocking" data-testid="ot-unlock">解鎖</n-button>
          </template>
          解鎖後就可以修改超鐘點節次,改完記得再鎖定。確定解鎖?
        </n-popconfirm>
        <n-text v-if="otChanged && !otMode" depth="3" style="font-size: 12px" data-testid="ot-changed">
          {{ otChanged }}
        </n-text>
        <n-text v-if="otMode" depth="3" style="font-size: 12px" data-testid="ot-hint">
          點課表上的課標成超鐘點,再點一次取消;連堂每一節分開標,改了就自動儲存。
          匯出這位老師的課表時,標記的格子會加註「（超）」。
        </n-text>
      </n-space>
      <n-alert
        v-if="otShown && canMarkOt && otRow?.stale.length" type="warning" :show-icon="false"
        data-testid="ot-stale"
      >
        {{ otStaleText }}標記為超鐘點,但目前發布的課表上這位老師這幾節已經沒有課(課表重新發布過),
        不算數、也不會印出,請重新標記。
        <n-button
          size="tiny" :disabled="otSaving || otLocked" data-testid="ot-stale-clear" @click="clearStale"
        >
          清除這些標記
        </n-button>
        <n-text v-if="otLocked" depth="3">(已鎖定,要清除請先解鎖)</n-text>
      </n-alert>

      <n-card size="small" data-testid="tq-grid">
        <n-empty v-if="periods.length === 0" description="此學期尚無節次表" />
        <TimetableGrid
          v-else
          :periods="periods" :num-weekdays="numWeekdays" :entries="entries" readonly
          :day-labels="weekLabels" :marks="otCardMarks" @select="onCardSelect"
        />
      </n-card>
      <n-text depth="3" style="font-size: 12px">
        課表為唯讀檢視;如有異動請洽教學組。{{ weekMode ? '匯出的是固定課表,不含這一週的調代課。' : '' }}
      </n-text>
    </template>
  </n-space>
</template>
