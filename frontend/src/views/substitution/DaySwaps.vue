<script setup lang="ts">
// 上課日對調(v1.7.10,組長:「這禮拜三的課務和星期五的課務全天對調或是半天對調,有辦法這樣調整嗎?」)
import {
  NAlert, NButton, NCheckbox, NCheckboxGroup, NDatePicker, NEmpty, NInput, NModal,
  NPopconfirm, NRadio, NRadioGroup, NSelect, NSpace, NText, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import { listClassUnits } from '@/api/basedata'
import type { ClassUnit } from '@/api/basedata'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import {
  checkDaySwap, createDaySwap, deleteDaySwap, listDaySwaps, updateDaySwap,
} from '@/api/daySwaps'
import type { DayPart, DaySwap, DaySwapCheck, DaySwapIn } from '@/api/daySwaps'
import DaySwapCheckList from './DaySwapCheckList.vue'
import { gradeGroups } from './suspensionText'

const message = useMessage()
const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const items = ref<DaySwap[]>([])
const classes = ref<ClassUnit[]>([])

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const groups = computed(() => gradeGroups(classes.value))

function toISODate(ts: number): string {
  const d = new Date(ts)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function parseISODate(iso: string): number {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).getTime()
}
function todayTs(): number {
  const d = new Date()
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

async function reload() {
  if (sid.value === null) return
  items.value = await listDaySwaps(sid.value)
}

async function onSemesterChange(id: number) {
  sid.value = id
  ;[classes.value] = await Promise.all([listClassUnits(id), reload()])
}

onMounted(async () => {
  semesters.value = await listSemesters()
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

// ── 新增/編輯 ──
const show = ref(false)
const editingId = ref<number | null>(null)
const dateA = ref<number | null>(null)
const dateB = ref<number | null>(null)
const part = ref<DayPart>('all_day')
const target = ref<'school' | 'classes'>('school')
const classIds = ref<number[]>([])
const reason = ref('')
const checked = ref<DaySwapCheck | null>(null)
const checking = ref(false)

// 存檔後的提醒
const result = ref<DaySwapCheck | null>(null)
const showResult = ref(false)

function openCreate() {
  editingId.value = null
  dateA.value = null
  dateB.value = null
  part.value = 'all_day'
  target.value = 'school'
  classIds.value = []
  reason.value = ''
  checked.value = null
  show.value = true
}

function openEdit(s: DaySwap) {
  editingId.value = s.id
  dateA.value = parseISODate(s.date_a)
  dateB.value = parseISODate(s.date_b)
  part.value = s.part
  target.value = s.whole_school ? 'school' : 'classes'
  classIds.value = [...s.class_ids]
  reason.value = s.reason
  checked.value = null
  show.value = true
}

function gradeState(ids: number[]): 'all' | 'some' | 'none' {
  const picked = ids.filter((id) => classIds.value.includes(id)).length
  if (picked === 0) return 'none'
  return picked === ids.length ? 'all' : 'some'
}

function toggleGrade(ids: number[]) {
  if (gradeState(ids) === 'all') {
    classIds.value = classIds.value.filter((id) => !ids.includes(id))
  } else {
    classIds.value = [...new Set([...classIds.value, ...ids])]
  }
  checked.value = null
}

function body(): DaySwapIn | null {
  if (dateA.value === null || dateB.value === null) {
    message.warning('請選要對調的兩個日期')
    return null
  }
  if (target.value === 'classes' && !classIds.value.length) {
    message.warning('請勾選對調的年級或班級')
    return null
  }
  return {
    date_a: toISODate(dateA.value),
    date_b: toISODate(dateB.value),
    part: part.value,
    whole_school: target.value === 'school',
    class_ids: target.value === 'school' ? [] : classIds.value,
    reason: reason.value.trim(),
  }
}

async function runCheck() {
  const b = body()
  if (!b || sid.value === null) return
  checking.value = true
  try {
    checked.value = await checkDaySwap(sid.value, b, editingId.value)
  } catch (e) {
    message.error((e as ApiError).detail || '檢查失敗')
  } finally {
    checking.value = false
  }
}

async function save() {
  const b = body()
  if (!b || sid.value === null) return
  try {
    const saved = editingId.value
      ? await updateDaySwap(editingId.value, b)
      : await createDaySwap(sid.value, b)
    show.value = false
    message.success('已儲存')
    await reload()
    if (saved.problems.length || saved.conflicts.length) {
      result.value = saved
      showResult.value = true
    }
  } catch (e) {
    message.error((e as ApiError).detail || '儲存失敗')
  }
}

async function remove(s: DaySwap) {
  try {
    await deleteDaySwap(s.id)
    message.success('已刪除')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '刪除失敗')
  }
}
</script>

<template>
  <!-- 視窗放在 n-space 外面(見調代課處理頁的說明) -->
  <div>
    <n-space vertical size="large">
      <n-space align="center">
        <h2 style="margin: 0">上課日對調</h2>
        <n-select
          :value="sid" :options="semesterOptions" style="width: 220px"
          placeholder="選擇學期" @update:value="onSemesterChange"
        />
        <n-button v-if="sid" type="primary" data-testid="dswap-new" @click="openCreate">新增對調</n-button>
      </n-space>

      <n-alert type="info" :show-icon="false">
        學校有活動時,把兩天的課整天、上午或下午對調(例如這週三和週五對調):全校,或只有某幾個年級、班級。
        對調之後,請假列出的節次、代課推薦、調課、巡堂表、週課表、教師週總表、即時概況都照換過的課。
        第五節換第五節的課;上午、下午以中午 12 點為界。
        只要一邊換(例如週五的課移到週三上、週五放假),設好對調後再把週五設成「停課日」。
      </n-alert>

      <n-empty v-if="!sid" description="請先建立學期" />
      <table v-else class="data-table" data-testid="dswap-table">
        <thead>
          <tr><th>對調</th><th>對象</th><th>說明</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="s in items" :key="s.id" data-testid="dswap-row">
            <td>{{ s.text }}</td>
            <td>{{ s.target_text }}</td>
            <td>{{ s.reason || '—' }}</td>
            <td>
              <n-space>
                <n-button size="tiny" @click="openEdit(s)">編輯</n-button>
                <n-popconfirm @positive-click="remove(s)">
                  <template #trigger><n-button size="tiny" type="error" ghost>刪除</n-button></template>
                  確定刪除這筆對調?兩天會回到原本的課表。
                </n-popconfirm>
              </n-space>
            </td>
          </tr>
          <tr v-if="items.length === 0"><td colspan="4"><n-text depth="3">尚未設定對調</n-text></td></tr>
        </tbody>
      </table>
    </n-space>

    <n-modal
      v-model:show="show" preset="card" :title="editingId ? '編輯對調' : '新增對調'"
      style="max-width: 600px" data-testid="dswap-modal"
    >
      <n-space vertical>
        <n-text strong>哪兩天對調</n-text>
        <n-space align="center">
          <n-date-picker
            v-model:value="dateA" type="date" :default-value="todayTs()" style="width: 170px"
            data-testid="dswap-a" @update:value="checked = null"
          />
          <span>與</span>
          <n-date-picker
            v-model:value="dateB" type="date" :default-value="todayTs()" style="width: 170px"
            data-testid="dswap-b" @update:value="checked = null"
          />
        </n-space>

        <n-text strong>範圍</n-text>
        <n-radio-group v-model:value="part" @update:value="checked = null">
          <n-radio value="all_day" data-testid="dswap-all-day">整天</n-radio>
          <n-radio value="morning" data-testid="dswap-morning">上午</n-radio>
          <n-radio value="afternoon" data-testid="dswap-afternoon">下午</n-radio>
        </n-radio-group>

        <n-text strong>對象</n-text>
        <n-radio-group v-model:value="target" @update:value="checked = null">
          <n-radio value="school" data-testid="dswap-school">全校</n-radio>
          <n-radio value="classes" data-testid="dswap-classes">指定年級或班級</n-radio>
        </n-radio-group>
        <div v-if="target === 'classes'" class="grades">
          <div v-for="g in groups" :key="g.key" class="grade-row">
            <n-checkbox
              :checked="gradeState(g.classes.map((c) => c.id)) === 'all'"
              :indeterminate="gradeState(g.classes.map((c) => c.id)) === 'some'"
              :data-testid="`dswap-grade-${g.key}`"
              @update:checked="toggleGrade(g.classes.map((c) => c.id))"
            >
              <strong>{{ g.label }}</strong>
            </n-checkbox>
            <n-checkbox-group v-model:value="classIds" @update:value="checked = null">
              <n-space size="small">
                <n-checkbox v-for="c in g.classes" :key="c.id" :value="c.id" :label="c.name" />
              </n-space>
            </n-checkbox-group>
          </div>
          <n-text v-if="!groups.length" depth="3">這個學期還沒有班級</n-text>
        </div>

        <n-text strong>說明</n-text>
        <n-input v-model:value="reason" maxlength="64" placeholder="例如:運動會、校外教學" data-testid="dswap-reason" />

        <template v-if="checked">
          <n-alert v-if="!checked.published" type="warning" :bordered="false">
            還沒有發布課表,檢查不出哪些老師不能來。
          </n-alert>
          <n-alert
            v-else-if="!checked.problems.length && !checked.conflicts.length" type="success"
            :bordered="false" data-testid="dswap-check-ok"
          >
            檢查過了:對調之後沒有老師同一節要上兩堂,也沒有已經登記的調代課要重新處理。
          </n-alert>
          <day-swap-check-list v-else :check="checked" />
        </template>

        <n-space>
          <n-button :loading="checking" data-testid="dswap-check" @click="runCheck">先檢查</n-button>
          <n-button type="primary" data-testid="dswap-save" @click="save">儲存</n-button>
        </n-space>
      </n-space>
    </n-modal>

    <n-modal
      v-model:show="showResult" preset="card" title="對調之後要另外安排" style="max-width: 600px"
      data-testid="dswap-result"
    >
      <n-space vertical>
        <day-swap-check-list v-if="result" :check="result" />
        <n-button @click="showResult = false">知道了</n-button>
      </n-space>
    </n-modal>
  </div>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td { border: 1px solid var(--n-border-color, #e0e0e0); padding: 8px 10px; text-align: left; }
.data-table th { background: rgba(128,128,128,0.08); font-weight: 600; }
.grades { display: flex; flex-direction: column; gap: 8px; padding-left: 8px; }
.grade-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
</style>
