<script setup lang="ts">
// 手機/平板巡堂(v1.9.22):列出這一節的每一班,走到哪一班就點哪一班,點完就存。
// 不套側邊欄:手機畫面窄,整個寬度留給班級。一次載入整天,走廊收不到訊號時仍看得到課表。
import {
  NAlert, NButton, NDrawer, NDrawerContent, NEmpty, NInput, NSpin, NTag, useMessage,
} from 'naive-ui'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { ApiError } from '@/api/client'
import { deletePatrolRecord, getRound, savePatrolRecord } from '@/api/patrol'
import type { PatrolRecord, Round, RoundCell, RoundPeriod, RoundSection } from '@/api/patrol'
import { defaultSemester } from '@/api/semesters'
import { publishedSemesters } from '@/api/timetables'
import { cellKey, cellTitle, periodToShow, recordSummary } from './patrolText'

const REFRESH_MS = 180_000

const router = useRouter()
const message = useMessage()
const sid = ref<number | null>(null)
const day = ref('') // 空 = 今天(由系統決定,不看手機的時鐘)
const today = ref('')
const round = ref<Round | null>(null)
const loading = ref(true)
const error = ref('')
const stale = ref(false) // 更新失敗,畫面是之前載入的
const records = ref<Record<string, PatrolRecord>>({})
// 各節次表自己選的那一節。存過一筆也算選定:打鐘後不能自己跳到下一節,否則會記到別節去
const picked = ref<Record<string, number>>({})

let latest = 0
async function load(quiet = false) {
  if (sid.value === null) return
  const mine = ++latest
  if (!quiet) loading.value = true
  try {
    const r = await getRound(sid.value, day.value ? { date: day.value } : {})
    if (mine !== latest) return
    round.value = r
    if (!day.value) today.value = r.date
    records.value = Object.fromEntries(r.records.map((x) => [cellKey(x.period_no, x.target), x]))
    error.value = ''
    stale.value = false
  } catch (e) {
    if (mine !== latest) return
    // 走廊斷線時不清掉畫面;權限被收回就要說清楚
    if (round.value && (e as ApiError).status !== 403) stale.value = true
    else {
      round.value = null
      error.value = (e as ApiError).status === 403
        ? '學校目前沒有開放手機巡堂,或您不是巡堂人員;請洽教學組長。'
        : '連不上系統,請確認手機已連上學校的網路。'
    }
  } finally {
    if (mine === latest) loading.value = false
  }
}

function onDate(e: Event) {
  const v = (e.target as HTMLInputElement).value
  day.value = v === today.value ? '' : v
  picked.value = {}
  void load()
}

const shownPeriod = (s: RoundSection): RoundPeriod | null =>
  periodToShow(s, picked.value[s.table_name])
function pick(s: RoundSection, periodNo: number) {
  picked.value = { ...picked.value, [s.table_name]: periodNo }
}
const recordOf = (p: RoundPeriod, c: RoundCell): PatrolRecord | undefined =>
  records.value[cellKey(p.period_no, c.target)]
const doneCount = (p: RoundPeriod) => p.cells.filter((c) => recordOf(p, c)).length
const lessonCount = (p: RoundPeriod) => p.cells.filter((c) => c.subject).length
function statusText(s: RoundSection): string {
  const now = s.periods.find((p) => p.period_no === s.current)
  if (!now) return s.message
  return s.state === 'in_class' ? `現在是${now.name}` : `${s.now_label}中,下一節是${now.name}`
}

// ── 填一班 ──
const editing = ref<{ section: RoundSection; period: RoundPeriod; cell: RoundCell } | null>(null)
const teaching = ref<string[]>([])
const learning = ref<string[]>([])
const remark = ref('')
const saving = ref(false)
const saveError = ref('')
watch([teaching, learning, remark], () => { saveError.value = '' }) // 改過就不再顯示上次的錯誤
const current = computed(() => {
  const e = editing.value
  return e ? recordOf(e.period, e.cell) : undefined
})
// 選項改掉後,舊紀錄原本選的還是要列出來,才取消得掉
const withOld = (options: string[], old: string[] | undefined) =>
  [...new Set([...options, ...(old ?? [])])]
const teachingOptions = computed(() =>
  withOld(round.value?.teaching_options ?? [], current.value?.teaching))
const learningOptions = computed(() =>
  withOld(round.value?.learning_options ?? [], current.value?.learning))

function open(section: RoundSection, period: RoundPeriod, cell: RoundCell) {
  editing.value = { section, period, cell }
  const r = recordOf(period, cell)
  teaching.value = [...(r?.teaching ?? [])]
  learning.value = [...(r?.learning ?? [])]
  remark.value = r?.remark ?? ''
  saveError.value = ''
}
function close() {
  if (!saving.value) editing.value = null
}
function toggle(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item]
}

async function submit(action: () => Promise<PatrolRecord | null>, done: string) {
  const e = editing.value
  if (!e || saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    const r = await action()
    const key = cellKey(e.period.period_no, e.cell.target)
    const next = { ...records.value }
    if (r) next[key] = r
    else delete next[key]
    records.value = next
    latest += 1 // 存檔前送出的更新晚回來時不採用,免得把剛存的蓋掉
    pick(e.section, e.period.period_no)
    editing.value = null
    message.success(done)
  } catch (err) {
    saveError.value = (err as ApiError).status
      ? (err as ApiError).message
      : '沒有存到:連不上系統。請到收得到訊號的地方再按一次儲存。'
  } finally {
    saving.value = false
  }
}
function save() {
  const e = editing.value
  if (!e || sid.value === null || !round.value) return
  const [semesterId, date] = [sid.value, round.value.date]
  void submit(() => savePatrolRecord(semesterId, {
    date, period_no: e.period.period_no, target: e.cell.target,
    teaching: teaching.value, learning: learning.value, remark: remark.value,
  }), `${cellTitle(e.cell)} 已儲存`)
}
function remove() {
  const r = current.value
  if (!r) return
  void submit(async () => { await deletePatrolRecord(r.id); return null }, '已刪除這筆紀錄')
}

// 手機從待機回來、或放著一陣子:更新課表(可能剛排了代課)。正在填的時候不更新
function refresh() {
  if (document.visibilityState === 'visible' && !editing.value && sid.value !== null) void load(true)
}
let timer: ReturnType<typeof setInterval> | undefined
onMounted(async () => {
  document.addEventListener('visibilitychange', refresh)
  timer = setInterval(refresh, REFRESH_MS)
  try {
    const list = await publishedSemesters() // 一般老師讀不到完整的學期清單
    if (list.length) sid.value = defaultSemester(list).id
  } catch {
    error.value = '連不上系統,請確認手機已連上學校的網路。'
  }
  if (sid.value !== null) await load()
  loading.value = false
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', refresh)
  clearInterval(timer)
})
</script>

<template>
  <main class="round">
    <header class="bar">
      <h1>巡堂</h1>
      <input
        v-if="round" type="date" :value="round.date" :max="today || undefined"
        aria-label="巡堂日期" data-testid="pr-date" @change="onDate"
      >
      <span class="spacer" />
      <n-button size="small" data-testid="pr-records" @click="router.push({ name: 'patrol-records' })">
        紀錄
      </n-button>
      <n-button size="small" @click="router.push('/')">回系統</n-button>
    </header>

    <n-alert v-if="error" type="warning" :bordered="false" data-testid="pr-error">
      {{ error }}
      <div class="retry"><n-button size="small" @click="load()">重新載入</n-button></div>
    </n-alert>
    <n-alert v-if="stale" type="warning" :bordered="false" data-testid="pr-stale">
      目前連不上系統,畫面是 {{ round?.time }} 的課表。
    </n-alert>

    <n-spin :show="loading">
      <n-empty v-if="round?.message" :description="round.message" class="empty" data-testid="pr-message" />
      <template v-else-if="round">
        <p v-if="round.note" class="note">{{ round.note }}</p>
        <section v-for="s in round.sections" :key="s.table_name" data-testid="pr-section">
          <h2 v-if="s.table_name">{{ s.table_name }}</h2>
          <p v-if="statusText(s)" class="status" data-testid="pr-status">{{ statusText(s) }}</p>
          <div class="periods" role="group" aria-label="節次">
            <button
              v-for="p in s.periods" :key="p.period_no" type="button" class="chip"
              :class="{ on: shownPeriod(s)?.period_no === p.period_no }"
              :aria-pressed="shownPeriod(s)?.period_no === p.period_no"
              :data-testid="`pr-period-${p.period_no}`" @click="pick(s, p.period_no)"
            >
              {{ p.name }}<small v-if="p.period_no === s.current">{{ s.state === 'in_class' ? '現在' : '下一節' }}</small>
            </button>
          </div>
          <template v-for="p in [shownPeriod(s)]" :key="p?.period_no">
            <template v-if="p">
              <p class="count" data-testid="pr-count">
                {{ p.name }}<template v-if="p.start">({{ p.start }}–{{ p.end }})</template>:已巡
                {{ doneCount(p) }} / {{ lessonCount(p) }}
              </p>
              <div class="grid">
                <button
                  v-for="c in p.cells" :key="c.target" type="button" class="tile"
                  :class="{ done: recordOf(p, c), changed: c.note && !recordOf(p, c) }"
                  :disabled="!c.subject && !recordOf(p, c)"
                  :data-testid="`pr-${cellTitle(c)}`" @click="open(s, p, c)"
                >
                  <span class="klass">{{ c.name }}<span v-if="recordOf(p, c)" class="tick">✓ 已巡</span></span>
                  <template v-if="c.subject">
                    <span class="subject">{{ c.subject }}</span>
                    <span class="teacher">{{ c.teacher || '—' }}</span>
                    <span v-if="c.room" class="room">{{ c.room }}</span>
                    <n-tag v-if="c.note" size="small" type="warning" :bordered="false">{{ c.note }}</n-tag>
                  </template>
                  <span v-else class="room">沒有課</span>
                  <span v-if="recordOf(p, c)" class="summary">{{ recordSummary(recordOf(p, c)!) }}</span>
                </button>
              </div>
            </template>
          </template>
        </section>
      </template>
      <n-empty v-else-if="!loading && !error" description="還沒有發布課表" class="empty" />
    </n-spin>

    <n-drawer
      :show="!!editing" placement="bottom" height="auto" :mask-closable="!saving"
      @update:show="(v: boolean) => { if (!v) close() }"
    >
      <n-drawer-content v-if="editing" closable class="patrol-form" data-testid="pr-form">
        <template #header>{{ editing.period.name }} {{ cellTitle(editing.cell) }}</template>
        <!-- 已經存過的紀錄:列出當時的科目與老師 -->
        <p class="who">
          {{ (current ?? editing.cell).subject }} {{ (current ?? editing.cell).teacher }}
          {{ (current ?? editing.cell).room }}
          <n-tag v-if="(current ?? editing.cell).note" size="small" type="warning" :bordered="false">
            {{ (current ?? editing.cell).note }}
          </n-tag>
        </p>
        <div class="field" role="group" aria-label="授課情形">
          <div class="label">授課情形(可複選)</div>
          <button
            v-for="o in teachingOptions" :key="o" type="button" class="option"
            :class="{ on: teaching.includes(o) }" :aria-pressed="teaching.includes(o)"
            @click="teaching = toggle(teaching, o)"
          >
            {{ o }}
          </button>
        </div>
        <div class="field" role="group" aria-label="學生學習">
          <div class="label">學生學習(可複選)</div>
          <button
            v-for="o in learningOptions" :key="o" type="button" class="option"
            :class="{ on: learning.includes(o) }" :aria-pressed="learning.includes(o)"
            @click="learning = toggle(learning, o)"
          >
            {{ o }}
          </button>
        </div>
        <n-input
          v-model:value="remark" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" :maxlength="200"
          placeholder="備註(選填)" :input-props="{ 'aria-label': '備註' }" data-testid="pr-remark"
        />
        <n-alert v-if="saveError" type="error" :bordered="false" class="save-error" data-testid="pr-save-error">
          {{ saveError }}
        </n-alert>
        <div class="actions">
          <n-button v-if="current" :disabled="saving" data-testid="pr-delete" @click="remove">刪除這筆</n-button>
          <span class="spacer" />
          <n-button type="primary" size="large" :loading="saving" data-testid="pr-save" @click="save">儲存</n-button>
        </div>
      </n-drawer-content>
    </n-drawer>
  </main>
</template>

<style scoped>
.round { max-width: 1000px; margin: 0 auto; padding: 0 12px 32px; }
.bar {
  position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 8px;
  padding: 10px 0; background: #fff; border-bottom: 1px solid #e5e5e5; margin-bottom: 10px;
}
.bar h1 { margin: 0; font-size: 19px; white-space: nowrap; }
.bar input { font: inherit; font-size: 16px; padding: 3px 4px; border: 1px solid #ccc; border-radius: 4px; min-width: 0; }
.spacer { flex: 1; }
.retry { margin-top: 8px; }
.empty { margin-top: 48px; }
h2 { font-size: 16px; margin: 16px 0 6px; }
.note, .status { margin: 6px 0; color: #555; }
.periods { display: flex; gap: 6px; overflow-x: auto; padding: 4px 0 8px; }
.chip, .tile, .option { font: inherit; color: inherit; cursor: pointer; }
.chip {
  flex: none; min-height: 44px; padding: 4px 12px; border: 1px solid #ccc; border-radius: 22px; background: #fff;
}
.chip small { display: block; font-size: 11px; line-height: 1.1; }
.chip.on { background: #18794e; border-color: #18794e; color: #fff; }
.count { margin: 4px 0 8px; font-weight: 600; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); gap: 8px; }
.tile {
  display: flex; flex-direction: column; align-items: flex-start; gap: 1px; text-align: left;
  min-height: 84px; min-width: 0; padding: 8px 10px; overflow-wrap: anywhere;
  border: 1px solid #ccc; border-radius: 8px; background: #fff;
}
.tile:disabled { background: #f6f6f6; cursor: default; }
.tile.changed { border-color: #f0a020; background: #fffaf0; }
.tile.done { border: 2px solid #18794e; background: #f0faf4; padding: 7px 9px; }
.klass { font-weight: 700; font-size: 16px; }
.tick { margin-left: 6px; font-size: 12px; color: #18794e; }
.subject { font-size: 15px; }
.teacher { font-size: 13px; color: #555; }
.room { font-size: 12px; color: #666; }
.summary { margin-top: 3px; font-size: 12px; color: #18794e; }
.who { margin: 0 0 12px; font-size: 16px; }
.field { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.label { flex-basis: 100%; font-size: 14px; color: #555; }
.option {
  min-height: 46px; padding: 6px 16px; border: 1px solid #aaa; border-radius: 8px; background: #fff; font-size: 16px;
}
.option.on { background: #18794e; border-color: #18794e; color: #fff; }
.save-error { margin-top: 10px; }
.actions { display: flex; align-items: center; margin-top: 14px; }
</style>

<!-- 抽屜畫在 body 底下,不能用 scoped。元件預設內容是絕對定位,高度設 auto 時會縮成只剩標題 -->
<style>
.patrol-form.n-drawer-content .n-drawer-body { flex: 0 1 auto; max-height: 76vh; overflow-y: auto; }
.patrol-form.n-drawer-content .n-drawer-body-content-wrapper { position: static; }
</style>
