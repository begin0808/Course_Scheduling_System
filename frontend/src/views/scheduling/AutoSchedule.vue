<script setup lang="ts">
import {
  NAlert, NButton, NCard, NCheckbox, NCheckboxGroup, NEmpty, NInputNumber, NPopconfirm, NProgress,
  NSelect, NSpace, NTag, NText, useMessage,
} from 'naive-ui'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { ApiError } from '@/api/client'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterListItem } from '@/api/semesters'
import {
  cancelSolveJob, getConstraintConfig, getSolveJob, listActiveSolveJobs, listRelaxable, preflight,
  saveConstraintConfig, startAutoSchedule, stopSolveJob,
} from '@/api/solver'
import type {
  ConstraintConfig, PreflightIssue, PreflightReport, RelaxableOption, SolveJob,
} from '@/api/solver'
import { createTimetable, listTimetables, lockEntries } from '@/api/timetables'
import type { TimetableBrief } from '@/api/timetables'
import { keepSelection } from './keepSelection'

const message = useMessage()
const router = useRouter()

const POLL_MS = 2000

const semesters = ref<SemesterListItem[]>([])
const sid = ref<number | null>(null)
const drafts = ref<TimetableBrief[]>([])
const sourceId = ref<number | null>(null)
// 這個學期一份課表都沒有(v1.8.4):按「開始排課」時才建「草稿A」,只是打開這頁不建
const noTimetables = ref(false)
const minutes = ref(10) // timeout 預設 10 分鐘

const check = ref<PreflightReport | null>(null)
const job = ref<SolveJob | null>(null)
const blockingIssues = ref<PreflightIssue[]>([])
// 開始不了的原因(v1.9.6):排課程式沒在跑、同學期已有排課……訊息長,不能只閃一下就消失
const startError = ref('')
const starting = ref(false)
// 回到頁面時接回的、先前開始的排課(v1.9.6)
const resumed = ref(false)

const relaxable = ref<RelaxableOption[]>([])
const allowPartial = ref(false)
const relax = ref<string[]>([])

// 排課規則(v1.6.1):同班同科目每日節數上限。手動拖課、自動排課、檢查課表都用這個值,
// 每個學期各存一份;以前只有 API 改得到,畫面上一直是預設的 2 節。
const config = ref<ConstraintConfig | null>(null)
const dailyCap = ref<number | null>(2)
const savingRules = ref(false)
const rulesDirty = computed(() =>
  config.value !== null && dailyCap.value !== null && dailyCap.value !== config.value.daily_subject_cap)

async function loadRules() {
  const id = sid.value
  if (!id) return
  config.value = null
  const loaded = await getConstraintConfig(id)
  if (sid.value !== id) return  // 已切到別的學期,這份不要蓋上去
  config.value = loaded
  dailyCap.value = loaded.daily_subject_cap
}

async function onSaveRules() {
  const c = config.value
  if (!sid.value || !c || dailyCap.value === null) return
  savingRules.value = true
  try {
    // 整份覆寫:其他參數與軟約束權重照原值送回,只改每日上限
    config.value = await saveConstraintConfig(sid.value, {
      daily_subject_cap: dailyCap.value,
      teacher_daily_max: c.teacher_daily_max,
      teacher_consecutive_max: c.teacher_consecutive_max,
      weights: c.weights,
    })
    dailyCap.value = config.value.daily_subject_cap
    message.success(`已儲存:同班同科目每天最多 ${dailyCap.value} 節`)
  } catch (e) {
    message.error((e as ApiError).detail || '儲存失敗')
  } finally {
    savingRules.value = false
  }
}

let timer: ReturnType<typeof setInterval> | null = null

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const draftOptions = computed(() =>
  drafts.value.map((t) => ({
    label: t.locked_count
      ? `${t.name}(${t.entry_count} 格,鎖定 ${t.locked_count})`
      : `${t.name}(${t.entry_count} 格)`,
    value: t.id,
  })))
// 來源草稿已排、但沒鎖定的格數(v1.7.8):這些課只是起點,自動排課可能移走
const source = computed(() => drafts.value.find((t) => t.id === sourceId.value) ?? null)
const sourceUnlocked = computed(() =>
  source.value ? source.value.entry_count - source.value.locked_count : 0)
const locking = ref(false)
async function onLockSource() {
  const s = source.value
  if (!s) return
  locking.value = true
  try {
    await lockEntries(s.id, true)
    message.success(`「${s.name}」已排的課都鎖定了`)
    await reload() // 重新讀取,同時讓鎖定前送出、還沒回來的清單作廢(v1.9.21)
  } catch (err) {
    message.error((err as ApiError).detail || '鎖定失敗')
  } finally {
    locking.value = false
  }
}

const running = computed(() => job.value?.status === 'queued' || job.value?.status === 'running')
const explaining = computed(() => running.value && job.value?.phase === 'explaining')
const conflict = computed(() => job.value?.conflict ?? null)
const conflictCauses = computed(() => conflict.value?.causes ?? [])
const unscheduled = computed(() => job.value?.unscheduled ?? [])

// 進行中顯示「已用掉多少時間預算」;結束後一律填滿——提前結束時 elapsed 可能只有 1%,
// 進度條停在最左邊卻寫著「已完成」會讓人以為排壞了。
const progressPercent = computed(() => {
  if (!job.value) return 0
  if (!running.value) return 100
  return Math.min(100, Math.round((job.value.elapsed / job.value.max_seconds) * 100))
})

const statusTagType = computed(() => {
  if (running.value) return 'info'
  if (job.value?.status === 'finished') return 'success'
  if (job.value?.status === 'cancelled') return 'warning'
  return 'error'
})

const STATUS_LABELS: Record<string, string> = {
  queued: '排隊中', running: '排課中', finished: '已完成', failed: '失敗', cancelled: '已取消',
}
const statusLabel = computed(() =>
  (explaining.value ? '定位無解原因中' : STATUS_LABELS[job.value?.status ?? ''] ?? ''))

const codeName = (code: string) => relaxable.value.find((o) => o.code === code)?.name ?? code

// 有試解在時限內沒判定出來。each 的每一項仍是驗證過的,只是清單可能不全;
// joint 則連「這組是不是最小」都沒把握。兩者要說不同的話。
const incompleteNote = computed(() => {
  if (conflict.value?.mode === 'joint') return '(時間有限,這組未必是最小的組合)'
  return '(時間有限,可能還有其他原因未列出)'
})

const queued = computed(() => job.value?.status === 'queued')
const queueAhead = computed(() => (queued.value ? job.value?.queue_ahead ?? [] : []))
const semesterLabel = (id: number) => semesters.value.find((s) => s.id === id)?.label ?? '其他學期'
// 前面的排課最晚還要多久:各自的時間上限減掉已跑的時間(無解時另有約 1 分鐘找原因,不計)
const waitMinutes = computed(() => Math.max(1, Math.ceil(
  queueAhead.value.reduce((n, a) => n + Math.max(0, a.max_seconds - a.elapsed), 0) / 60)))
const aheadText = (a: { semester_id: number; source_name: string; status: string; elapsed: number }) =>
  `${semesterLabel(a.semester_id)}「${a.source_name}」` +
  (a.status !== 'running' ? '(排隊中)'
    : a.elapsed < 60 ? '(排課中,剛開始)' : `(排課中,已跑 ${Math.floor(a.elapsed / 60)} 分鐘)`)

const elapsedText = computed(() => {
  const s = job.value?.elapsed ?? 0
  return s < 1 ? '不到 1 秒' : `${Math.round(s)} 秒`
})
const unplacedPeriods = computed(() => unscheduled.value.reduce((n, u) => n + u.periods, 0))

function stopPolling() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}
onUnmounted(stopPolling)

// 只採用最後一次讀取的結果:切換學期、鎖定都會重新讀取,先送出的可能比較晚回來,
// 用了就會把畫面蓋回舊的狀態(鎖定後又顯示「沒鎖定」,v1.9.21)
let latestLoad = 0
async function reload() {
  if (!sid.value) return
  const mine = ++latestLoad
  const all = await listTimetables(sid.value)
  if (mine !== latestLoad) return
  // 新學期還沒有任何課表:「開始排課」照樣按得下去,按了才建「草稿A」當起點(v1.4.8 起是
  // 打開這頁就建,v1.8.4 改成按了才建,只是切過來看看不會多一份草稿)
  noTimetables.value = all.length === 0
  drafts.value = all.filter((t) => t.status === 'draft')
  // 排完重新載入時保留剛才選的來源草稿(v1.8.4:以前一律跳回第一份)
  sourceId.value = keepSelection(drafts.value, sourceId.value)
  const result = await preflight(sid.value)
  if (mine === latestLoad) check.value = result
}

function startPolling() {
  stopPolling()
  timer = setInterval(poll, POLL_MS)
}

/**
 * 接回這個學期還在背景跑的排課(v1.9.6)。排課跑在伺服器上,離開頁面或重新整理都不會中斷;
 * 以前回來看不到它,再按一次開始,新的那次就排在後面乾等,畫面停在「排隊中」。
 */
async function attachActive() {
  const id = sid.value
  if (!id) return
  let active: SolveJob[]
  try {
    active = await listActiveSolveJobs(id)
  } catch {
    return  // 查不到就算了,不影響開始排課
  }
  const first = active[0]
  if (sid.value !== id || !first) return
  job.value = first
  resumed.value = true
  minutes.value = Math.max(1, Math.round(first.max_seconds / 60))
  if (drafts.value.some((t) => t.id === first.source_timetable_id)) {
    sourceId.value = first.source_timetable_id
  }
  startPolling()
}

async function onSemesterChange(id: number) {
  sid.value = id
  job.value = null
  resumed.value = false
  blockingIssues.value = []
  startError.value = ''
  stopPolling()
  await Promise.all([reload(), loadRules()])
  await attachActive()
}

onMounted(async () => {
  ;[semesters.value, relaxable.value] = await Promise.all([listSemesters(), listRelaxable()])
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

async function poll() {
  if (!job.value) return
  try {
    job.value = await getSolveJob(job.value.job_id)
  } catch {
    stopPolling()
    return
  }
  if (!running.value) {
    stopPolling()
    if (job.value.status === 'finished') message.success(`已產生「${job.value.result_name}」`)
    if (job.value.status === 'cancelled') message.info('已取消排課')
    if (job.value.status === 'failed') message.error(job.value.error ?? '排課失敗')
    await reload()
  }
}

async function onStart() {
  if (!sourceId.value && !noTimetables.value) return
  starting.value = true
  blockingIssues.value = []
  startError.value = ''
  try {
    if (!sourceId.value && sid.value) {
      const created = await createTimetable(sid.value, '草稿A')
      noTimetables.value = false
      drafts.value = (await listTimetables(sid.value)).filter((t) => t.status === 'draft')
      sourceId.value = created.id
    }
    if (!sourceId.value) return
    const { job_id } = await startAutoSchedule(sourceId.value, minutes.value * 60, {
      allowPartial: allowPartial.value,
      relax: allowPartial.value ? relax.value : [],
    })
    job.value = await getSolveJob(job_id)
    resumed.value = false
    startPolling()
  } catch (e) {
    const detail = (e as ApiError).detail as unknown
    if (detail && typeof detail === 'object' && 'issues' in detail) {
      blockingIssues.value = (detail as { issues: PreflightIssue[] }).issues
      message.error('資料未通過排課前置檢查')
    } else {
      startError.value = (e as ApiError).message || '無法啟動排課'
      message.error('無法開始排課')
      // 409:這個學期已經有排課在跑(例如另一個分頁開始的)→ 把它接回來顯示
      if ((e as ApiError).status === 409) await attachActive()
    }
  } finally {
    starting.value = false
  }
}

/** 照著衝突報告的建議重試:勾好可放寬的項目,直接再排一次。 */
async function onRetryPartial() {
  allowPartial.value = true
  relax.value = conflict.value?.relaxable_codes ?? []
  job.value = null
  await onStart()
}

async function onStop() {
  if (!job.value) return
  await stopSolveJob(job.value.job_id)
  message.info('已要求提前結束,將保留目前最佳解')
}
async function onCancel() {
  if (!job.value) return
  const wasQueued = queued.value
  job.value = await cancelSolveJob(job.value.job_id)
  // 還在排隊的會立刻取消(v1.9.6);排課中的要等它停下來,輪詢會接到「已取消」
  if (wasQueued) {
    stopPolling()
    message.info('已取消排課')
  } else {
    message.info('已要求取消')
  }
}

function openResult() {
  router.push({ name: 'versions' })
}
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center">
      <h2 style="margin: 0">自動排課</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        placeholder="選擇學期" @update:value="onSemesterChange"
      />
    </n-space>

    <n-empty v-if="!sid" description="請先建立學期" />

    <template v-else>
      <!-- 排課前置檢查 -->
      <n-card v-if="check" title="排課前置檢查" size="small">
        <n-space vertical>
          <n-text depth="3">
            {{ check.class_count }} 班 · {{ check.teacher_count }} 位教師 ·
            {{ check.assignment_count }} 筆配課 · 共 {{ check.total_periods }} 節
          </n-text>
          <n-alert v-if="check.ok && check.warning_count === 0" type="success" :bordered="false">
            資料檢查通過,可以開始排課
          </n-alert>
          <n-alert v-else :type="check.ok ? 'warning' : 'error'" :bordered="false">
            {{ check.error_count }} 項錯誤、{{ check.warning_count }} 項提醒
          </n-alert>
          <div v-for="i in check.issues" :key="i.code + i.subject_id" data-testid="pf-issue">
            <n-tag size="small" :type="i.level === 'error' ? 'error' : 'warning'">
              {{ i.level === 'error' ? '錯誤' : '提醒' }}
            </n-tag>
            <n-text style="margin-left: 8px">{{ i.message }}</n-text>
          </div>
        </n-space>
      </n-card>

      <!-- 排課規則 -->
      <n-card v-if="config" title="排課規則" size="small" data-testid="as-rules">
        <n-space vertical>
          <n-space align="center">
            <n-text>同班同科目每日節數上限</n-text>
            <n-input-number
              v-model:value="dailyCap" :min="1" :max="8" style="width: 120px"
              :disabled="running" data-testid="as-daily-cap"
              :input-props="{ 'aria-label': '同班同科目每日節數上限' }"
            >
              <template #suffix>節</template>
            </n-input-number>
            <n-button
              size="small" type="primary" :disabled="!rulesDirty || running" :loading="savingRules"
              data-testid="as-rules-save" @click="onSaveRules"
            >
              儲存
            </n-button>
          </n-space>
          <n-text depth="3">
            同一班的同一個科目,一天最多排幾節「單節」課(預設 2 節)。設成連堂的課是一次上完的整塊,不計入。
            手動拖課、自動排課、檢查課表都照這個數字;每個學期各自設定,複製學期時會一起帶過去。
          </n-text>
          <n-text v-if="rulesDirty" depth="3" data-testid="as-rules-dirty">
            尚未儲存,按「儲存」後才會生效。調低上限後,已排好的課表若超過,會在「檢查課表」列出,不會自動移動。
          </n-text>
        </n-space>
      </n-card>

      <!-- 啟動 -->
      <n-card title="開始排課" size="small">
        <n-space vertical>
          <n-space align="center">
            <n-text>來源草稿</n-text>
            <n-select
              v-model:value="sourceId" :options="draftOptions" style="width: 260px"
              :placeholder="noTimetables ? '草稿A(開始排課時建立)' : '選擇草稿'"
              data-testid="as-source" :disabled="running"
            />
            <n-text>排課時間上限</n-text>
            <n-input-number
              v-model:value="minutes" :min="1" :max="60" style="width: 120px"
              :disabled="running" data-testid="as-minutes"
            >
              <template #suffix>分鐘</template>
            </n-input-number>
            <n-button
              type="primary" :loading="starting" :disabled="(!sourceId && !noTimetables) || running"
              data-testid="as-start" @click="onStart"
            >
              開始排課
            </n-button>
          </n-space>
          <n-text v-if="noTimetables" depth="3" data-testid="as-new-draft">
            這個學期還沒有課表,按「開始排課」會先建立「草稿A」當起點。
          </n-text>
          <n-alert v-else-if="!drafts.length" type="warning" :bordered="false" data-testid="as-no-draft">
            目前沒有草稿可以當排課起點(課表都已發布或封存)。請到「版本與發布」把課表「複製」成新草稿。
          </n-alert>
          <n-text depth="3">
            鎖定的格位會維持原位;其餘已排的課會作為求解起點,結果寫成新草稿,來源草稿不動。
          </n-text>
          <n-alert
            v-if="sourceUnlocked > 0" type="info" :bordered="false" data-testid="as-unlocked"
          >
            <n-space align="center">
              <span>
                這份草稿有 {{ sourceUnlocked }} 格已排但沒鎖定,自動排課可能把它們移走。
                想先排好一部分、剩下交給系統,請先鎖定。
              </span>
              <n-button
                size="small" :loading="locking" :disabled="running"
                data-testid="as-lock-all" @click="onLockSource"
              >
                已排的課全部鎖定
              </n-button>
            </n-space>
          </n-alert>

          <n-checkbox v-model:checked="allowPartial" :disabled="running" data-testid="as-partial">
            允許部分排課(排不下的課列成清單,不要整個失敗)
          </n-checkbox>
          <n-space v-if="allowPartial" align="center" style="padding-left: 24px">
            <n-text depth="3">可放寬:</n-text>
            <n-checkbox-group v-model:value="relax" :disabled="running">
              <n-checkbox
                v-for="o in relaxable" :key="o.code" :value="o.code"
                :label="o.name" :data-testid="`as-relax-${o.code}`"
              />
            </n-checkbox-group>
          </n-space>
          <n-text v-if="allowPartial" depth="3" style="padding-left: 24px">
            班級、教師、場地的「同時段只能有一門課」不可放寬——那是物理限制,不是政策。
          </n-text>

          <n-alert
            v-if="startError" type="error" title="無法開始排課" closable data-testid="as-start-error"
            @close="startError = ''"
          >
            {{ startError }}
          </n-alert>
          <n-alert v-if="blockingIssues.length" type="error" title="請先修正這些問題">
            <div v-for="i in blockingIssues" :key="i.code + i.subject_id" data-testid="as-blocking">
              {{ i.message }}
            </div>
          </n-alert>
        </n-space>
      </n-card>

      <!-- 進度 -->
      <n-card v-if="job" title="排課進度" size="small" data-testid="as-job">
        <n-space vertical>
          <n-space align="center">
            <n-tag :type="statusTagType" data-testid="as-status">{{ statusLabel }}</n-tag>
            <n-text v-if="queued">等待開始 · 上限 {{ job.max_seconds }} 秒</n-text>
            <n-text v-else>已耗時 {{ elapsedText }} / 上限 {{ job.max_seconds }} 秒</n-text>
            <n-text v-if="(running && !queued) || job.solutions" data-testid="as-solutions">
              已找到 {{ job.solutions }} 個解
            </n-text>
            <!-- 部分排課的目標值被「未排入」的高額懲罰灌爆(一節 = 10000),
                 拿給人看只會以為排壞了;真正該看的是未排幾節。 -->
            <n-text v-if="job.partial && !running">未排 {{ unplacedPeriods }} 節</n-text>
            <n-text v-else-if="job.objective !== null">目前目標值 {{ Math.round(job.objective) }}</n-text>
          </n-space>

          <n-text v-if="resumed && running" depth="3" data-testid="as-resumed">
            這是先前開始的排課(來源「{{ job.source_name }}」)。
            排課在伺服器上進行,離開這一頁或重新整理都不會中斷。
          </n-text>

          <!-- 排隊中說清楚在等什麼(v1.9.6),不要只寫「排隊中、不到 1 秒」 -->
          <n-alert
            v-if="queued && !job.worker_online" type="error" title="排課程式沒有在執行"
            data-testid="as-worker-offline"
          >
            這次排課不會開始。請在安裝資料夾開 PowerShell 執行 <code>docker compose ps</code>,
            確認 worker 那一行是「Up」;不是的話執行 <code>docker compose up -d</code> 重新啟動。
            仍然起不來,請用 <code>docker compose logs --tail=50 worker</code> 查看原因。
          </n-alert>
          <n-alert
            v-else-if="queueAhead.length" type="info" :bordered="false" data-testid="as-queue-ahead"
          >
            系統一次只跑一個自動排課,前面還有:
            <div v-for="(a, k) in queueAhead" :key="k">· {{ aheadText(a) }}</div>
            輪到這一次會自動開始,最晚約 {{ waitMinutes }} 分鐘。不想等的話,可以切到那個學期取消它。
          </n-alert>

          <n-progress
            type="line" :percentage="progressPercent"
            :status="job.status === 'failed' ? 'error'
              : job.status === 'cancelled' ? 'warning'
                : running ? 'default' : 'success'"
            :processing="running"
          />

          <n-space v-if="running && !explaining">
            <n-button
              type="primary" ghost :disabled="job.solutions === 0"
              data-testid="as-stop" @click="onStop"
            >
              提前結束(取目前最佳解)
            </n-button>
            <n-popconfirm @positive-click="onCancel">
              <template #trigger>
                <n-button type="error" ghost data-testid="as-cancel">取消排課</n-button>
              </template>
              取消後不會產生結果草稿,確定?
            </n-popconfirm>
          </n-space>

          <n-text v-if="explaining" depth="3" data-testid="as-explaining">
            排不出來。正在逐項試解,找出是哪幾件事湊在一起造成的……
          </n-text>

          <!-- 定位不出具體原因時(例如硬約束其實可解、只是軟約束最佳化太慢),仍要給一句人話 -->
          <n-alert
            v-if="job.status === 'failed' && !conflictCauses.length"
            type="error" data-testid="as-error"
          >
            {{ job.error }}
          </n-alert>

          <!-- 無解衝突定位:不只說「排不出來」,說是誰、差幾節、鬆開哪一個就好 -->
          <n-alert
            v-if="conflict && conflictCauses.length" type="error"
            :title="conflict.headline" data-testid="as-conflict"
          >
            <n-space vertical size="small">
              <div v-for="(c, k) in conflictCauses" :key="k" data-testid="as-cause">
                <n-tag size="small" :bordered="false" :type="c.relaxable ? 'warning' : 'error'">
                  {{ c.scope_name }}
                </n-tag>
                <n-text style="margin-left: 8px">{{ c.message }}</n-text>
                <div style="padding-left: 8px">
                  <n-text depth="3">建議:{{ c.suggestion }}</n-text>
                </div>
              </div>
              <n-text v-if="!conflict.complete" depth="3">{{ incompleteNote }}</n-text>
              <n-button
                v-if="conflict.relaxable_codes.length" type="primary" ghost size="small"
                data-testid="as-retry-partial" @click="onRetryPartial"
              >
                改用部分排課(放寬{{ conflict.relaxable_codes.map(codeName).join('、') }})
              </n-button>
            </n-space>
          </n-alert>

          <n-alert v-if="job.status === 'finished'" type="success" data-testid="as-done">
            已產生新草稿「{{ job.result_name }}」
            <n-button text type="primary" style="margin-left: 8px" @click="openResult">
              前往版本與發布
            </n-button>
          </n-alert>

          <!-- 未排清單:部分排課的另一半交付物 -->
          <n-alert
            v-if="unscheduled.length" type="warning" title="以下課務未能排入,請人工處理"
            data-testid="as-unscheduled"
          >
            <table class="data-table">
              <thead>
                <tr><th>科目</th><th>班級</th><th>未排節數</th><th>原因</th></tr>
              </thead>
              <tbody>
                <tr v-for="u in unscheduled" :key="u.assignment_ids.join('-')">
                  <td>{{ u.subject_name }}</td>
                  <td>{{ u.class_names.join('、') }}</td>
                  <td>{{ u.periods }} 節</td>
                  <!-- 完全排不下的課會說明原因;其餘是 solver 權衡後的取捨 -->
                  <td>{{ u.reason || '排課時權衡取捨' }}</td>
                </tr>
              </tbody>
            </table>
          </n-alert>

          <!-- 軟約束達成度 -->
          <table v-if="job.report" class="data-table" data-testid="as-report">
            <thead>
              <tr><th>軟約束</th><th>權重</th><th>達成</th><th>未達成明細</th></tr>
            </thead>
            <tbody>
              <tr v-for="i in job.report.items" :key="i.code">
                <td>{{ i.code }} {{ i.name }}</td>
                <td>{{ i.weight === 0 ? '關閉' : i.weight }}</td>
                <td>
                  {{ i.satisfied }} / {{ i.opportunities }}
                  <n-text :depth="3">({{ Math.round(i.rate * 100) }}%)</n-text>
                </td>
                <td>
                  <n-text v-if="!i.details.length" depth="3">—</n-text>
                  <div v-for="(d, k) in i.details.slice(0, 3)" v-else :key="k">{{ d }}</div>
                  <n-text v-if="i.details.length > 3" depth="3">
                    …等 {{ i.violations }} 項
                  </n-text>
                </td>
              </tr>
            </tbody>
          </table>
        </n-space>
      </n-card>
    </template>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td {
  border: 1px solid var(--n-border-color, #e0e0e0); padding: 6px 10px; text-align: left;
  vertical-align: top;
}
.data-table th { background: rgba(128, 128, 128, 0.08); font-weight: 600; }
</style>
