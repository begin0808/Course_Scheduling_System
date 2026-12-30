<script setup lang="ts">
import {
  NButton, NCard, NCheckbox, NDatePicker, NDivider, NEmpty, NInput, NInputNumber, NModal,
  NPopconfirm, NSelect, NSpace, NSwitch, NTag, NText, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { ApiError } from '@/api/client'
import {
  STATUS_LABELS, TERM_OPTIONS, copySemester, createPeriodTable, createSemester, deletePeriodTable,
  deleteSemester, isTutoringTerm, listSemesters, listTemplates, updatePeriodTable, updateSemester,
} from '@/api/semesters'
import type { CopyOptions, SemesterListItem, Semester, Template } from '@/api/semesters'
import { getSemester } from '@/api/semesters'
import { listTimetables } from '@/api/timetables'

const message = useMessage()
const router = useRouter()

const semesters = ref<Semester[]>([])
const templates = ref<Template[]>([])
const loading = ref(false)

// 建立學期表單。起訖日期是請假展開、今日看板、調代課判定的依據——少了它請假會被擋,
// 而先前畫面上沒有任何地方填得了(使用者回報 #15)
const emptyForm = () => ({
  academic_year: 115, term: 1, template_key: null as string | null,
  start_date: null as string | null, end_date: null as string | null,
})
const form = ref(emptyForm())
const templateOptions = computed(() => [
  { label: '空白(不帶入節次表)', value: '' },
  ...templates.value.map((t) => ({ label: `${t.name}(${t.minutes_per_period} 分/節)`, value: t.key })),
])
const termOptions = TERM_OPTIONS

async function reload() {
  loading.value = true
  try {
    const items = await listSemesters()
    // 逐一取回含節次表的完整資料
    semesters.value = await Promise.all(items.map((s: SemesterListItem) => getSemester(s.id)))
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  templates.value = await listTemplates()
  await reload()
})

async function onCreateSemester() {
  if (!form.value.start_date || !form.value.end_date) {
    message.warning('請填學期起訖日期(請假與調代課需要)')
    return
  }
  try {
    await createSemester({
      academic_year: form.value.academic_year,
      term: form.value.term,
      template_key: form.value.template_key || null,
      start_date: form.value.start_date,
      end_date: form.value.end_date,
    })
    message.success('學期已建立')
    form.value = emptyForm()
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '建立失敗')
  }
}

// 編輯學期:已經建好、但沒有起訖日期的學期靠這裡補(先前只能重建或改資料庫)
const showEdit = ref(false)
const editing = ref<Semester | null>(null)
const editForm = ref({ start_date: null as string | null, end_date: null as string | null })

function openEdit(sem: Semester) {
  editing.value = sem
  editForm.value = { start_date: sem.start_date, end_date: sem.end_date }
  showEdit.value = true
}

async function onSaveEdit() {
  if (!editing.value) return
  if (!editForm.value.start_date || !editForm.value.end_date) {
    message.warning('請填學期起訖日期')
    return
  }
  try {
    await updateSemester(editing.value.id, {
      start_date: editForm.value.start_date,
      end_date: editForm.value.end_date,
    })
    message.success('學期已更新')
    showEdit.value = false
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '更新失敗')
  }
}

async function onDeleteSemester(id: number) {
  await deleteSemester(id)
  message.success('學期已刪除')
  await reload()
}

// 新增節次表 modal
const showAddTable = ref(false)
const addTableTarget = ref<number | null>(null)
// 內容從哪來:`copy:<id>` 複製這學期的某套節次表(v1.9.3)、`tpl:<key>` 學制範本、'' 空白
const addTableForm = ref({ name: '', source: '', is_default: false })
const addTableSourceOptions = computed(() => {
  const sem = semesters.value.find((s) => s.id === addTableTarget.value)
  return [
    ...(sem?.period_tables ?? []).map((t) => ({
      label: `複製「${t.name}」(名稱、時間照抄,再改要不同的格子)`, value: `copy:${t.id}`,
    })),
    ...templates.value.map((t) => ({
      label: `學制範本:${t.name}(${t.minutes_per_period} 分/節)`, value: `tpl:${t.key}`,
    })),
    { label: '空白', value: '' },
  ]
})

function openAddTable(semesterId: number) {
  addTableTarget.value = semesterId
  // 預設複製學期預設那一套:另開一套多半只是某幾個年級有幾節不排課,其餘作息相同
  const sem = semesters.value.find((s) => s.id === semesterId)
  const base = sem?.period_tables.find((t) => t.is_default) ?? sem?.period_tables[0]
  addTableForm.value = { name: '', source: base ? `copy:${base.id}` : '', is_default: false }
  showAddTable.value = true
}

async function onAddTable() {
  addTableForm.value.name = addTableForm.value.name.trim()
  if (!addTableForm.value.name) {
    message.warning('請輸入節次表名稱')
    return
  }
  try {
    const [kind, ref_] = addTableForm.value.source.split(':')
    await createPeriodTable(addTableTarget.value!, {
      name: addTableForm.value.name,
      template_key: kind === 'tpl' ? ref_ : null,
      copy_from_id: kind === 'copy' ? Number(ref_) : null,
      is_default: addTableForm.value.is_default,
    })
    showAddTable.value = false
    message.success('節次表已新增')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '新增失敗')
  }
}

// 節次表名稱的建議(v1.9.15):先前名稱欄是下拉選單,看起來只能從這幾個挑;
// 改成一般輸入框,建議列在下面點一下就填入
const TABLE_NAME_SUGGESTIONS = ['低年級節次表', '中年級節次表', '高年級節次表', '國中部節次表', '高中部節次表']

// 節次表改名(v1.9.15)
const showRename = ref(false)
const renameTarget = ref<{ id: number; name: string } | null>(null)
const renameValue = ref('')
function openRename(table: { id: number; name: string }) {
  renameTarget.value = table
  renameValue.value = table.name
  showRename.value = true
}
async function onRename() {
  const name = renameValue.value.trim()
  if (!name) {
    message.warning('請輸入節次表名稱')
    return
  }
  try {
    await updatePeriodTable(renameTarget.value!.id, { name })
    showRename.value = false
    message.success('已改名')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '改名失敗')
  }
}

async function onDeleteTable(id: number) {
  await deletePeriodTable(id)
  message.success('節次表已刪除')
  await reload()
}

function editTable(id: number) {
  router.push({ name: 'period-table-editor', params: { id } })
}

// 複製到新學期
const showCopy = ref(false)
const copySource = ref<Semester | null>(null)

/** 來源日期往後推幾個月,作為新學期的預設值(使用者仍須依實際校曆確認)。 */
function monthsLater(day: string | null, months: number): string | null {
  if (!day) return null
  const d = new Date(day)
  d.setMonth(d.getMonth() + months)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

const emptyCopyForm = (): CopyOptions => ({
  academic_year: 115, term: 1,
  start_date: null, end_date: null,
  period_tables: true, subjects: true, teachers: true, rooms: true, classes: true,
  grade_promotion: true, constraint_config: true,
  // 只有年級不進位時才會送出(見 canCopySchedule);關掉進位就是同一批班級位置,多半要連配課一起帶
  assignments: true, timetable: true,
})
const copyForm = ref<CopyOptions>(emptyCopyForm())
// 來源學期有沒有已發布的課表(複製課表用的是已發布那份)
const sourcePublished = ref(false)

// 起訖日不可沿用來源(那是上學期的日期);帶個起點讓組長改,而不是從零填。
// 換到另一個學期別往後推半年;同一個學期別換學年(整學年建成一個學期的學校)往後推一年,
// 不然預填的日期會落在來源學期裡
let autoDates: { start: string | null; end: string | null } = { start: null, end: null }
function fillDates() {
  const src = copySource.value
  const f = copyForm.value
  if (!src) return
  const months = f.term === src.term ? 12 * Math.max(1, f.academic_year - src.academic_year) : 6
  autoDates = { start: monthsLater(src.start_date, months), end: monthsLater(src.end_date, months) }
  f.start_date = autoDates.start
  f.end_date = autoDates.end
}

async function openCopy(sem: Semester) {
  copySource.value = sem
  // 第 1 學期多半是要開同學年的第 2 學期(v1.9.4):同一批班級,年級不進位,連配課與課表一起帶。
  // 以前一律預設成下一學年、年級進位,組長沒改就會整批班級升一級、畢業班不見
  const nextTerm = sem.term === 1
  copyForm.value = {
    ...emptyCopyForm(),
    academic_year: nextTerm ? sem.academic_year : sem.academic_year + 1,
    term: nextTerm ? 2 : sem.term,
    grade_promotion: !nextTerm,
  }
  fillDates()
  sourcePublished.value = false
  showCopy.value = true
  try {
    sourcePublished.value = (await listTimetables(sem.id)).some((t) => t.status === 'published')
  } catch {
    sourcePublished.value = false
  }
}

// 年級進位跟著目標學年度走(v1.9.5,組長回報:舊版預設 116-1,自己改成 115-2 時開關沒跟著關,
// 整批班級升一級):同一學年度關掉、往後的學年度打開;組長仍可以自己切換。寒暑假輔導另有規則
watch(() => copyForm.value.academic_year, (year) => {
  const src = copySource.value
  if (!src || year == null || isTutoringTerm(copyForm.value.term)) return
  copyForm.value.grade_promotion = year > src.academic_year
})

// 改了學年度或學期別,預填的起訖日跟著換;組長自己改過日期就不動
watch(() => [copyForm.value.academic_year, copyForm.value.term], () => {
  const f = copyForm.value
  if (!copySource.value || f.academic_year == null || isTutoringTerm(f.term)) return
  if (f.start_date === autoDates.start && f.end_date === autoDates.end) fillDates()
})

// 一般學期之間、年級不進位,而且班級、科目、教師都有複製時,才能連配課與課表一起帶
// (班級升了一級,配課就不是那個年級的課了)。v1.9.17 起換學年也可以:班級當成固定的位置,
// 今年一年級的配課給明年的一年級用
const regularTerms = computed(() =>
  !!copySource.value && !isTutoringTerm(copySource.value.term) && !isTutoringTerm(copyForm.value.term))
const crossYear = computed(() =>
  !!copySource.value && copyForm.value.academic_year !== copySource.value.academic_year)
const canCopySchedule = computed(() => {
  const f = copyForm.value
  return regularTerms.value && !f.grade_promotion && f.classes && f.subjects && f.teachers
})
const canCopyTimetable = computed(() =>
  canCopySchedule.value && copyForm.value.assignments && copyForm.value.period_tables
  && sourcePublished.value)

// 複製成寒暑假輔導(v1.4.22):通常是同一批學生 → 同一學年度、年級不進位(暑輔若是新學年的
// 班級再自己打開);往後推半年的日期對輔導沒有意義,清空讓組長照校曆填
watch(() => copyForm.value.term, (term, old) => {
  if (!isTutoringTerm(term) || isTutoringTerm(old) || !copySource.value) return
  copyForm.value.academic_year = copySource.value.academic_year
  copyForm.value.grade_promotion = false
  copyForm.value.start_date = null
  copyForm.value.end_date = null
})

async function onCopy() {
  if (!copySource.value) return
  try {
    await copySemester(copySource.value.id, {
      ...copyForm.value,
      assignments: canCopySchedule.value && copyForm.value.assignments,
      timetable: canCopyTimetable.value && copyForm.value.timetable,
    })
    showCopy.value = false
    message.success('已複製到新學期')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '複製失敗')
  }
}

const statusType: Record<string, 'default' | 'success' | 'warning'> = {
  preparing: 'warning',
  active: 'success',
  archived: 'default',
}
</script>

<template>
  <div>
    <n-space vertical size="large">
      <h1 style="margin: 0">學期與節次表</h1>

      <n-card title="建立學期">
        <n-space align="center" :wrap="true">
          <n-text>學年度</n-text>
          <n-input-number v-model:value="form.academic_year" :min="100" :max="200" style="width: 120px" />
          <n-select
            v-model:value="form.term" :options="termOptions" style="width: 130px"
            data-testid="sem-term"
          />
          <n-text>學制範本</n-text>
          <n-select
            v-model:value="form.template_key"
            :options="templateOptions"
            placeholder="選擇學制範本"
            style="width: 220px"
          />
          <n-text>起訖日期</n-text>
          <n-date-picker
            v-model:formatted-value="form.start_date" value-format="yyyy-MM-dd"
            type="date" placeholder="開學日" style="width: 150px" data-testid="sem-start"
          />
          <n-text>~</n-text>
          <n-date-picker
            v-model:formatted-value="form.end_date" value-format="yyyy-MM-dd"
            type="date" placeholder="結業日" style="width: 150px" data-testid="sem-end"
          />
          <n-button type="primary" data-testid="sem-create" @click="onCreateSemester">建立</n-button>
        </n-space>
        <n-text depth="3" style="font-size: 13px">
          起訖日期依貴校校曆填寫;請假展開節次、今日看板與調代課都以它為準。
        </n-text>
        <n-text v-if="isTutoringTerm(form.term)" depth="3" style="font-size: 13px; display: block" data-testid="sem-tutoring-hint">
          寒暑假輔導:日期不能和其他學期重疊;配課不比基本鐘點、不算超鐘點(上幾節就是幾節)。
          通常用下方學期的「複製到新學期」比較快(老師、班級一起帶過來),再改節次表、刪掉沒有輔導的班級。
        </n-text>
      </n-card>

      <n-empty v-if="!loading && semesters.length === 0" description="尚未建立任何學期" />

      <n-card v-for="sem in semesters" :key="sem.id">
        <n-space justify="space-between" align="center">
          <n-space align="center">
            <strong>{{ sem.label }}</strong>
            <n-tag :type="statusType[sem.status]" size="small">{{ STATUS_LABELS[sem.status] }}</n-tag>
            <n-text v-if="sem.start_date && sem.end_date" depth="3" data-testid="sem-range">
              {{ sem.start_date }} ~ {{ sem.end_date }}
            </n-text>
            <n-tag v-else type="warning" size="small" data-testid="sem-no-range">
              尚未設定起訖日期(無法登記請假)
            </n-tag>
          </n-space>
          <n-space>
            <n-button size="tiny" data-testid="sem-edit" @click="openEdit(sem)">編輯學期</n-button>
            <n-button size="tiny" data-testid="copy-semester" @click="openCopy(sem)">
              複製到新學期
            </n-button>
            <n-popconfirm @positive-click="onDeleteSemester(sem.id)">
              <template #trigger>
                <n-button size="tiny" type="error" ghost>刪除學期</n-button>
              </template>
              確定刪除此學期?其節次表將一併移除。
            </n-popconfirm>
          </n-space>
        </n-space>

        <n-divider style="margin: 12px 0" />

        <n-space vertical size="small">
          <n-space
            v-for="table in sem.period_tables"
            :key="table.id"
            align="center"
            justify="space-between"
          >
            <n-space align="center">
              <n-text>{{ table.name }}</n-text>
              <n-tag v-if="table.is_default" type="success" size="tiny">預設</n-tag>
              <n-text depth="3">共 {{ table.periods.length }} 格</n-text>
            </n-space>
            <n-space>
              <n-button size="tiny" @click="editTable(table.id)">編輯節次表</n-button>
              <n-button size="tiny" :data-testid="`pt-rename-${table.name}`" @click="openRename(table)">
                改名
              </n-button>
              <n-popconfirm @positive-click="onDeleteTable(table.id)">
                <template #trigger>
                  <n-button size="tiny" type="error" ghost>刪除</n-button>
                </template>
                確定刪除此節次表?
              </n-popconfirm>
            </n-space>
          </n-space>
          <n-button size="small" dashed @click="openAddTable(sem.id)">+ 新增節次表</n-button>
        </n-space>
      </n-card>
    </n-space>

    <!-- 視窗放在排版容器外面:n-space 會把每個子節點包一層沒有 key 的 div,
         學期卡片數量一變(載入完成、新增、刪除)視窗就跟著換位置重掛,
         正式建置下會變成關不掉(X、Esc、點視窗外都沒反應)。 -->
    <n-modal
      v-model:show="showEdit" preset="card" style="max-width: 420px"
      :title="`編輯學期:${editing?.label ?? ''}`"
    >
      <n-space vertical size="small">
        <n-text>學期起訖日期</n-text>
        <n-space align="center">
          <n-date-picker
            v-model:formatted-value="editForm.start_date" value-format="yyyy-MM-dd"
            type="date" placeholder="開學日" style="width: 150px" data-testid="sem-edit-start"
          />
          <n-text>~</n-text>
          <n-date-picker
            v-model:formatted-value="editForm.end_date" value-format="yyyy-MM-dd"
            type="date" placeholder="結業日" style="width: 150px" data-testid="sem-edit-end"
          />
        </n-space>
        <n-text depth="3" style="font-size: 13px">
          請假只能登記在這個範圍內;改動不影響已排好的課表。
        </n-text>
        <n-button type="primary" data-testid="sem-edit-save" @click="onSaveEdit">儲存</n-button>
      </n-space>
    </n-modal>

    <n-modal
      v-model:show="showAddTable"
      preset="card"
      title="新增節次表"
      style="max-width: 440px"
    >
      <n-space vertical>
        <n-text>名稱</n-text>
        <n-input
          v-model:value="addTableForm.name" :maxlength="64"
          placeholder="自己取名,例如:音樂班節次表" data-testid="pt-add-name"
        />
        <n-space size="small">
          <n-text depth="3" style="font-size: 12px">常用:</n-text>
          <n-button
            v-for="n in TABLE_NAME_SUGGESTIONS" :key="n" size="tiny" quaternary
            @click="addTableForm.name = n"
          >
            {{ n }}
          </n-button>
        </n-space>
        <n-text>內容</n-text>
        <n-select
          v-model:value="addTableForm.source"
          :options="addTableSourceOptions"
          data-testid="pt-add-source"
        />
        <n-text depth="3" style="font-size: 12px">
          某些年級有幾節不排課:複製目前的節次表,把那幾格改成「固定用途」,
          再到「班級」把這些班的節次表指過來。
        </n-text>
        <n-button type="primary" data-testid="pt-add-create" @click="onAddTable">建立</n-button>
      </n-space>
    </n-modal>

    <n-modal
      v-model:show="showRename" preset="card" title="節次表改名" style="max-width: 380px"
    >
      <n-space vertical>
        <n-input
          v-model:value="renameValue" :maxlength="64" data-testid="pt-rename-input"
          @keyup.enter="onRename"
        />
        <n-button type="primary" data-testid="pt-rename-save" @click="onRename">儲存</n-button>
      </n-space>
    </n-modal>

    <n-modal
      v-model:show="showCopy"
      preset="card"
      :title="`複製「${copySource?.label}」到新學期`"
      style="max-width: 460px"
    >
      <n-space vertical>
        <n-space align="center">
          <n-text>目標學年度</n-text>
          <n-input-number v-model:value="copyForm.academic_year" :min="100" :max="200" style="width: 120px" />
          <n-select
            v-model:value="copyForm.term" :options="termOptions" style="width: 130px"
            data-testid="copy-term"
          />
        </n-space>
        <!-- 起訖日必填:請假展開、今日看板、代課的「已上過」判定都吃它,漏填不會報錯但整個算錯 -->
        <n-space align="center">
          <n-text>學期起訖</n-text>
          <n-date-picker
            v-model:formatted-value="copyForm.start_date" value-format="yyyy-MM-dd"
            type="date" data-testid="copy-start" style="width: 150px"
          />
          <n-text>~</n-text>
          <n-date-picker
            v-model:formatted-value="copyForm.end_date" value-format="yyyy-MM-dd"
            type="date" data-testid="copy-end" style="width: 150px"
          />
        </n-space>
        <n-text depth="3" style="font-size: 12px">
          已依來源學期的日期往後推算帶入預設值,請確認實際校曆後修改。
        </n-text>
        <n-text v-if="isTutoringTerm(copyForm.term)" depth="3" style="font-size: 12px" data-testid="copy-tutoring-hint">
          寒暑假輔導:日期不能和其他學期重疊。建好後到節次表改成輔導的作息(每天幾節由學校決定),
          刪掉沒有輔導的班級;併班上課就另外新增班級(例如「三年級輔導 A 班」)。
        </n-text>
        <n-text strong>複製項目</n-text>
        <n-space>
          <n-checkbox v-model:checked="copyForm.period_tables">節次表</n-checkbox>
          <n-checkbox v-model:checked="copyForm.subjects">科目</n-checkbox>
          <n-checkbox v-model:checked="copyForm.teachers">教師</n-checkbox>
          <n-checkbox v-model:checked="copyForm.rooms">場地</n-checkbox>
          <n-checkbox v-model:checked="copyForm.classes">班級</n-checkbox>
          <n-checkbox v-model:checked="copyForm.constraint_config" data-testid="copy-config">
            排課偏好設定
          </n-checkbox>
        </n-space>
        <n-space align="center">
          <n-switch v-model:value="copyForm.grade_promotion" data-testid="copy-promotion" />
          <n-text>班級年級自動進位(畢業年級不複製)</n-text>
        </n-space>
        <n-text
          v-if="regularTerms && copyForm.grade_promotion" depth="3" style="font-size: 12px"
          data-testid="copy-promotion-hint"
        >
          要連配課(含跑班群組)和課表一起複製,請關掉年級進位:班級維持原本的年級,今年一年級的配課給明年的一年級用。
        </n-text>
        <template v-if="canCopySchedule">
          <n-text strong>配課與課表</n-text>
          <n-space>
            <n-checkbox v-model:checked="copyForm.assignments" data-testid="copy-assignments">
              配課(含跑班群組、單雙週組、連堂)
            </n-checkbox>
            <!-- 不能複製時顯示沒打勾,免得看起來像會一起帶過去 -->
            <n-checkbox
              :checked="canCopyTimetable && copyForm.timetable" :disabled="!canCopyTimetable"
              data-testid="copy-timetable" @update:checked="(v: boolean) => (copyForm.timetable = v)"
            >
              課表
            </n-checkbox>
          </n-space>
          <n-text depth="3" style="font-size: 12px" data-testid="copy-schedule-hint">
            <template v-if="!sourcePublished">
              這個學期還沒有發布課表,只能複製配課。
            </template>
            <template v-else>
              課表會把已發布的課表複製成一份草稿「{{ crossYear ? `${copySource?.academic_year}學年度` : '' }}第{{ copySource?.term }}學期課表」。
              先到「配課管理」改好新學期有變動的課,再到排課工作台調整,檢查後發布。
            </template>
            <template v-if="crossYear">班級的導師、學生人數照抄,記得到「班級」更新。</template>
            請假、代課、調課等紀錄不會複製。
          </n-text>
        </template>
        <n-button
          type="primary" data-testid="copy-confirm"
          :disabled="!copyForm.start_date || !copyForm.end_date" @click="onCopy"
        >
          建立新學期
        </n-button>
      </n-space>
    </n-modal>
  </div>
</template>
