<script setup lang="ts">
import {
  NAlert, NButton, NCard, NEmpty, NInput, NRadioButton, NRadioGroup, NSelect, NSpace, NTag, NText,
  useMessage,
} from 'naive-ui'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { crossTableNote, extraRows } from '@/components/timetable/crossTable'
import { mergeGroups } from '@/components/timetable/groupCells'
import TimetableGrid from '@/components/timetable/TimetableGrid.vue'
import type { DragData, DropFeedback, GridEntry, PeriodCell } from '@/components/timetable/types'
import type { ApiError } from '@/api/client'
import { listAssignments } from '@/api/assignments'
import type { Assignment } from '@/api/assignments'
import { listClassUnits, listRooms, listTeachers } from '@/api/basedata'
import type { ClassUnit, Room, Teacher } from '@/api/basedata'
import { getSemester, listSemesters, defaultSemester } from '@/api/semesters'
import type { PeriodTable, SemesterListItem } from '@/api/semesters'
import {
  checkConflict, conflictText, createTimetable, deleteEntry, getClassPeriodTable, getTimetable,
  listTimetables, lockEntries, lockEntry, moveEntry, placeEntry,
} from '@/api/timetables'
import type { ScheduleEntry, Timetable, TimetableBrief } from '@/api/timetables'
import {
  belongsTo, classesInGrade, gradesOf, matchTray, periodTableOf, trayClasses, trayItemsFor,
  trayTeachers, trayTitle,
} from './workbenchTray'
import type { TrayItem } from './workbenchTray'
import { getHomeroomAdmin, whenText } from '@/api/homeroomSwaps'
import type { HomeroomWindow } from '@/api/homeroomSwaps'

const message = useMessage()

const semesters = ref<SemesterListItem[]>([])
const sid = ref<number | null>(null)
const drafts = ref<TimetableBrief[]>([])
const ttId = ref<number | null>(null)
const tt = ref<Timetable | null>(null)

const assignments = ref<Assignment[]>([])
const assignmentById = computed(() => new Map(assignments.value.map((a) => [a.id, a])))
const classes = ref<ClassUnit[]>([])
const teachers = ref<Teacher[]>([])
const rooms = ref<Room[]>([])
const defaultTable = ref<PeriodTable | null>(null)
const allTables = ref<PeriodTable[]>([])
const periods = ref<PeriodCell[]>([])
const numWeekdays = ref(5)

const view = ref<'class' | 'teacher' | 'room'>('class')
const classId = ref<number | null>(null)
const teacherId = ref<number | null>(null)
const roomId = ref<number | null>(null)
// 班級視角:單班,或同一年級各班並排(國小說的「學年」,v1.7.3)
const classMode = ref<'single' | 'grade'>('single')
const grade = ref<number | null>(null)
const traySearch = ref('')
const gradeMode = computed(() => view.value === 'class' && classMode.value === 'grade')

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const draftOptions = computed(() => drafts.value.map((d) => ({ label: d.name, value: d.id })))
const classOptions = computed(() =>
  classes.value.map((c) => ({ label: `${c.grade}年${c.name}`, value: c.id })))
const teacherOptions = computed(() => teachers.value.map((t) => ({ label: t.name, value: t.id })))
const roomOptions = computed(() => rooms.value.map((r) => ({ label: r.name, value: r.id })))
const gradeOptions = computed(() =>
  gradesOf(classes.value).map((g) => ({ label: `${g} 年級`, value: g })))

// 拖拉排課僅在班級視角進行;教師/場地視角為唯讀檢視(避免跨節次表的節次號對不齊)
const readonly = computed(() => view.value !== 'class')

const homeroomWin = ref<HomeroomWindow | null>(null)
const homeroomBusy = computed(() => {
  const w = homeroomWin.value
  return !!w && w.timetable_id === ttId.value && (w.state === 'open' || w.state === 'upcoming')
})

async function loadSemester(id: number) {
  sid.value = id
  const [sem, as, cs, ts, rs] = await Promise.all([
    getSemester(id), listAssignments(id), listClassUnits(id), listTeachers(id), listRooms(id),
  ])
  assignments.value = as
  classes.value = cs
  teachers.value = ts
  rooms.value = rs
  allTables.value = sem.period_tables
  defaultTable.value = sem.period_tables.find((p) => p.is_default) ?? sem.period_tables[0] ?? null

  // 還沒有課表時先不建草稿(v1.8.4):只是切過來看看(例如寒暑假輔導學期)不該多一份資料,
  // 等拖第一張卡片時才建「草稿A」(ensureDraft)
  drafts.value = await listTimetables(id)
  ttId.value = drafts.value[0]?.id ?? null
  // 這份草稿正開放給國小導師調整時提醒(v1.9.0);取不到不影響排課
  homeroomWin.value = (await getHomeroomAdmin(id).catch(() => null))?.window ?? null
  classId.value = cs[0]?.id ?? null
  grade.value = cs[0]?.grade ?? null
  teacherId.value = ts[0]?.id ?? null
  roomId.value = rs[0]?.id ?? null
  await refreshTimetable()
  await loadPeriods()
}

async function refreshTimetable() {
  tt.value = ttId.value ? await getTimetable(ttId.value) : null
}

/** 這個學期還沒有課表:拖第一張卡片時才建「草稿A」。同時拖多次只建一份。 */
let creatingDraft: Promise<number | null> | null = null
function ensureDraft(): Promise<number | null> {
  if (ttId.value) return Promise.resolve(ttId.value)
  const semesterId = sid.value
  if (!semesterId) return Promise.resolve(null)
  creatingDraft ??= (async () => {
    try {
      const created = await createTimetable(semesterId, '草稿A')
      if (sid.value !== semesterId) return null  // 已切到別的學期
      drafts.value = await listTimetables(semesterId)
      ttId.value = created.id
      await refreshTimetable()
      return created.id
    } catch (err) {
      message.error((err as ApiError).detail || '無法建立草稿')
      return null
    } finally {
      creatingDraft = null
    }
  })()
  return creatingDraft
}

async function loadPeriods() {
  let table: PeriodTable | null = defaultTable.value
  if (view.value === 'class' && classId.value) {
    try {
      table = await getClassPeriodTable(classId.value)
    } catch {
      table = defaultTable.value
    }
  }
  periods.value = (table?.periods ?? []) as PeriodCell[]
  numWeekdays.value = table?.num_weekdays ?? 5
}

onMounted(async () => {
  semesters.value = await listSemesters()
  if (semesters.value.length) await loadSemester(defaultSemester(semesters.value).id)
  window.addEventListener('keydown', onKey)
})
onUnmounted(() => window.removeEventListener('keydown', onKey))

async function onViewChange() {
  clearDrag()
  await loadPeriods()
}
async function onClassChange(id: number) {
  classId.value = id
  await loadPeriods()
}
async function onClassModeChange(m: 'single' | 'grade') {
  classMode.value = m
  clearDrag()
  // 年級選單預設帶目前這一班的年級;切回單班時課表照原本那一班
  if (m === 'grade') grade.value = classes.value.find((c) => c.id === classId.value)?.grade ?? grade.value
  else await loadPeriods()
}
function onGradeChange(g: number) {
  grade.value = g
  clearDrag()
}
async function onDraftChange(id: number) {
  ttId.value = id
  undoStack.value = []
  redoStack.value = []
  await refreshTimetable()
}

// ── 格位 → 元件資料 ──
const shownEntries = computed(() => {
  const all = tt.value?.entries ?? []
  if (view.value === 'class') return classId.value ? all.filter((e) => e.class_ids.includes(classId.value!)) : []
  if (view.value === 'teacher') return teacherId.value ? all.filter((e) => e.teacher_ids.includes(teacherId.value!)) : []
  return roomId.value ? all.filter((e) => e.room_id === roomId.value) : []
})
/** 教師/場地視角:預設表沒有、但這位老師(這間場地)用得到的節次列要補上(如高中部的第八節)。 */
const gridPeriods = computed<PeriodCell[]>(() => {
  if (view.value === 'class') return periods.value
  return [...periods.value, ...extraRows(
    shownEntries.value, classes.value, allTables.value, defaultTable.value) as PeriodCell[]]
})
function toGridEntry(e: ScheduleEntry): GridEntry {
  return {
    id: e.id, weekday: e.weekday, period_no: e.period_no, span: e.span, locked: e.locked,
    subject: e.subject,
    teacher: view.value === 'class' ? e.teachers.join('、') : e.classes.join('、'),
    room: e.room ?? undefined,
    // 教師/場地視角照預設節次表畫格線;另一套節次表的課要標出實際時間
    note: view.value === 'class' ? undefined
      : crossTableNote(e, classes.value, allTables.value, defaultTable.value),
    week: weekTag(e.week_parity),
  }
}
// 班級、場地視角:跑班同一節的各組併成一格「科目A／科目B」(v1.9.2,同課表查詢與列印)
const visibleEntries = computed<GridEntry[]>(() =>
  (view.value === 'teacher' ? shownEntries.value : mergeGroups(shownEntries.value)).map(toGridEntry))

// ── 年級檢視:同一年級各班的課表並排 ──
interface Board { c: ClassUnit; periods: PeriodCell[]; numWeekdays: number; entries: GridEntry[] }
const gradeClasses = computed(() => (gradeMode.value ? classesInGrade(classes.value, grade.value) : []))
const boards = computed<Board[]>(() => {
  const all = tt.value?.entries ?? []
  return gradeClasses.value.map((c) => {
    const table = periodTableOf(c, allTables.value, defaultTable.value)
    return {
      c,
      periods: (table?.periods ?? []) as PeriodCell[],
      numWeekdays: table?.num_weekdays ?? 5,
      entries: mergeGroups(all.filter((e) => e.class_ids.includes(c.id))).map(toGridEntry),
    }
  })
})

function weekTag(p?: 'odd' | 'even' | null): '單' | '雙' | undefined {
  return p === 'odd' ? '單' : p === 'even' ? '雙' : undefined
}

// ── 未排課務(班級視角)──
const placedByAssignment = computed(() => {
  const m = new Map<number, number[]>()
  for (const e of tt.value?.entries ?? []) {
    const spans = m.get(e.course_assignment_id) ?? []
    spans.push(e.span)
    m.set(e.course_assignment_id, spans)
  }
  return m
})
const trayItems = computed<TrayItem[]>(() => {
  if (view.value !== 'class') return []
  const ids = gradeMode.value ? gradeClasses.value.map((c) => c.id) : classId.value ? [classId.value] : []
  return trayItemsFor(assignments.value, ids, placedByAssignment.value)
})
// 年級模式課務多,可以打字找老師、科目或班級;剩餘節數仍算全部
const shownTray = computed(() =>
  gradeMode.value ? trayItems.value.filter((x) => matchTray(x, traySearch.value)) : trayItems.value)
const totalRemaining = computed(() => trayItems.value.reduce((n, x) => n + x.remaining, 0))

// ── 拖拉與衝突檢查 ──
interface WbDrag extends DragData { assignmentId: number; span: number }
// 年級模式有好幾張課表,回饋要記是哪一班那張(單班模式不設 classId)
interface WbFeedback extends DropFeedback { classId?: number }
const dragging = ref<WbDrag | null>(null)
const feedback = ref<WbFeedback | null>(null)
let lastKey = ''
let checkToken = 0

function clearDrag() {
  dragging.value = null
  feedback.value = null
  lastKey = ''
}

function onTrayDragStart(item: TrayItem, ev: DragEvent) {
  const data: WbDrag = { source: 'tray', assignmentId: item.a.id, span: item.span }
  dragging.value = data
  void ensureDraft()
  ev.dataTransfer?.setData('application/json', JSON.stringify(data))
  if (ev.dataTransfer) ev.dataTransfer.effectAllowed = 'move'
}
function onGridDragStart(data: DragData) {
  const e = tt.value?.entries.find((x) => x.id === data.entryId)
  if (!e) return
  dragging.value = { source: 'grid', entryId: e.id, assignmentId: e.course_assignment_id, span: e.span }
}

/** 年級模式:這堂課不是這一班的,不能排進這一班的課表(回傳要顯示的原因)。 */
function wrongClass(d: WbDrag, boardClassId?: number): string | null {
  if (boardClassId === undefined) return null
  const a = assignmentById.value.get(d.assignmentId)
  if (!a || belongsTo(a, boardClassId)) return null
  return `這是 ${a.scheduling_unit.classes.map((c) => c.name).join('、')} 的課`
}
/** 拖曳中的課屬於哪些班(年級模式把那幾班的課表框起來)。 */
const dragClassIds = computed(() => {
  const d = dragging.value
  const a = d ? assignmentById.value.get(d.assignmentId) : undefined
  return new Set(a?.scheduling_unit.classes.map((c) => c.id) ?? [])
})
function feedbackFor(classId: number): WbFeedback | null {
  return feedback.value?.classId === classId ? feedback.value : null
}

async function onCheck(p: { weekday: number; period_no: number }, boardClassId?: number) {
  const d = dragging.value
  if (!d) return
  const key = `${boardClassId ?? ''}:${p.weekday}-${p.period_no}`
  if (key === lastKey) return // dragover 會連續觸發,同格只查一次
  lastKey = key
  const wrong = wrongClass(d, boardClassId)
  if (wrong) {
    ++checkToken
    feedback.value = { weekday: p.weekday, period_no: p.period_no, ok: false, reason: wrong, classId: boardClassId }
    return
  }
  const token = ++checkToken
  const ttIdNow = await ensureDraft()
  if (!ttIdNow || token !== checkToken) return
  try {
    const res = await checkConflict(ttIdNow, {
      course_assignment_id: d.assignmentId, weekday: p.weekday, period_no: p.period_no,
      span: d.span, ...(d.source === 'grid' ? { ignore_entry_id: d.entryId as number } : {}),
    })
    if (token !== checkToken) return // 丟棄過期回應
    feedback.value = {
      weekday: p.weekday, period_no: p.period_no,
      ok: res.ok, reason: res.conflicts[0]?.message, classId: boardClassId,
    }
  } catch { /* 檢查失敗不阻擋 UI */ }
}

async function onDrop(p: { weekday: number; period_no: number }, boardClassId?: number) {
  const d = dragging.value
  if (!d) return
  clearDrag()
  const wrong = wrongClass(d, boardClassId)
  if (wrong) { message.warning(`${wrong},請排進那一班的課表`); return }
  const id = await ensureDraft()
  if (!id) return
  try {
    if (d.source === 'tray') {
      const before = new Set((tt.value?.entries ?? []).map((e) => e.id))
      const updated = await placeEntry(id, {
        course_assignment_id: d.assignmentId, weekday: p.weekday,
        period_no: p.period_no, span: d.span,
      })
      tt.value = updated
      let createdId = updated.entries.find((e) => !before.has(e.id))?.id
      pushUndo({
        undo: async () => { if (createdId) await deleteEntry(id, createdId); await refreshTimetable() },
        redo: async () => {
          const before2 = new Set((tt.value?.entries ?? []).map((e) => e.id))
          const u = await placeEntry(id, {
            course_assignment_id: d.assignmentId, weekday: p.weekday,
            period_no: p.period_no, span: d.span,
          })
          tt.value = u
          createdId = u.entries.find((e) => !before2.has(e.id))?.id
        },
      })
    } else {
      const e = tt.value!.entries.find((x) => x.id === d.entryId)!
      const from = { weekday: e.weekday, period_no: e.period_no }
      const to = { weekday: p.weekday, period_no: p.period_no }
      tt.value = await moveEntry(id, e.id, to)
      pushUndo({
        undo: async () => { tt.value = await moveEntry(id, e.id, from) },
        redo: async () => { tt.value = await moveEntry(id, e.id, to) },
      })
    }
  } catch (err) {
    message.error(conflictText((err as ApiError).detail))
  }
}

async function onTrayDrop(ev: DragEvent) {
  ev.preventDefault()
  const d = dragging.value
  clearDrag()
  if (!d || d.source !== 'grid' || !ttId.value) return
  const id = ttId.value
  const e = tt.value?.entries.find((x) => x.id === d.entryId)
  if (!e) return
  if (e.locked) { message.warning('鎖定格位不可移除,請先解鎖'); return }
  const snap = { aid: e.course_assignment_id, weekday: e.weekday, period_no: e.period_no, span: e.span }
  let curId = e.id
  try {
    await deleteEntry(id, curId)
    await refreshTimetable()
    pushUndo({
      undo: async () => {
        const u = await placeEntry(id, {
          course_assignment_id: snap.aid, weekday: snap.weekday,
          period_no: snap.period_no, span: snap.span,
        })
        tt.value = u
        const back = u.entries.find(
          (x) => x.course_assignment_id === snap.aid && x.weekday === snap.weekday
            && x.period_no === snap.period_no)
        if (back) curId = back.id
      },
      redo: async () => { await deleteEntry(id, curId); await refreshTimetable() },
    })
  } catch (err) {
    message.error(conflictText((err as ApiError).detail))
  }
}

async function onSelect(g: GridEntry) {
  if (readonly.value || !ttId.value) return
  const id = ttId.value
  const e = tt.value?.entries.find((x) => x.id === g.id)
  if (!e) return
  const next = !e.locked
  tt.value = await lockEntry(id, e.id, next)
  message.info(next ? `已鎖定「${e.subject}」` : `已解鎖「${e.subject}」`)
  pushUndo({
    undo: async () => { tt.value = await lockEntry(id, e.id, !next) },
    redo: async () => { tt.value = await lockEntry(id, e.id, next) },
  })
}

// ── 已排的課全部鎖定/解鎖(v1.7.8)──
// 組長先手動排一部分再交給自動排課:沒鎖的課只是起點,可能被移走。整份草稿一起鎖,
// 不分目前看的是哪一班。復原只還原這次真的改到的格(原本就鎖著的不動)。
const isDraft = computed(() => tt.value?.status === 'draft')
const unlockedCount = computed(() => tt.value?.entries.filter((e) => !e.locked).length ?? 0)
const lockedCount = computed(() => tt.value?.entries.filter((e) => e.locked).length ?? 0)

async function setAllLocked(locked: boolean) {
  if (!ttId.value || !tt.value || busy.value) return
  const id = ttId.value
  const changed = tt.value.entries.filter((e) => e.locked !== locked).map((e) => e.id)
  if (!changed.length) return
  busy.value = true
  try {
    tt.value = await lockEntries(id, locked)
    message.success(locked ? `已鎖定 ${changed.length} 格` : `已解鎖 ${changed.length} 格`)
    pushUndo({
      undo: async () => { tt.value = await lockEntries(id, !locked, changed) },
      redo: async () => { tt.value = await lockEntries(id, locked, changed) },
    })
  } catch (err) {
    message.error(conflictText((err as ApiError).detail))
  } finally {
    busy.value = false
  }
}

// ── 復原 / 重做(command stack,上限 20 步)──
interface Cmd { undo: () => Promise<void>; redo: () => Promise<void> }
const UNDO_LIMIT = 20
const undoStack = ref<Cmd[]>([])
const redoStack = ref<Cmd[]>([])
const busy = ref(false)

function pushUndo(c: Cmd) {
  undoStack.value.push(c)
  if (undoStack.value.length > UNDO_LIMIT) undoStack.value.shift()
  redoStack.value = []
}
async function doUndo() {
  const c = undoStack.value.pop()
  if (!c || busy.value) return
  busy.value = true
  try { await c.undo(); redoStack.value.push(c) } catch { message.error('復原失敗') } finally { busy.value = false }
}
async function doRedo() {
  const c = redoStack.value.pop()
  if (!c || busy.value) return
  busy.value = true
  try { await c.redo(); undoStack.value.push(c) } catch { message.error('重做失敗') } finally { busy.value = false }
}
function onKey(ev: KeyboardEvent) {
  if (!(ev.ctrlKey || ev.metaKey)) return
  const k = ev.key.toLowerCase()
  if (k === 'z' && !ev.shiftKey) { ev.preventDefault(); void doUndo() }
  else if (k === 'y' || (k === 'z' && ev.shiftKey)) { ev.preventDefault(); void doRedo() }
}
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center" :wrap="true">
      <h1 style="margin: 0">排課工作台</h1>
      <n-select
        :value="sid" :options="semesterOptions" placeholder="選擇學期"
        style="width: 200px" @update:value="loadSemester"
      />
      <n-select
        v-if="drafts.length" :value="ttId" :options="draftOptions"
        style="width: 140px" @update:value="onDraftChange"
      />
      <n-text v-else-if="sid" depth="3" style="font-size: 12px" data-testid="wb-no-draft">
        還沒有草稿,拖第一堂課進課表時會建立「草稿A」
      </n-text>
      <n-button size="small" data-testid="wb-undo" :disabled="!undoStack.length" @click="doUndo">
        復原 (Ctrl+Z)
      </n-button>
      <n-button size="small" data-testid="wb-redo" :disabled="!redoStack.length" @click="doRedo">
        重做
      </n-button>
      <n-button
        size="small" data-testid="wb-lock-all" :disabled="!isDraft || !unlockedCount || busy"
        @click="setAllLocked(true)"
      >
        已排的課全部鎖定{{ unlockedCount ? `(${unlockedCount} 格)` : '' }}
      </n-button>
      <n-button
        size="small" data-testid="wb-unlock-all" :disabled="!isDraft || !lockedCount || busy"
        @click="setAllLocked(false)"
      >
        全部解鎖
      </n-button>
      <n-text depth="3" style="font-size: 12px">變更即時儲存</n-text>
    </n-space>

    <n-alert v-if="!sid" type="info">請先建立學期並完成配課,再回此頁排課。</n-alert>

    <template v-else>
      <n-alert v-if="homeroomBusy && homeroomWin" type="warning" data-testid="wb-homeroom">
        「{{ homeroomWin.timetable_name }}」{{ homeroomWin.state === 'open' ? '正開放' : '將開放' }}給國小導師調整
        (到 {{ whenText(homeroomWin.closes_at) }})。你在這裡改這份草稿沒問題,
        但不要拿它重跑自動排課,導師換好的會被蓋掉。
      </n-alert>
      <n-space align="center">
        <n-radio-group :value="view" @update:value="(v: 'class'|'teacher'|'room') => { view = v; onViewChange() }">
          <n-radio-button value="class" data-testid="wb-view-class">班級視角</n-radio-button>
          <n-radio-button value="teacher" data-testid="wb-view-teacher">教師視角</n-radio-button>
          <n-radio-button value="room" data-testid="wb-view-room">場地視角</n-radio-button>
        </n-radio-group>
        <n-radio-group
          v-if="view === 'class'" size="small" :value="classMode"
          @update:value="onClassModeChange"
        >
          <n-radio-button value="single" data-testid="wb-mode-single">單班</n-radio-button>
          <n-radio-button value="grade" data-testid="wb-mode-grade">年級</n-radio-button>
        </n-radio-group>
        <n-select
          v-if="gradeMode" :value="grade" data-testid="wb-grade"
          :options="gradeOptions" style="width: 120px" @update:value="onGradeChange"
        />
        <n-select
          v-else-if="view === 'class'" :value="classId" data-testid="wb-class"
          :options="classOptions" style="width: 180px" filterable @update:value="onClassChange"
        />
        <n-select
          v-else-if="view === 'teacher'" v-model:value="teacherId" data-testid="wb-teacher"
          :options="teacherOptions" style="width: 180px" filterable
        />
        <n-select
          v-else v-model:value="roomId" data-testid="wb-room"
          :options="roomOptions" style="width: 180px" filterable
        />
        <n-tag v-if="readonly" size="small" type="warning">唯讀檢視(排課請切回班級視角)</n-tag>
        <n-text v-if="gradeMode" depth="3" style="font-size: 12px">
          同一年級各班並排;每一班的課只能排進自己的課表
        </n-text>
      </n-space>

      <div class="wb-layout">
        <div v-if="gradeMode" class="wb-boards" data-testid="wb-boards">
          <n-empty v-if="boards.length === 0" description="這個年級沒有班級" />
          <n-card
            v-for="b in boards" :key="b.c.id" size="small" class="wb-board"
            :class="{ 'is-target': dragging && dragClassIds.has(b.c.id), 'is-other': dragging && !dragClassIds.has(b.c.id) }"
            :data-testid="`wb-board-${b.c.name}`"
          >
            <template #header>
              <span class="wb-board-title">{{ b.c.grade }}年{{ b.c.name }}</span>
            </template>
            <n-empty v-if="b.periods.length === 0" description="此學期尚無節次表" />
            <TimetableGrid
              v-else compact
              :periods="b.periods" :num-weekdays="b.numWeekdays" :entries="b.entries"
              :dragging="dragging" :feedback="feedbackFor(b.c.id)"
              @dragstart="onGridDragStart" @dragend="clearDrag"
              @check="(p) => onCheck(p, b.c.id)" @drop="(p) => onDrop(p, b.c.id)" @select="onSelect"
            />
          </n-card>
        </div>
        <n-card v-else size="small" style="flex: 1; min-width: 0">
          <n-empty v-if="periods.length === 0" description="此學期尚無節次表" />
          <TimetableGrid
            v-else
            :periods="gridPeriods" :num-weekdays="numWeekdays" :entries="visibleEntries"
            :dragging="dragging" :feedback="feedback" :readonly="readonly"
            @dragstart="onGridDragStart" @dragend="clearDrag"
            @check="onCheck" @drop="onDrop" @select="onSelect"
          />
        </n-card>

        <n-card
          v-if="!readonly" size="small" class="wb-tray" data-testid="wb-tray"
          @dragover.prevent @drop="onTrayDrop"
        >
          <template #header>
            <n-space align="center" size="small">
              <span>未排課務</span>
              <n-tag size="small" :type="totalRemaining === 0 ? 'success' : 'info'" data-testid="wb-remaining">
                剩 {{ totalRemaining }} 節
              </n-tag>
            </n-space>
          </template>
          <!-- 清單自己捲動:課務多時整頁會被撐長,捲到底部拖卡片時左邊課表格已經捲出畫面,
               等於沒有可以放開的目標(#8)。清單限高自捲 + 整張卡片 sticky,兩邊永遠同時看得到。 -->
          <n-input
            v-if="gradeMode" v-model:value="traySearch" size="small" clearable
            placeholder="搜尋老師、科目、班級" data-testid="wb-tray-search" style="margin-bottom: 8px"
          />
          <n-space vertical size="small" class="tray-list" data-testid="wb-tray-list">
            <n-text v-if="trayItems.length === 0" depth="3" data-testid="wb-tray-empty">
              {{ gradeMode ? '本年級課務已全部排入 🎉' : '本班課務已全部排入 🎉' }}
            </n-text>
            <n-text v-else-if="shownTray.length === 0" depth="3">找不到符合的課務</n-text>
            <div
              v-for="item in shownTray" :key="item.a.id"
              class="tray-item" :data-testid="`wb-tray-${item.a.subject.name}`" draggable="true"
              @dragstart="onTrayDragStart(item, $event)" @dragend="clearDrag"
            >
              <div class="tray-subject">
                {{ trayTitle(item) }}
                <n-tag v-if="item.a.week_parity" size="tiny" type="info">單雙週</n-tag>
                <n-tag v-if="item.span > 1" size="tiny" type="warning">{{ item.span }}連堂</n-tag>
              </div>
              <div class="tray-meta">
                <template v-if="gradeMode">{{ trayClasses(item) }} · </template>{{ trayTeachers(item) }} · 剩 {{ item.remaining }} 節
              </div>
            </div>
            <n-text depth="3" style="font-size: 12px">
              拖曳到左側格子排課;拖回此處移除;點格內卡片可鎖定/解鎖。
            </n-text>
          </n-space>
        </n-card>
      </div>
    </template>
  </n-space>
</template>

<style scoped>
.wb-layout { display: flex; gap: 20px; align-items: flex-start; }
.wb-tray { width: 260px; flex-shrink: 0; position: sticky; top: 8px; }
/* 年級檢視:寬螢幕一排兩班,窄螢幕一排一班 */
.wb-boards {
  flex: 1; min-width: 0; display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 440px), 1fr));
}
.wb-board { min-width: 0; transition: opacity 0.15s; }
.wb-board-title { font-weight: 600; }
.wb-board.is-target { outline: 2px solid #0d7a43; outline-offset: -1px; }  /* 主色,見 src/theme.ts */
.wb-board.is-other { opacity: 0.55; }
.tray-list { max-height: calc(100vh - 230px); overflow-y: auto; padding-right: 6px; }
.tray-item {
  border: 1px solid var(--n-border-color, #e2e2e2); border-radius: 6px; padding: 8px 10px;
  cursor: grab; background: rgba(24, 160, 88, 0.08);
}
.tray-subject { font-weight: 600; display: flex; align-items: center; gap: 6px; }
.tray-meta { font-size: 12px; opacity: 0.75; }
@media (max-width: 900px) {
  .wb-layout { flex-direction: column; }
  /* 直式排列時課表格在上方,清單再限高就只是多一層捲軸,交給整頁捲動即可 */
  .wb-tray { width: 100%; position: static; }
  .tray-list { max-height: none; overflow-y: visible; }
}
</style>
