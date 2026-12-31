<script setup lang="ts">
import {
  NAlert, NButton, NCard, NCheckbox, NCheckboxGroup, NDatePicker, NEmpty, NInput, NModal,
  NPopconfirm, NSelect, NSpace, NSwitch, NTag, NText, useMessage,
} from 'naive-ui'
import type { SelectGroupOption, SelectOption } from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import { assignCover, clearCover, getCoverOptions, openCoverSlips } from '@/api/homeroomCovers'
import type { CoverOption } from '@/api/homeroomCovers'
import {
  cancelLeave, createSwapRequest, getDayPeriods, listLeaves, openLeaveSummary,
} from '@/api/leaves'
import type { AffectedPeriod, DayPeriod, HomeroomCover, LeaveRequest } from '@/api/leaves'
import { listSemesters, defaultSemester, todayIso } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import { listTeachers } from '@/api/basedata'
import type { Teacher } from '@/api/basedata'
import {
  assignSubstitution, assignSubstitutionBatch, clearSubstitution, getMergeOptions,
  getRecommendations, getSwapOptions, getTriangleOptions, listFundingSources,
  listSubstitutionTypes, openSlips, updateBilling, updateLeaveBilling,
} from '@/api/substitutions'
import type {
  BatchSkip, Candidate, MergeOption, Recommendation, SwapOption, SwapOptions, SwapPartner,
  TriangleOption, TriangleOptions,
} from '@/api/substitutions'
import { checkTitle, triangleDisposition, triangleSteps } from './triangleText'

const message = useMessage()

const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const leaves = ref<LeaveRequest[]>([])
const types = ref<Record<string, string>>({})
const openId = ref<number | null>(null) // 展開中的受影響節次
const rec = ref<Recommendation | null>(null)
const loadingRec = ref(false)
// 直接打名字找代課老師(v1.7.4,組長回報「老師多,清單要捲很久」):選到的人放在清單最上面
const pickTeacherId = ref<number | null>(null)
const countsHours = ref(true)
// 代課鐘點由誰支付:印在代課通知單上。預設依假別(事假自費、其餘公費),組長可改或自行輸入
const fundingOptions = ref<{ label: string; value: string }[]>([])
const funding = ref('')
const teachers = ref<Teacher[]>([])
// 調課:展開中節次的可對調清單。swapTeacherId 為空 = 只看也教這個班的老師
const swapOpen = ref(false)
const swap = ref<SwapOptions | null>(null)
const loadingSwap = ref(false)
const swapTeacherId = ref<number | null>(null)
// 找幾週:換節次、換假單都沿用組長上次選的(常和隔三週調的學校,每次都要重選很煩)
const swapWeeks = ref(2)
// 從哪一週開始找(v1.4.12):空 = 請假那週。一月請假、想十一月先補課時改這裡。換節次就清空
const swapStart = ref<number | null>(null)
// 換不了的節次(v1.4.12):每位老師預設收起,展開過的記在這裡
const blockedShown = ref<Set<number>>(new Set())
// 併班(v1.3.5):這一節正在上自己班的老師;選一位,把請假老師的班併過去
const mergeOpen = ref(false)
const mergeOptions = ref<MergeOption[] | null>(null)
const loadingMerge = ref(false)
// 名單載入失敗(v1.7.6):先前沒接錯誤,失敗時畫面一片空白,組長以為「沒有老師」
const loadError = ref('')
// 代課名單先列前幾位(v1.7.6,組長回報「頁面有夠長」);其他按「顯示全部」或直接打名字找
const CANDIDATE_PAGE = 8
const showAllCandidates = ref(false)
// 已結束而且都處理完的假單先收起來(v1.7.6):整學期的假單一直累積,越到學期末越長
const hideDone = ref(true)
// 這次打開頁面處理過的假單:處理完最後一節不要當場消失(組長會以為沒存到)
const touchedLeaveIds = ref<Set<number>>(new Set())
const SWAP_WEEK_OPTIONS = [
  { label: '本週與下週', value: 2 },
  { label: '往後共 3 週', value: 3 },
  { label: '往後共 4 週', value: 4 },
]
// 一位老師兩週內可換的節次常有二、三十個;先只列同班的,其他班收起來(展開過的老師記在這裡)
const swapExpanded = ref<Set<number>>(new Set())
// 三角調課(v1.4.20):同一班三位老師輪流換課。和互調共用範圍、從哪週開始找
const swapMode = ref<'pair' | 'triangle'>('pair')
const triangle = ref<TriangleOptions | null>(null)
// 指定老師(v1.4.21,組長回報「清單裡找不到某位老師」):只列有他的組合,並寫出其餘節次為什麼不行
const triTeacherId = ref<number | null>(null)
const TRIANGLE_PAGE = 10
const triangleShown = ref(TRIANGLE_PAGE)

const WEEKDAYS = ['週日', '週一', '週二', '週三', '週四', '週五', '週六']
function withWeekday(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${iso}(${WEEKDAYS[new Date(y, m - 1, d).getDay()]})`
}
// 清單裡一次列十幾個日期,年份不必每個都重複
function shortDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}(${WEEKDAYS[new Date(y, m - 1, d).getDay()]})`
}

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))

// 只顯示有節次或有代導的假單(已銷假的收起來)
const registeredLeaves = computed(() =>
  leaves.value.filter((l) => l.status === 'registered'
    && (l.affected_count > 0 || l.homeroom_covers.length > 0)))

// 這張假單的最後一天:調課補課、三角調課在請假之後,補完才算結束
function lastDayOf(l: LeaveRequest): string {
  const days = [l.end_date]
  for (const p of l.affected_periods) {
    if (p.status === 'cancelled') continue
    if (p.swap_date) days.push(p.swap_date)
    if (p.tri_date) days.push(p.tri_date)
  }
  return days.sort()[days.length - 1]
}

// 已結束(最後一天在今天以前)而且沒有待處理節次、待代導 → 收起來
function isDone(l: LeaveRequest, today: string): boolean {
  return l.pending_count === 0 && l.cover_pending_count === 0 && lastDayOf(l) < today
    && !touchedLeaveIds.value.has(l.id)
}

const doneCount = computed(() => {
  const today = todayIso()
  return registeredLeaves.value.filter((l) => isDone(l, today)).length
})

const activeLeaves = computed(() => {
  if (!hideDone.value) return registeredLeaves.value
  const today = todayIso()
  return registeredLeaves.value.filter((l) => !isDone(l, today))
})

// 沒有請假的調課(v1.4.5):只能選調課,不產生代導,不出現在請假登記
function isSwapOnly(l: LeaveRequest | undefined): boolean {
  return l?.leave_type === 'swap_only'
}

function leaveTitle(l: LeaveRequest): string {
  const parts = [l.teacher_name, l.leave_type_label]
  if (l.affected_count) parts.push(`待處理 ${l.pending_count} 節`)
  if (l.homeroom_covers.length) parts.push(`待代導 ${l.cover_pending_count} 天`)
  return parts.join(' · ')
}

async function reload() {
  if (!sid.value) return
  leaves.value = await listLeaves(sid.value)
}

function resetSwap() {
  swapOpen.value = false
  swap.value = null
  swapMode.value = 'pair'
  triangle.value = null
  triangleShown.value = TRIANGLE_PAGE
  triTeacherId.value = null
  swapTeacherId.value = null
  swapStart.value = null
  swapExpanded.value = new Set()
  blockedShown.value = new Set()
  mergeOpen.value = false
  mergeOptions.value = null
  loadError.value = ''
}

/**
 * 這位老師目前要顯示的節次:有同班的就先只列同班,其他班等組長展開。
 * 請假那節是跑班群組的課(v1.9.10):先只列同一批班級的跑班——跟一般課互換,
 * 群組裡其他班的學生(例如資源班抽離)會受影響;不硬擋,展開後還是可以選。
 */
function visibleOptions(partner: SwapPartner): SwapOption[] {
  if (swap.value?.affected_group) {
    if (swapExpanded.value.has(partner.teacher_id)) return partner.options
    return partner.options.filter((o) => o.same_group)
  }
  const same = partner.options.filter((o) => o.same_class)
  if (!same.length || swapExpanded.value.has(partner.teacher_id)) return partner.options
  return same
}

function hiddenCount(partner: SwapPartner): number {
  return partner.options.length - visibleOptions(partner).length
}

function expandPartner(partner: SwapPartner) {
  swapExpanded.value = new Set([...swapExpanded.value, partner.teacher_id])
}

function toggleBlocked(partner: SwapPartner) {
  const shown = new Set(blockedShown.value)
  if (shown.has(partner.teacher_id)) shown.delete(partner.teacher_id)
  else shown.add(partner.teacher_id)
  blockedShown.value = shown
}

/** 「從哪週開始找」最早只能選到本週(已上過的節次本來就換不了);補登過去的調課不限 */
function swapStartDisabled(p: AffectedPeriod, ts: number): boolean {
  if (p.is_past) return false
  const now = new Date()
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7))
  return ts < monday.getTime()
}

async function onSemesterChange(id: number) {
  sid.value = id
  openId.value = null
  rec.value = null
  resetSwap()
  ;[teachers.value] = await Promise.all([listTeachers(id), reload()])
}

onMounted(async () => {
  const [sems, subTypes, fundings] = await Promise.all(
    [listSemesters(), listSubstitutionTypes(), listFundingSources()])
  ;[semesters.value, types.value] = [sems, subTypes]
  fundingOptions.value = fundings.map((f) => ({ label: f, value: f }))
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

async function openPeriod(p: AffectedPeriod) {
  if (openId.value === p.id) {
    openId.value = null
    return
  }
  openId.value = p.id
  touch(leaveOf(p)?.id)
  rec.value = null
  pickTeacherId.value = null
  showAllCandidates.value = false
  resetSwap()
  // 沒有請假的調課只能調課:不必算代課推薦,直接列出可對調節次
  if (isSwapOnly(leaveOf(p))) {
    swapOpen.value = true
    await loadSwap(p)
    return
  }
  countsHours.value = true
  funding.value = defaultFunding(leaveOf(p))
  loadingRec.value = true
  try {
    rec.value = await getRecommendations(p.id)
  } catch (e) {
    showLoadError(e)
  } finally {
    loadingRec.value = false
  }
}

function showLoadError(e: unknown) {
  loadError.value = (e as ApiError).message || '連線失敗'
}

// 事假請人代課由請假教師自付,其餘由學校經費支應(與後端預設一致;學校規定不一,可改)
function defaultFunding(l: LeaveRequest | undefined): string {
  if (!l) return ''
  return l.leave_type === 'personal' ? '自費代課' : '公費代課'
}

function touch(leaveId: number | undefined) {
  if (leaveId !== undefined) touchedLeaveIds.value.add(leaveId)
}

function leaveOf(p: AffectedPeriod): LeaveRequest | undefined {
  return leaves.value.find((l) => l.affected_periods.some((x) => x.id === p.id))
}

async function assign(p: AffectedPeriod, type: string, candidate?: Candidate) {
  try {
    await assignSubstitution(p.id, {
      type,
      handler_teacher_id: candidate?.teacher_id ?? null,
      counts_toward_hours: type === 'substitute' ? countsHours.value : null,
      funding_source: type === 'substitute' ? funding.value : '',
    })
    message.success(candidate
      ? `已指派 ${candidate.teacher_name} ${types.value[type]}`
      : `已設為${types.value[type]}`)
    openId.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '指派失敗')
  }
}

// 已處置的節次寫出「怎麼處置」:只寫「→ 陳師」分不出是代課還是調課,
// 調課還得知道請假的老師哪天要回來補課
function dispositionText(l: LeaveRequest, p: AffectedPeriod): string {
  if (!p.sub_type) return p.handler_name ? `→ ${p.handler_name}` : ''
  const label = types.value[p.sub_type] ?? p.sub_type
  const who = p.handler_name ? ` → ${p.handler_name}` : ''
  if (p.sub_type === 'swap' && p.tri_teacher_name) {
    return triangleDisposition({
      handler: p.handler_name ?? '', absent: l.teacher_name, third: p.tri_teacher_name,
      triDate: p.tri_date, triPeriod: p.tri_period_name,
      swapDate: p.swap_date, swapPeriod: p.swap_period_name,
    })
  }
  if (p.sub_type === 'swap' && p.swap_date) {
    return `${label}${who}(${l.teacher_name} ${shortDate(p.swap_date)} ${p.swap_period_name}補課)`
  }
  // 代課寫出計費方式:登錯時一眼看得出來(v1.4.4)
  if (p.sub_type === 'substitute' && p.funding_source) {
    const hours = p.counts_toward_hours === false ? '·鐘點不計' : ''
    return `${label}${who}(${p.funding_source}${hours})`
  }
  return `${label}${who}`
}

// 修改計費方式(v1.4.4):代課老師不變,只改怎麼付錢,所以已經過去的節次也可以改,不通知。
// billingPeriod 為空 = 整張假單的代課節次一起改
const billingLeave = ref<LeaveRequest | null>(null)
const billingPeriod = ref<AffectedPeriod | null>(null)
const billingFunding = ref('')
const billingCounts = ref(true)
const billingBusy = ref(false)

function substituteOnlyIds(l: LeaveRequest): number[] {
  return l.affected_periods
    .filter((p) => p.sub_type === 'substitute' && p.status !== 'cancelled')
    .map((p) => p.id)
}

function openBilling(l: LeaveRequest, p: AffectedPeriod | null) {
  billingLeave.value = l
  billingPeriod.value = p
  const first = p ?? l.affected_periods.find((x) => substituteOnlyIds(l).includes(x.id))
  billingFunding.value = first?.funding_source || defaultFunding(l)
  billingCounts.value = first?.counts_toward_hours !== false
}

async function saveBilling() {
  const l = billingLeave.value
  if (!l || !billingFunding.value) return
  billingBusy.value = true
  try {
    const body = { funding_source: billingFunding.value, counts_toward_hours: billingCounts.value }
    const r = billingPeriod.value
      ? await updateBilling(billingPeriod.value.id, body)
      : await updateLeaveBilling(l.id, body)
    message.success(`已修改 ${r.updated} 節代課的計費方式`)
    billingLeave.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '修改失敗')
  } finally {
    billingBusy.value = false
  }
}

function swapIds(l: LeaveRequest): number[] {
  return l.affected_periods
    .filter((p) => p.sub_type === 'swap' && p.status !== 'cancelled')
    .map((p) => p.id)
}

// 代課單同時涵蓋併班(紙本格子標[併])
function substituteIds(l: LeaveRequest): number[] {
  return l.affected_periods
    .filter((p) => (p.sub_type === 'substitute' || p.sub_type === 'merge')
      && p.status !== 'cancelled')
    .map((p) => p.id)
}

function printSlips(kind: 'swap' | 'substitute', ids: number[]) {
  if (sid.value) openSlips(kind, sid.value, ids)
}

function swapTeacherOptions(l: LeaveRequest) {
  return teachers.value
    .filter((t) => t.is_active && t.id !== l.teacher_id)
    .map((t) => ({ label: t.name, value: t.id }))
}

async function loadSwap(p: AffectedPeriod) {
  loadingSwap.value = true
  loadError.value = ''
  const start = swapStart.value === null ? null : isoOf(swapStart.value)
  try {
    if (swapMode.value === 'triangle') {
      triangle.value = await getTriangleOptions(p.id, swapWeeks.value, start, triTeacherId.value)
      triangleShown.value = TRIANGLE_PAGE
    } else {
      swap.value = await getSwapOptions(p.id, swapTeacherId.value, swapWeeks.value, start)
    }
  } catch (e) {
    showLoadError(e)
  } finally {
    loadingSwap.value = false
  }
}

async function onSwapModeChange(p: AffectedPeriod, mode: 'pair' | 'triangle') {
  swapMode.value = mode
  await loadSwap(p)
}

function swapRange(): { from: string; to: string } | null {
  const r = swapMode.value === 'triangle' ? triangle.value : swap.value
  return r ? { from: r.date_from, to: r.date_to } : null
}

async function assignTriangle(l: LeaveRequest, p: AffectedPeriod, o: TriangleOption) {
  try {
    await assignSubstitution(p.id, {
      type: 'swap',
      handler_teacher_id: o.partner_id,
      tri_teacher_id: o.third_id,
      tri_entry_id: o.mid.entry_id,
      tri_date: o.mid.date,
      tri_period_no: o.mid.period_no,
      swap_entry_id: o.makeup.entry_id,
      swap_date: o.makeup.date,
      swap_period_no: o.makeup.period_no,
    })
    message.success(`已三角調課:${triangleSteps(l.teacher_name, o).join(';')}`)
    openId.value = null
    resetSwap()
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '三角調課失敗')
  }
}

async function toggleSwap(p: AffectedPeriod) {
  swapOpen.value = !swapOpen.value
  mergeOpen.value = false
  if (swapOpen.value && !swap.value) await loadSwap(p)
}

// 回到代課名單(調課、併班收起來)
function showSubstitute() {
  swapOpen.value = false
  mergeOpen.value = false
  loadError.value = ''
}

async function toggleMerge(p: AffectedPeriod) {
  mergeOpen.value = !mergeOpen.value
  swapOpen.value = false
  loadError.value = ''
  if (mergeOpen.value && !mergeOptions.value) {
    loadingMerge.value = true
    try {
      mergeOptions.value = (await getMergeOptions(p.id)).options
    } catch (e) {
      showLoadError(e)
    } finally {
      loadingMerge.value = false
    }
  }
}

async function assignMerge(p: AffectedPeriod, o: MergeOption) {
  try {
    await assignSubstitution(p.id, { type: 'merge', handler_teacher_id: o.teacher_id })
    message.success(`已把 ${p.class_names} 併到 ${o.teacher_name} 的 ${o.class_names} 一起上`)
    openId.value = null
    resetSwap()
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '併班失敗')
  }
}

async function onSwapTeacherChange(p: AffectedPeriod, id: number | null) {
  swapTeacherId.value = id
  await loadSwap(p)
}

async function onTriTeacherChange(p: AffectedPeriod, id: number | null) {
  triTeacherId.value = id
  await loadSwap(p)
}

async function onSwapWeeksChange(p: AffectedPeriod, weeks: number) {
  swapWeeks.value = weeks
  await loadSwap(p)
}

async function onSwapStartChange(p: AffectedPeriod, ts: number | null) {
  swapStart.value = ts
  await loadSwap(p)
}

async function assignSwap(
  l: LeaveRequest, p: AffectedPeriod, partner: SwapPartner, opt: SwapOption,
) {
  try {
    await assignSubstitution(p.id, {
      type: 'swap',
      handler_teacher_id: partner.teacher_id,
      swap_entry_id: opt.entry_id,
      swap_date: opt.date,
      swap_period_no: opt.period_no,
    })
    message.success(
      `已和 ${partner.teacher_name} 調課:${l.teacher_name} 於 ${withWeekday(opt.date)} `
      + `${opt.period_name}補 ${opt.class_names} ${opt.subject_name}`)
    openId.value = null
    resetSwap()
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '調課失敗')
  }
}

// 整批指派代課:導師請整天或好幾天假,同一位代課老師接下所有節次(日薪代課常見)。
// 逐節點要點幾十次;這裡一次派完,派不成的節次(代課老師那節有課)列出來另外找人。
const batchShow = ref(false)
const batchLeave = ref<LeaveRequest | null>(null)
const batchTeacher = ref<number | null>(null)
const batchFunding = ref('')
const batchDate = ref('') // 空字串 = 整張假單
const batchBusy = ref(false)
const batchSkipped = ref<BatchSkip[]>([])
const batchDone = ref<number | null>(null)

function pendingOf(l: LeaveRequest): AffectedPeriod[] {
  return l.affected_periods.filter((p) => p.status === 'pending')
}
const batchTeacherOptions = computed(() =>
  teachers.value
    .filter((t) => t.id !== batchLeave.value?.teacher_id && t.is_active)
    .map((t) => ({ label: t.name, value: t.id })))
const batchDateOptions = computed(() => {
  const l = batchLeave.value
  if (!l) return []
  const days = [...new Set(pendingOf(l).map((p) => p.date))].sort()
  return [
    { label: `整張假單(待處理 ${pendingOf(l).length} 節)`, value: '' },
    ...days.map((d) => ({
      label: `只派 ${withWeekday(d)}(${pendingOf(l).filter((p) => p.date === d).length} 節)`,
      value: d,
    })),
  ]
})
// 老師請假時填的代課人選(v1.9.21):在職的教師才能直接指派,其餘先到基礎資料建檔
function canAssignProposed(l: LeaveRequest): boolean {
  return teachers.value.some((t) => t.id === l.proposed_teacher_id && t.is_active)
}
function openBatch(l: LeaveRequest, teacherId: number | null = null) {
  batchLeave.value = l
  batchTeacher.value = teacherId
  batchFunding.value = defaultFunding(l)
  batchDate.value = ''
  batchSkipped.value = []
  batchDone.value = null
  batchShow.value = true
}
async function runBatch() {
  if (!batchLeave.value || batchTeacher.value === null) return
  batchBusy.value = true
  try {
    const r = await assignSubstitutionBatch(batchLeave.value.id, {
      handler_teacher_id: batchTeacher.value,
      funding_source: batchFunding.value,
      date: batchDate.value || null,
    })
    batchDone.value = r.assigned
    batchSkipped.value = r.skipped
    openId.value = null
    await reload()
    // 視窗還開著(列出沒派成的節次)時,範圍選單上的「待處理 N 節」要跟著更新
    const id = batchLeave.value.id
    batchLeave.value = leaves.value.find((l) => l.id === id) ?? batchLeave.value
    if (r.skipped.length === 0) {
      message.success(`已指派 ${r.assigned} 節代課`)
      batchShow.value = false
    }
  } catch (e) {
    message.error((e as ApiError).message || '指派失敗')
  } finally {
    batchBusy.value = false
  }
}

// ── 新增調課(未請假,v1.4.5):選老師、日期、勾節次,建好直接列出可對調節次 ──
const nsShow = ref(false)
const nsTeacher = ref<number | null>(null)
const nsDate = ref<number | null>(null)
const nsPeriods = ref<DayPeriod[] | null>(null)
const nsSelected = ref<number[]>([])
const nsReason = ref('')
const nsBusy = ref(false)
const activeTeacherOptions = computed(() =>
  teachers.value.filter((t) => t.is_active).map((t) => ({ label: t.name, value: t.id })))

/** 本機日期,不用 toISOString——那會轉成 UTC,台灣時區的凌晨會倒退一天 */
function isoOf(ts: number): string {
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

function openNewSwap() {
  nsTeacher.value = null
  nsDate.value = null
  nsPeriods.value = null
  nsSelected.value = []
  nsReason.value = ''
  nsShow.value = true
}

async function loadDayPeriods() {
  nsSelected.value = []
  nsPeriods.value = null
  if (!sid.value || nsTeacher.value === null || nsDate.value === null) return
  nsPeriods.value = await getDayPeriods(nsTeacher.value, sid.value, isoOf(nsDate.value))
}

function dayPeriodNote(p: DayPeriod): string {
  if (p.taken_by) return `已在「${p.taken_by}」裡`
  if (p.is_past) return '已經上過,可補登'
  return ''
}

async function createNewSwap() {
  if (!sid.value || nsTeacher.value === null || nsDate.value === null) return
  nsBusy.value = true
  try {
    const created = await createSwapRequest(sid.value, {
      teacher_id: nsTeacher.value, date: isoOf(nsDate.value),
      period_nos: nsSelected.value, reason: nsReason.value,
    })
    nsShow.value = false
    await reload()
    message.success('已建立,請選一個對調節次')
    const first = created.affected_periods[0]
    if (first) await openPeriod(first)
  } catch (e) {
    message.error((e as ApiError).message || '建立失敗')
  } finally {
    nsBusy.value = false
  }
}

async function cancelSwapOnly(l: LeaveRequest) {
  try {
    const r = await cancelLeave(l.id)
    message.success(r.notified_teachers.length
      ? `已取消調課,已通知 ${r.notified_teachers.join('、')}`
      : '已取消調課')
    openId.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '取消失敗')
  }
}

async function undo(p: AffectedPeriod) {
  await clearSubstitution(p.id)
  message.info('已撤回處置,退回待處理')
  await reload()
}

// ── 代導(v1.4.0):導師請假那天由誰代他帶班。以天為單位,有課的老師也能代導 ──
const coverOpenId = ref<number | null>(null)
const coverOptions = ref<CoverOption[]>([])
const coverTeacher = ref<number | null>(null)
const coverBusy = ref(false)

// 下拉選單依序分組:同年級導師 → 該班任課老師 → 其他老師
const coverSelectOptions = computed(() => {
  const groups: (SelectGroupOption & { children: SelectOption[] })[] = []
  for (const o of coverOptions.value) {
    let g = groups.find((x) => x.key === o.group)
    if (!g) {
      g = { type: 'group', label: o.group_label, key: o.group, children: [] }
      groups.push(g)
    }
    g.children.push({
      label: o.note ? `${o.teacher_name}(${o.note})` : o.teacher_name, value: o.teacher_id,
    })
  }
  return groups
})

async function openCover(c: HomeroomCover) {
  touch(leaves.value.find((l) => l.homeroom_covers.some((x) => x.id === c.id))?.id)
  if (coverOpenId.value === c.id) {
    coverOpenId.value = null
    return
  }
  coverOpenId.value = c.id
  coverTeacher.value = null
  coverOptions.value = (await getCoverOptions(c.id)).options
}

/** 同一張假單、同一班,除了這天以外還沒安排的日子 */
function restCount(l: LeaveRequest, c: HomeroomCover): number {
  return l.homeroom_covers.filter((x) => x.id !== c.id && x.class_name === c.class_name
    && x.status === 'pending').length
}

async function assignCoverTo(c: HomeroomCover, wholeLeave: boolean) {
  if (coverTeacher.value === null) return
  const name = coverOptions.value.find((o) => o.teacher_id === coverTeacher.value)?.teacher_name
  coverBusy.value = true
  try {
    const r = await assignCover(
      c.id, { handler_teacher_id: coverTeacher.value, whole_leave: wholeLeave })
    if (r.skipped.length) {
      message.warning(
        `已指派 ${name} 代導 ${r.assigned} 天;沒派成:`
        + r.skipped.map((x) => `${shortDate(x.date)}(${x.reason})`).join('、'),
        { duration: 8000 })
    } else {
      message.success(`已指派 ${name} 代導 ${c.class_name}(${r.assigned} 天)`)
    }
    coverOpenId.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '指派失敗')
  } finally {
    coverBusy.value = false
  }
}

async function markNoCover(c: HomeroomCover) {
  try {
    await assignCover(c.id, { no_cover: true })
    message.success(`${shortDate(c.date)} ${c.class_name} 設為不需代導`)
    coverOpenId.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '設定失敗')
  }
}

async function undoCover(c: HomeroomCover) {
  try {
    await clearCover(c.id)
    message.info('已撤回,退回待代導')
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '撤回失敗')
  }
}

function coverPrintIds(l: LeaveRequest): number[] {
  return l.homeroom_covers
    .filter((c) => c.handler_name && c.status !== 'cancelled')
    .map((c) => c.id)
}

function printCovers(ids: number[]) {
  if (sid.value) openCoverSlips(sid.value, ids)
}

const COVER_STATUS: Record<HomeroomCover['status'], { type: string; label: string }> = {
  pending: { type: 'warning', label: '待代導' },
  resolved: { type: 'success', label: '已安排' },
  completed: { type: 'info', label: '已完成' },
  cancelled: { type: 'default', label: '已取消' },
}

const STATUS: Record<AffectedPeriod['status'], { type: string; label: string }> = {
  pending: { type: 'warning', label: '待處理' },
  resolved: { type: 'success', label: '已確認' },
  completed: { type: 'info', label: '已完成' },
  cancelled: { type: 'default', label: '已取消' },
}

// 補登(v1.4.2):臨時找人代課、事後才登記請假,節次已經過了還是待處理。
// 補登不通知老師(已經去上過課了)、不能調課;補登後和其他過去的節次一樣不能再改
function statusOf(x: AffectedPeriod | HomeroomCover, table: typeof STATUS) {
  return x.status === 'pending' && x.is_past ? { type: 'error', label: '待補登' } : table[x.status]
}

const hasPastPending = computed(() =>
  !!batchLeave.value && pendingOf(batchLeave.value).some((p) => p.is_past))

// 打名字找人:有空的照推薦順序;這一節不能來的也列出來(不能選),寫出原因,
// 免得組長以為系統漏了人
function pickOptions(r: Recommendation): SelectGroupOption[] {
  const groups: SelectGroupOption[] = []
  if (r.candidates.length) {
    groups.push({
      type: 'group', key: 'free', label: '這一節可以代課',
      children: r.candidates.map((c) => ({
        value: c.teacher_id, name: c.teacher_name,
        label: `${c.teacher_name}　${c.reasons.join(' · ')}`,
      })),
    })
  }
  if (r.blocked.length) {
    groups.push({
      type: 'group', key: 'blocked', label: '這一節不能代課',
      children: r.blocked.map((b) => ({
        value: b.teacher_id, name: b.teacher_name, disabled: true,
        label: `${b.teacher_name}　${b.reason}`,
      })),
    })
  }
  return groups
}

// 只比對姓名:標籤裡還有「同科目教師」「該時段有自己的課」等字,打「國」不該篩出一堆人
function matchTeacherName(pattern: string, option: SelectOption): boolean {
  return String(option.name ?? '').includes(pattern.trim())
}

const pickedCandidate = computed<Candidate | null>(() =>
  rec.value?.candidates.find((c) => c.teacher_id === pickTeacherId.value) ?? null)

const shownCandidates = computed<Candidate[]>(() => {
  if (pickedCandidate.value) return [pickedCandidate.value]
  const all = rec.value?.candidates ?? []
  return showAllCandidates.value ? all : all.slice(0, CANDIDATE_PAGE)
})

const hiddenCandidateCount = computed(() =>
  pickedCandidate.value ? 0 : (rec.value?.candidates.length ?? 0) - shownCandidates.value.length)

function candidateTagType(c: Candidate): string {
  if (c.same_subject) return 'success'
  if (c.at_school_that_day) return 'info'
  return 'default'
}
</script>

<template>
  <!-- 視窗要放在 n-space 外面:n-space 會把每個子節點包一層沒有 key 的 div,假單卡片數量一變,
       視窗就跟著換位置重掛,正式建置下會關不掉(v1.2.14 在「學期與節次表」踩過)。 -->
  <div>
    <n-space vertical size="large">
      <n-space align="center">
        <h2 style="margin: 0">調代課處理</h2>
        <n-select
          :value="sid" :options="semesterOptions" style="width: 220px"
          placeholder="選擇學期" @update:value="onSemesterChange"
        />
        <n-button v-if="sid" type="primary" ghost data-testid="sub-new-swap" @click="openNewSwap">
          新增調課(未請假)
        </n-button>
        <n-space v-if="sid && doneCount" align="center" size="small" data-testid="sub-hide-done">
          <n-switch v-model:value="hideDone" size="small" />
          <n-text depth="3">收起已結束、都處理完的假單({{ doneCount }} 張)</n-text>
        </n-space>
      </n-space>

      <n-empty v-if="!sid" description="請先建立學期" />
      <n-empty v-else-if="!activeLeaves.length" description="目前沒有待處理的請假" />

      <template v-else>
        <n-card
          v-for="l in activeLeaves" :key="l.id" size="small" data-testid="sub-leave"
          :title="leaveTitle(l)"
        >
          <template
            v-if="pendingOf(l).length > 1 || swapIds(l).length || substituteIds(l).length
              || coverPrintIds(l).length || substituteOnlyIds(l).length || isSwapOnly(l)"
            #header-extra
          >
            <n-space size="small">
              <n-popconfirm v-if="isSwapOnly(l)" @positive-click="cancelSwapOnly(l)">
                <template #trigger>
                  <n-button size="small" tertiary type="error" data-testid="sub-cancel-swap">
                    取消這筆調課
                  </n-button>
                </template>
                取消後照原課表上課;已經成立的調課會通知對方。確定?
              </n-popconfirm>
              <n-button
                v-if="pendingOf(l).length > 1 && !isSwapOnly(l)" size="small" type="primary" ghost
                data-testid="sub-batch-open" @click="openBatch(l)"
              >
                整批指派代課
              </n-button>
              <n-button
                v-if="substituteOnlyIds(l).length" size="small" data-testid="sub-billing-open"
                @click="openBilling(l, null)"
              >
                修改計費方式({{ substituteOnlyIds(l).length }} 節)
              </n-button>
              <n-button
                v-if="l.affected_periods.length || l.homeroom_covers.length" size="small"
                data-testid="sub-print-summary" @click="openLeaveSummary(l.id)"
              >
                列印總表
              </n-button>
              <n-button
                v-if="swapIds(l).length" size="small" data-testid="sub-print-leave"
                @click="printSlips('swap', swapIds(l))"
              >
                列印調課單({{ swapIds(l).length }} 節)
              </n-button>
              <n-button
                v-if="substituteIds(l).length" size="small" data-testid="sub-print-leave-sub"
                @click="printSlips('substitute', substituteIds(l))"
              >
                列印代課單({{ substituteIds(l).length }} 節)
              </n-button>
              <n-button
                v-if="coverPrintIds(l).length" size="small" data-testid="sub-print-leave-cover"
                @click="printCovers(coverPrintIds(l))"
              >
                列印代導單({{ coverPrintIds(l).length }} 天)
              </n-button>
            </n-space>
          </template>
          <n-space vertical size="small">
            <n-text v-if="l.reason" depth="3" data-testid="sub-reason">事由:{{ l.reason }}</n-text>
            <n-alert
              v-if="l.proposed_name" :show-icon="false" :bordered="false"
              :type="pendingOf(l).length ? 'warning' : 'default'" data-testid="sub-proposed"
            >
              <n-space align="center">
                <n-text>{{ l.teacher_name }}自己找好的代課老師:<strong>{{ l.proposed_name }}</strong></n-text>
                <n-text v-if="l.proposed_note" depth="3">說明:{{ l.proposed_note }}</n-text>
                <template v-if="pendingOf(l).length">
                  <n-button
                    v-if="canAssignProposed(l)" size="small" type="primary"
                    data-testid="sub-proposed-assign" @click="openBatch(l, l.proposed_teacher_id)"
                  >
                    指派{{ l.proposed_name }}代課
                  </n-button>
                  <n-text v-else depth="3" data-testid="sub-proposed-new">
                    不在目前的教師名單:確認資格與文件後,先到「基礎資料 › 教師」新增(勾選外聘),再回來指派。
                  </n-text>
                </template>
              </n-space>
            </n-alert>
            <div v-for="p in l.affected_periods" :key="p.id" data-testid="sub-period">
              <n-space align="center" :wrap="false">
                <n-tag size="small" :type="statusOf(p, STATUS).type as never" data-testid="sub-status">
                  {{ statusOf(p, STATUS).label }}
                </n-tag>
                <n-text style="min-width: 260px">
                  {{ withWeekday(p.date) }} {{ p.period_name }} ·
                  {{ p.class_names }} {{ p.subject_name }}
                  <n-text v-if="p.room_name" depth="3">@{{ p.room_name }}</n-text>
                </n-text>
                <n-text
                  v-if="p.sub_type || p.handler_name" type="success" data-testid="sub-handler"
                >
                  {{ dispositionText(l, p) }}
                </n-text>
                <n-button
                  v-if="p.status === 'pending'" size="small" type="primary"
                  data-testid="sub-handle" @click="openPeriod(p)"
                >
                  {{ openId === p.id ? '收合' : p.is_past ? '補登' : '處理' }}
                </n-button>
                <n-button
                  v-else-if="p.status === 'resolved'" size="small" tertiary
                  data-testid="sub-undo" @click="undo(p)"
                >
                  撤回
                </n-button>
                <n-button
                  v-if="p.sub_type === 'swap' && p.status !== 'cancelled'" size="small" tertiary
                  data-testid="sub-print-slip" @click="printSlips('swap', [p.id])"
                >
                  列印調課單
                </n-button>
                <n-button
                  v-if="(p.sub_type === 'substitute' || p.sub_type === 'merge')
                    && p.status !== 'cancelled'"
                  size="small" tertiary
                  data-testid="sub-print-slip-sub" @click="printSlips('substitute', [p.id])"
                >
                  列印代課單
                </n-button>
                <n-button
                  v-if="p.sub_type === 'substitute' && p.status !== 'cancelled'"
                  size="small" tertiary data-testid="sub-billing-one" @click="openBilling(l, p)"
                >
                  改計費
                </n-button>
              </n-space>

              <!-- 展開:代課推薦 + 其他處置 -->
              <n-card
                v-if="openId === p.id" size="small" embedded style="margin: 8px 0 8px 40px"
                data-testid="sub-panel"
              >
                <n-space vertical size="small">
                  <n-text v-if="isSwapOnly(l)" depth="3" data-testid="sub-swaponly-hint">
                    {{ l.teacher_name }}沒有請假,只能選調課:請另一位老師來上這一節,
                    {{ l.teacher_name }}再找一天補回對方的一節。
                  </n-text>
                  <n-alert
                    v-if="p.is_past && isSwapOnly(l)" type="info" :bordered="false"
                    data-testid="sub-backfill-swap-hint"
                  >
                    這一節已經過了:補登調課只留紀錄,不會通知老師(補課的節次也可以選已經過去的)。
                    補登後就不能再修改或撤回;登錯了請按「取消這筆調課」後重新登記。
                  </n-alert>
                  <n-alert v-else-if="p.is_past" type="info" :bordered="false" data-testid="sub-backfill-hint">
                    這一節已經過了:補登後直接列入代課鐘點統計,不會通知老師。
                    補登後就不能再修改或撤回,請確認後再按。
                  </n-alert>
                  <n-space v-if="!isSwapOnly(l)" size="small" data-testid="sub-actions">
                    <!-- 處理方式放最上面(v1.7.6):先前排在代課名單下面,要捲很久才看得到 -->
                    <n-text depth="3">處理方式:</n-text>
                    <n-button
                      size="tiny" :type="!swapOpen && !mergeOpen ? 'primary' : 'default'"
                      data-testid="sub-substitute" @click="showSubstitute"
                    >
                      代課
                    </n-button>
                    <!-- 調課要安排之後的補課節次,已經過去的節次無法補登調課 -->
                    <n-button
                      v-if="!p.is_past"
                      size="tiny" :type="swapOpen ? 'primary' : 'default'"
                      data-testid="sub-swap" @click="toggleSwap(p)"
                    >
                      調課
                    </n-button>
                    <n-button
                      size="tiny" :type="mergeOpen ? 'primary' : 'default'"
                      data-testid="sub-merge" @click="toggleMerge(p)"
                    >
                      併班
                    </n-button>
                    <n-button
                      size="tiny" data-testid="sub-selfstudy" @click="assign(p, 'self_study')"
                    >
                      自習
                    </n-button>
                    <n-button size="tiny" data-testid="sub-cancel" @click="assign(p, 'cancel')">
                      不處理
                    </n-button>
                  </n-space>
                  <n-alert
                    v-if="loadError" type="error" :bordered="false" data-testid="sub-load-error"
                  >
                    名單載入失敗:{{ loadError }}。請重新整理頁面再試一次;一直失敗的話,
                    請把這段訊息告訴系統管理者。
                  </n-alert>
                  <n-text v-if="loadingRec" depth="3">計算可代教師中…</n-text>

                  <!-- 選了調課或併班,就只看那一塊;再按一次回到代課名單 -->
                  <template v-else-if="rec && !isSwapOnly(l) && !swapOpen && !mergeOpen">
                    <n-select
                      v-if="rec.candidates.length || rec.blocked.length"
                      v-model:value="pickTeacherId" :options="pickOptions(rec)"
                      :filter="matchTeacherName" filterable clearable size="small"
                      style="max-width: 420px" placeholder="直接打老師的名字找人"
                      data-testid="sub-find-teacher"
                    />
                    <n-alert
                      v-if="!rec.candidates.length" type="warning" :bordered="false"
                      data-testid="sub-nocandidate"
                    >
                      {{ rec.no_candidate_hint }}
                    </n-alert>

                    <template v-else>
                      <n-space align="center">
                        <n-text depth="3">代課鐘點</n-text>
                        <n-switch v-model:value="countsHours" size="small" />
                        <n-text depth="3">{{ countsHours ? '計入' : '不計' }}</n-text>
                        <n-text depth="3">計費方式</n-text>
                        <n-select
                          v-model:value="funding" size="small" style="width: 150px"
                          filterable tag :options="fundingOptions"
                          data-testid="sub-funding"
                        />
                      </n-space>
                      <div
                        v-for="c in shownCandidates"
                        :key="c.teacher_id" data-testid="sub-candidate"
                      >
                        <n-space align="center" :wrap="false">
                          <n-button
                            size="small" type="primary" ghost
                            data-testid="sub-pick" @click="assign(p, 'substitute', c)"
                          >
                            指派 {{ c.teacher_name }}
                          </n-button>
                          <n-tag size="small" :type="candidateTagType(c) as never">
                            {{ c.reasons.join(' · ') }}
                          </n-tag>
                        </n-space>
                      </div>
                      <n-button
                        v-if="hiddenCandidateCount > 0" size="small" quaternary
                        data-testid="sub-show-all" @click="showAllCandidates = true"
                      >
                        顯示全部(還有 {{ hiddenCandidateCount }} 位)
                      </n-button>
                    </template>
                  </template>

                  <!-- 併班:把這班併到這一節正在上課的老師那裡一起上(v1.3.5) -->
                  <div v-if="mergeOpen" class="swap" data-testid="sub-merge-panel">
                    <n-text depth="3" class="swap-intro">
                      併班 = 把 {{ p.class_names }} 併到這一節正在上課的老師班上一起上(不另計代課鐘點)。
                      同年級的排前面;沒有課的老師請用上面的「代課」。
                    </n-text>
                    <n-text v-if="loadingMerge" depth="3">找這一節在上課的老師中…</n-text>
                    <n-text
                      v-else-if="mergeOptions && !mergeOptions.some((o) => !o.blocked_reason)"
                      depth="3" data-testid="sub-merge-empty"
                    >
                      {{ mergeOptions.length
                        ? '這一節在上課的老師都不能併班(原因寫在名字後面);可改用代課或自習。'
                        : '這一節沒有其他老師在上課,無法併班;可改用代課或自習。' }}
                    </n-text>
                    <div v-for="o in mergeOptions ?? []" :key="`${o.teacher_id}-${o.class_names}`" class="swap-partner">
                      <n-space align="center" size="small">
                        <n-button
                          size="small" type="primary" ghost data-testid="sub-merge-pick"
                          :disabled="!!o.blocked_reason" @click="assignMerge(p, o)"
                        >
                          併到 {{ o.teacher_name }}({{ o.class_names }})
                        </n-button>
                        <n-text>{{ o.subject_name }}</n-text>
                        <n-tag v-if="o.same_grade" size="small" type="success">同年級</n-tag>
                        <n-tag v-if="o.same_subject" size="small" type="info">同科目</n-tag>
                        <n-text v-if="o.blocked_reason" type="error" data-testid="sub-merge-blocked">
                          {{ o.blocked_reason }}
                        </n-text>
                      </n-space>
                    </div>
                  </div>

                  <!-- 調課:乙來上這一節,甲在往後幾週內補回乙的一節 -->
                  <div v-if="swapOpen" class="swap" data-testid="sub-swap-panel">
                    <n-space size="small" style="margin-bottom: 6px">
                      <n-button
                        size="small" :type="swapMode === 'pair' ? 'primary' : 'default'"
                        :secondary="swapMode !== 'pair'" data-testid="sub-swap-mode-pair"
                        @click="onSwapModeChange(p, 'pair')"
                      >
                        兩人互調
                      </n-button>
                      <n-button
                        size="small" :type="swapMode === 'triangle' ? 'primary' : 'default'"
                        :secondary="swapMode !== 'triangle'" data-testid="sub-swap-mode-triangle"
                        @click="onSwapModeChange(p, 'triangle')"
                      >
                        三角調課
                      </n-button>
                    </n-space>
                    <n-text depth="3" class="swap-intro">
                      <template v-if="swapMode === 'pair'">
                        調課 = 請另一位老師來上這一節,{{ l.teacher_name }}再找一天補回對方的一節(不計代課鐘點)。
                      </template>
                      <template v-else>
                        三角調課 = 同一班三位老師輪流換課:甲老師來上這一節、乙老師來上甲的一節、
                        {{ l.teacher_name }}回來上乙的一節(都不計代課鐘點)。兩人互調湊不出來時用。
                      </template>
                      <template v-if="swapRange()">
                        以下是 {{ shortDate(swapRange()!.from) }} 到 {{ shortDate(swapRange()!.to) }}
                        之間{{ swapMode === 'pair' ? ',雙方都有空的節次' : '可行的組合' }},點一下就成立。
                      </template>
                    </n-text>
                    <n-space align="center" size="small" style="margin-bottom: 6px">
                      <template v-if="swapMode === 'pair'">
                        <n-select
                          :value="swapTeacherId" :options="swapTeacherOptions(l)" filterable clearable
                          size="small" style="width: 200px" placeholder="只看也教這班的老師"
                          data-testid="sub-swap-teacher"
                          @update:value="(v: number | null) => onSwapTeacherChange(p, v)"
                        />
                        <n-text depth="3">也可以指定其他老師</n-text>
                      </template>
                      <template v-else-if="triangle && !triangle.unavailable">
                        <n-select
                          :value="triTeacherId"
                          :options="triangle.teachers.map((t) => ({ label: t.teacher_name, value: t.teacher_id }))"
                          filterable clearable size="small" style="width: 200px"
                          placeholder="指定老師(選填)" data-testid="sub-tri-teacher"
                          @update:value="(v: number | null) => onTriTeacherChange(p, v)"
                        />
                      </template>
                      <n-text depth="3" style="margin-left: 12px">範圍</n-text>
                      <n-select
                        :value="swapWeeks" :options="SWAP_WEEK_OPTIONS" size="small"
                        style="width: 140px" data-testid="sub-swap-weeks"
                        @update:value="(v: number) => onSwapWeeksChange(p, v)"
                      />
                      <n-text depth="3" style="margin-left: 12px">從</n-text>
                      <n-date-picker
                        :value="swapStart" type="date" clearable size="small"
                        style="width: 150px" placeholder="請假那週"
                        :is-date-disabled="(ts: number) => swapStartDisabled(p, ts)"
                        data-testid="sub-swap-start"
                        @update:value="(v: number | null) => onSwapStartChange(p, v)"
                      />
                      <n-text depth="3">那週開始找</n-text>
                    </n-space>

                    <n-text v-if="loadingSwap" depth="3">尋找可對調的節次…</n-text>
                    <!-- 三角調課(v1.4.20) -->
                    <template v-else-if="swapMode === 'triangle' && triangle">
                      <n-alert
                        v-if="triangle.unavailable" type="info" :bordered="false"
                        data-testid="sub-tri-unavailable"
                      >
                        {{ triangle.unavailable }}
                      </n-alert>
                      <template v-else>
                        <!-- 指定老師:寫出湊不成的原因(v1.4.21) -->
                        <div v-if="triangle.check" class="tri-check" data-testid="sub-tri-check">
                          <n-alert v-if="triangle.check.note" type="info" :bordered="false">
                            {{ triangle.check.note }}
                          </n-alert>
                          <template v-else>
                            <n-text strong>{{ checkTitle(triangle.check) }}</n-text>
                            <template v-if="triangle.check.as_partner.length">
                              <n-text depth="3" class="tri-check-role">
                                當 ①(來上這一節,讓出自己的一節):
                              </n-text>
                              <ul data-testid="sub-tri-check-partner">
                                <li v-for="(t, k) in triangle.check.as_partner" :key="k">{{ t }}</li>
                              </ul>
                            </template>
                            <template v-if="triangle.check.as_third.length">
                              <n-text depth="3" class="tri-check-role">
                                當 ②(來上別人讓出的一節,{{ l.teacher_name }}回來上{{ triangle.check.teacher_name }}的課):
                              </n-text>
                              <ul data-testid="sub-tri-check-third">
                                <li v-for="(t, k) in triangle.check.as_third" :key="k">{{ t }}</li>
                              </ul>
                            </template>
                          </template>
                        </div>
                        <n-alert
                          v-if="!triangle.options.length && !triangle.check" type="info" :bordered="false"
                          data-testid="sub-tri-empty"
                        >
                          這段期間找不到三位老師都有空的組合,可試著放寬週數或改從其他週開始找。
                        </n-alert>
                        <n-text v-if="triangle.options.length" depth="3" class="swap-note">
                          共 {{ triangle.total }} 組{{ triangle.total > triangle.options.length
                            ? `(先列最早換完的 ${triangle.options.length} 組)` : '' }},兩節都越早的排越前面{{
                            triangle.check ? '' : '。找不到想要的老師?在「指定老師」選他,會寫出湊不成的原因' }}
                        </n-text>
                        <div class="tri-list">
                          <n-button
                            v-for="(o, i) in triangle.options.slice(0, triangleShown)"
                            :key="i" class="tri-option" size="small" ghost type="primary"
                            data-testid="sub-tri-option" @click="assignTriangle(l, p, o)"
                          >
                            <span
                              v-for="(step, k) in triangleSteps(l.teacher_name, o)" :key="k"
                              class="tri-step"
                            >
                              {{ ['①', '②', '③'][k] }} {{ step }}
                            </span>
                          </n-button>
                        </div>
                        <n-button
                          v-if="triangle.options.length > triangleShown" size="small" text
                          type="primary" data-testid="sub-tri-more"
                          @click="triangleShown += TRIANGLE_PAGE"
                        >
                          再顯示 {{ Math.min(TRIANGLE_PAGE, triangle.options.length - triangleShown) }} 組
                        </n-button>
                      </template>
                    </template>
                    <template v-else-if="swapMode === 'pair' && swap">
                      <n-alert
                        v-if="swap.affected_group && swap.partners.length" type="info"
                        :bordered="false" :show-icon="false" data-testid="sub-swap-group-note"
                      >
                        這節是跑班群組的課,先只列出<strong>同一批班級的跑班</strong>節次:兩節的學生都在群組裡,
                        互換後不影響抽離(例如資源班)或分組。跟一般課互換,群組裡其他班的學生會受影響。
                      </n-alert>
                      <n-alert
                        v-if="!swap.partners.length" type="info" :bordered="false"
                        data-testid="sub-swap-empty"
                      >
                        {{ swapTeacherId
                          ? '這位老師目前無法對調(可能已停用)。'
                          : '沒有其他老師也教這個班,可以從上方指定一位老師看看。' }}
                      </n-alert>
                      <div
                        v-for="partner in swap.partners" :key="partner.teacher_id"
                        class="swap-partner" data-testid="sub-swap-partner"
                      >
                        <n-space align="center" size="small">
                          <b>{{ partner.teacher_name }}</b>
                          <n-tag v-if="partner.teaches_same_class" size="small" type="success">
                            也教這班
                          </n-tag>
                        </n-space>
                        <n-text v-if="partner.blocked_reason" depth="3" class="swap-note">
                          無法對調:{{ partner.blocked_reason }}
                        </n-text>
                        <n-text v-else-if="!partner.options.length" depth="3" class="swap-note">
                          這段期間找不到雙方都有空的節次,可試著放寬週數、改從其他週開始找,或改用上方的「三角調課」
                        </n-text>
                        <n-space v-else size="small" class="swap-note">
                          <n-text
                            v-if="!visibleOptions(partner).length" depth="3"
                            data-testid="sub-swap-no-group"
                          >
                            沒有同一批班級的跑班節次可以換
                          </n-text>
                          <n-button
                            v-for="opt in visibleOptions(partner)"
                            :key="`${opt.entry_id}-${opt.date}-${opt.period_no}`"
                            size="small"
                            :type="(swap.affected_group ? opt.same_group : opt.same_class) ? 'primary' : 'default'"
                            ghost
                            data-testid="sub-swap-option" @click="assignSwap(l, p, partner, opt)"
                          >
                            {{ shortDate(opt.date) }} {{ opt.period_name }} ·
                            {{ opt.class_names }} {{ opt.subject_name }}
                            <span v-if="opt.in_block" class="swap-block">(連堂之一)</span>
                          </n-button>
                          <n-button
                            v-if="hiddenCount(partner)" size="small" text type="primary"
                            data-testid="sub-swap-more" @click="expandPartner(partner)"
                          >
                            {{ swap.affected_group
                              ? `也列出其他 ${hiddenCount(partner)} 個節次(跟一般課互換,群組裡其他班的學生會受影響)`
                              : `顯示其他班級的 ${hiddenCount(partner)} 個節次` }}
                          </n-button>
                        </n-space>
                        <!-- 換不了的節次(v1.4.12):組長看得出某一節為什麼不能選 -->
                        <div
                          v-if="!partner.blocked_reason && partner.blocked.length" class="swap-note"
                        >
                          <n-button
                            size="small" text data-testid="sub-swap-blocked-toggle"
                            @click="toggleBlocked(partner)"
                          >
                            {{ blockedShown.has(partner.teacher_id)
                              ? '收起換不了的節次'
                              : `另有 ${partner.blocked.length} 節換不了(看原因)` }}
                          </n-button>
                          <ul
                            v-if="blockedShown.has(partner.teacher_id)" class="swap-blocked"
                            data-testid="sub-swap-blocked"
                          >
                            <li
                              v-for="opt in partner.blocked"
                              :key="`${opt.entry_id}-${opt.date}-${opt.period_no}`"
                            >
                              {{ shortDate(opt.date) }} {{ opt.period_name }} ·
                              {{ opt.class_names }} {{ opt.subject_name }}:{{ opt.blocked_reason }}
                            </li>
                          </ul>
                        </div>
                      </div>
                    </template>
                  </div>
                </n-space>
              </n-card>
            </div>
          </n-space>

          <!-- 代導(v1.4.0):請假的是導師,他帶的班每天要有人帶 -->
          <div
            v-if="l.homeroom_covers.length" :class="['covers', { 'covers-sep': l.affected_count }]"
            data-testid="sub-covers"
          >
            <n-text strong>代導</n-text>
            <n-text depth="3">({{ l.teacher_name }} 是導師,請假期間每天要有人帶班)</n-text>
            <div v-for="c in l.homeroom_covers" :key="c.id" class="cover" data-testid="sub-cover">
              <n-space align="center" :wrap="false">
                <n-tag
                  size="small" :type="statusOf(c, COVER_STATUS).type as never"
                  data-testid="sub-cover-status"
                >
                  {{ statusOf(c, COVER_STATUS).label }}
                </n-tag>
                <n-text style="min-width: 260px">
                  {{ withWeekday(c.date) }} {{ c.part_label }} · {{ c.class_name }}
                </n-text>
                <n-text
                  v-if="c.no_cover || c.handler_name" type="success"
                  data-testid="sub-cover-handler"
                >
                  {{ c.no_cover ? '不需代導' : `代導 → ${c.handler_name}` }}
                </n-text>
                <n-button
                  v-if="c.status === 'pending'" size="small" type="primary"
                  data-testid="sub-cover-handle" @click="openCover(c)"
                >
                  {{ coverOpenId === c.id ? '收合' : c.is_past ? '補登代導' : '安排代導' }}
                </n-button>
                <n-button
                  v-else-if="c.status === 'resolved'" size="small" tertiary
                  data-testid="sub-cover-undo" @click="undoCover(c)"
                >
                  撤回
                </n-button>
                <n-button
                  v-if="c.handler_name && c.status !== 'cancelled'" size="small" tertiary
                  data-testid="sub-cover-print" @click="printCovers([c.id])"
                >
                  列印代導單
                </n-button>
              </n-space>

              <n-card
                v-if="coverOpenId === c.id" size="small" embedded style="margin: 8px 0 8px 40px"
                data-testid="sub-cover-panel"
              >
                <n-space vertical size="small">
                  <n-alert v-if="c.is_past" type="info" :bordered="false" data-testid="sub-cover-backfill-hint">
                    這一天已經過了:補登後直接列入代導統計,不會通知老師。補登後就不能再修改或撤回。
                  </n-alert>
                  <n-text depth="3">
                    代導不是上課,有課的老師也可以代導;當天整天請假的老師不會列出。
                  </n-text>
                  <n-space align="center">
                    <n-select
                      v-model:value="coverTeacher" :options="coverSelectOptions" filterable
                      placeholder="選擇代導老師(可打字搜尋)" style="width: 300px"
                      data-testid="sub-cover-teacher"
                    />
                    <n-button
                      size="small" type="primary" :disabled="coverTeacher === null"
                      :loading="coverBusy" data-testid="sub-cover-assign"
                      @click="assignCoverTo(c, false)"
                    >
                      指派這一天
                    </n-button>
                    <n-button
                      v-if="restCount(l, c)" size="small" type="primary" ghost
                      :disabled="coverTeacher === null" :loading="coverBusy"
                      data-testid="sub-cover-assign-all" @click="assignCoverTo(c, true)"
                    >
                      指派整段({{ restCount(l, c) + 1 }} 天)
                    </n-button>
                  </n-space>
                  <n-space size="small" align="center">
                    <n-text depth="3">或</n-text>
                    <n-button size="tiny" data-testid="sub-cover-none" @click="markNoCover(c)">
                      不需代導
                    </n-button>
                    <n-text depth="3">(例如整班校外教學)</n-text>
                  </n-space>
                </n-space>
              </n-card>
            </div>
          </div>
        </n-card>
      </template>
    </n-space>

    <n-modal
      v-model:show="nsShow" preset="card" style="max-width: 560px" title="新增調課(未請假)"
      data-testid="sub-new-swap-modal"
    >
      <n-space vertical>
        <n-text depth="3">
          老師沒有請假,只是要和別人調課時用這裡。勾選要調的節次後,
          會直接列出可以對調的節次。這筆不會出現在「請假登記」,也不算請假。
        </n-text>
        <n-text depth="3" data-testid="sub-ns-linked-hint">
          同一天有好幾節要一起換(例如學校活動,兩班的第七、八節同時對調),
          請在這裡一次勾齊:勾在一起的節次都會交給別人上,彼此的時段就能拿來補課。
        </n-text>
        <n-text depth="3" data-testid="sub-ns-backfill-hint">
          已經上過的調課也可以事後補登(留紀錄用):補登不會通知老師,
          之後在「調代課紀錄」查得到。
        </n-text>
        <n-space align="center">
          <n-text style="min-width: 40px">教師</n-text>
          <n-select
            v-model:value="nsTeacher" :options="activeTeacherOptions"
            filterable placeholder="選擇教師" style="width: 200px" data-testid="sub-ns-teacher"
            @update:value="loadDayPeriods"
          />
          <n-text style="min-width: 40px">日期</n-text>
          <n-date-picker
            v-model:value="nsDate" type="date" data-testid="sub-ns-date"
            @update:value="loadDayPeriods"
          />
        </n-space>
        <n-text v-if="nsPeriods && !nsPeriods.length" depth="3" data-testid="sub-ns-empty">
          這一天他沒有課(週末、沒排課,或課表尚未發布)。
        </n-text>
        <n-checkbox-group v-else-if="nsPeriods" v-model:value="nsSelected">
          <n-space vertical size="small">
            <n-checkbox
              v-for="p in nsPeriods" :key="p.period_no" :value="p.period_no"
              :disabled="!!p.taken_by" data-testid="sub-ns-period"
            >
              {{ p.period_name }} · {{ p.class_names }} {{ p.subject_name }}
              <n-text v-if="dayPeriodNote(p)" depth="3">({{ dayPeriodNote(p) }})</n-text>
            </n-checkbox>
          </n-space>
        </n-checkbox-group>
        <n-input
          v-model:value="nsReason" placeholder="事由(選填,例如:參加研習)" maxlength="200"
          data-testid="sub-ns-reason"
        />
        <n-space justify="end">
          <n-button @click="nsShow = false">取消</n-button>
          <n-button
            type="primary" :loading="nsBusy" :disabled="!nsSelected.length"
            data-testid="sub-ns-create" @click="createNewSwap"
          >
            下一步:選對調節次
          </n-button>
        </n-space>
      </n-space>
    </n-modal>

    <n-modal
      :show="!!billingLeave" preset="card" style="max-width: 480px" data-testid="sub-billing"
      :title="billingPeriod
        ? `修改計費方式:${shortDate(billingPeriod.date)} ${billingPeriod.period_name}`
        : `修改計費方式:${billingLeave?.teacher_name ?? ''} 的代課`"
      @update:show="billingLeave = null"
    >
      <n-space vertical>
        <n-text depth="3">
          {{ billingPeriod
            ? '只改這一節的計費方式,代課老師不變。'
            : `這張假單的 ${billingLeave ? substituteOnlyIds(billingLeave).length : 0} 節代課一起改,代課老師不變。` }}
          已經上過的課也可以改;不會通知老師,月結統計會跟著更新。
        </n-text>
        <n-space align="center">
          <n-text style="min-width: 70px">計費方式</n-text>
          <n-select
            v-model:value="billingFunding" :options="fundingOptions" filterable tag
            style="width: 200px" data-testid="sub-billing-funding"
          />
        </n-space>
        <n-space align="center">
          <n-text style="min-width: 70px">代課鐘點</n-text>
          <n-switch v-model:value="billingCounts" size="small" data-testid="sub-billing-counts" />
          <n-text depth="3">{{ billingCounts ? '計入' : '不計' }}</n-text>
        </n-space>
        <n-space justify="end">
          <n-button @click="billingLeave = null">取消</n-button>
          <n-button
            type="primary" :loading="billingBusy" :disabled="!billingFunding"
            data-testid="sub-billing-save" @click="saveBilling"
          >
            儲存
          </n-button>
        </n-space>
      </n-space>
    </n-modal>

    <n-modal
      v-model:show="batchShow" preset="card" style="max-width: 560px"
      :title="`整批指派代課:${batchLeave?.teacher_name ?? ''}`" data-testid="sub-batch"
    >
      <n-space vertical>
        <n-text depth="3">
          把這張假單還沒處理的節次,一次指派給同一位代課老師。已經處理過的節次不會更動;
          代課老師自己有課的節次會跳過,並列出來讓你另外找人。
        </n-text>
        <n-text v-if="hasPastPending" depth="3" data-testid="sub-batch-backfill">
          已經過去、還沒處理的節次會一併補登:直接列入鐘點統計,不會通知老師。
        </n-text>
        <n-space align="center">
          <n-text style="min-width: 70px">代課老師</n-text>
          <n-select
            v-model:value="batchTeacher" :options="batchTeacherOptions" filterable
            placeholder="選擇教師" style="width: 240px" data-testid="sub-batch-teacher"
          />
        </n-space>
        <n-space align="center">
          <n-text style="min-width: 70px">計費方式</n-text>
          <n-select
            v-model:value="batchFunding" :options="fundingOptions" filterable tag
            style="width: 240px" data-testid="sub-batch-funding"
          />
        </n-space>
        <n-space align="center">
          <n-text style="min-width: 70px">範圍</n-text>
          <n-select
            v-model:value="batchDate" :options="batchDateOptions"
            style="width: 320px" data-testid="sub-batch-date"
          />
        </n-space>

        <n-alert
          v-if="batchSkipped.length" type="warning" :show-icon="true"
          :title="`已指派 ${batchDone} 節;有 ${batchSkipped.length} 節沒有派成`"
          data-testid="sub-batch-skipped"
        >
          <ul class="batch-skips">
            <li v-for="s in batchSkipped" :key="s.affected_period_id" data-testid="sub-batch-skip">
              {{ withWeekday(s.date) }} {{ s.period_name }} · {{ s.class_names }} {{ s.subject_name }}
              ——{{ s.reason }}
            </li>
          </ul>
          這幾節仍是「待處理」,請關閉視窗後個別處理。
        </n-alert>

        <n-space justify="end">
          <n-button data-testid="sub-batch-close" @click="batchShow = false">
            {{ batchSkipped.length ? '關閉' : '取消' }}
          </n-button>
          <n-button
            v-if="!batchSkipped.length" type="primary" :loading="batchBusy"
            :disabled="batchTeacher === null" data-testid="sub-batch-run" @click="runBatch"
          >
            指派
          </n-button>
        </n-space>
      </n-space>
    </n-modal>
  </div>
</template>

<style scoped>
.batch-skips { margin: 4px 0 6px; padding-left: 20px; }
.covers-sep { margin-top: 12px; padding-top: 8px; border-top: 1px dashed rgba(128, 128, 128, 0.35); }
.cover { margin-top: 6px; }
.swap { margin-top: 8px; padding-top: 8px; border-top: 1px dashed rgba(128, 128, 128, 0.35); }
.swap-intro { display: block; margin-bottom: 6px; }
.swap-partner { margin: 6px 0; }
.swap-note { display: block; margin: 4px 0 0 12px; }
.swap-block { margin-left: 4px; opacity: 0.7; }
.swap-blocked { margin: 4px 0 0; padding-left: 20px; opacity: 0.65; font-size: 13px; }
.tri-list { display: flex; flex-direction: column; gap: 6px; margin: 6px 0; }
.tri-check { margin: 4px 0 8px; padding: 8px 12px; border-left: 3px solid #2080f0; background: rgba(32, 128, 240, 0.06); }
.tri-check ul { margin: 2px 0 6px; padding-left: 20px; }
.tri-check-role { display: block; margin-top: 4px; }
.tri-option { height: auto; padding: 6px 10px; justify-content: flex-start; white-space: normal; }
.tri-option :deep(.n-button__content) { display: flex; flex-wrap: wrap; gap: 4px 14px; text-align: left; }
.tri-step { white-space: nowrap; }
</style>
