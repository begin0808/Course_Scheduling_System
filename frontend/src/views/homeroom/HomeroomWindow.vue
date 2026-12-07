<script setup lang="ts">
// 導師調整課表(v1.9.0,組長):選一份草稿、設定開放期間(到幾點幾分截止),
// 期間內國小班的導師可以把自己班、自己的兩節課互換;組長看異動、退回,確認後照常發布。
import {
  NAlert, NButton, NDataTable, NDatePicker, NEmpty, NPopconfirm, NSelect, NSpace, NTag, NText,
  useMessage,
} from 'naive-ui'
import type { DataTableColumns } from 'naive-ui'
import { computed, h, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import { listTimetables } from '@/api/timetables'
import type { TimetableBrief } from '@/api/timetables'
import {
  ROSTER_STATUS_LABELS, WINDOW_STATE_LABELS, closeHomeroomWindow, getHomeroomAdmin,
  listHomeroomSwaps, revertHomeroomClass, revertHomeroomSwap, setHomeroomWindow, swapErrorText,
  whenText,
} from '@/api/homeroomSwaps'
import type { HomeroomAdmin, HomeroomSwap, RosterRow } from '@/api/homeroomSwaps'
import { defaultWindow, toLocalInput } from './homeroomText'

const message = useMessage()
const auth = useAuthStore()
const canEdit = computed(() => auth.hasRole('scheduler') || auth.hasRole('admin'))

const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const admin = ref<HomeroomAdmin | null>(null)
const drafts = ref<TimetableBrief[]>([])
const swaps = ref<HomeroomSwap[]>([])

const ttId = ref<number | null>(null)
const range = ref<[number, number] | null>(defaultWindow())
const saving = ref(false)

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const draftOptions = computed(() => drafts.value.map((t) => ({ label: t.name, value: t.id })))
const win = computed(() => admin.value?.window ?? null)
const notReady = computed(() => (admin.value?.roster ?? []).filter((r) => r.status !== 'ok').length)

async function reload() {
  if (sid.value === null) return
  const [a, tts, sw] = await Promise.all([
    getHomeroomAdmin(sid.value), listTimetables(sid.value), listHomeroomSwaps(sid.value),
  ])
  admin.value = a
  drafts.value = tts.filter((t) => t.status === 'draft')
  swaps.value = sw
  const w = a.window
  if (w && w.state !== 'published') {
    ttId.value = w.timetable_id
    range.value = [Date.parse(w.opens_at), Date.parse(w.closes_at)]
  } else {
    ttId.value = drafts.value.some((t) => t.id === ttId.value) ? ttId.value : (drafts.value[0]?.id ?? null)
    range.value = defaultWindow()
  }
}

async function onSemesterChange(id: number) {
  sid.value = id
  await reload()
}

onMounted(async () => {
  semesters.value = await listSemesters()
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

async function onSave() {
  if (sid.value === null || ttId.value === null || !range.value) return
  saving.value = true
  try {
    admin.value = await setHomeroomWindow(sid.value, {
      timetable_id: ttId.value,
      opens_at: toLocalInput(range.value[0]),
      closes_at: toLocalInput(range.value[1]),
    })
    message.success('已開放給國小導師調整')
    await reload()
  } catch (e) {
    message.error(swapErrorText(e))
  } finally {
    saving.value = false
  }
}

async function onClose() {
  if (sid.value === null) return
  try {
    admin.value = await closeHomeroomWindow(sid.value)
    message.success('已結束開放,導師不能再調整')
    await reload()
  } catch (e) {
    message.error(swapErrorText(e))
  }
}

async function onRevert(s: HomeroomSwap) {
  try {
    await revertHomeroomSwap(s.id)
    message.success('已退回')
  } catch (e) {
    message.error(swapErrorText(e))
  }
  await reload()
}

async function onRevertClass(r: RosterRow) {
  if (sid.value === null) return
  try {
    const out = await revertHomeroomClass(sid.value, r.class_id)
    message.success(`${r.class_name} 退回 ${out.reverted} 筆`)
  } catch (e) {
    message.error(swapErrorText(e))
  }
  await reload()
}

const STATE_TYPES = { upcoming: 'default', open: 'success', closed: 'warning', published: 'info' } as const

const rosterColumns = computed<DataTableColumns<RosterRow>>(() => [
  { title: '班級', key: 'class_name', width: 80 },
  { title: '導師', key: 'teacher_name', width: 100, render: (r) => r.teacher_name ?? '—' },
  { title: '登入帳號', key: 'username', width: 120, render: (r) => r.username ?? '—' },
  {
    title: '狀態', key: 'status', width: 150,
    render: (r) => h(NTag, { size: 'small', type: r.status === 'ok' ? 'success' : 'warning' },
      { default: () => ROSTER_STATUS_LABELS[r.status] }),
  },
  { title: '換了幾次', key: 'swap_count', width: 90 },
  {
    title: '', key: 'actions',
    render: (r) => (canEdit.value && r.swap_count > 0
      ? h(NPopconfirm, { onPositiveClick: () => onRevertClass(r) }, {
        trigger: () => h(NButton, { size: 'small', 'data-testid': 'hw-revert-class' },
          { default: () => '整班退回' }),
        default: () => `${r.class_name} 換過的 ${r.swap_count} 筆全部退回原樣?`,
      })
      : null),
  },
])

const swapColumns = computed<DataTableColumns<HomeroomSwap>>(() => [
  { title: '時間', key: 'created_at', width: 130, render: (s) => whenText(s.created_at) },
  { title: '班級', key: 'class_name', width: 70 },
  { title: '導師', key: 'teacher_name', width: 90 },
  {
    title: '內容', key: 'text',
    render: (s) => h('span', { style: s.reverted_at ? 'text-decoration: line-through; opacity: 0.6' : '' },
      s.text),
  },
  {
    title: '', key: 'actions', width: 170,
    render: (s) => {
      if (s.reverted_at) {
        return h(NText, { depth: 3 }, { default: () => `${s.reverted_by_name} 已退回` })
      }
      if (!canEdit.value) return null
      return h(NPopconfirm, { onPositiveClick: () => onRevert(s) }, {
        trigger: () => h(NButton, { size: 'small', 'data-testid': 'hw-revert' }, { default: () => '退回' }),
        default: () => '這兩節換回原位?',
      })
    },
  },
])
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center" justify="space-between">
      <h2 style="margin: 0">導師調整課表</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        @update:value="onSemesterChange"
      />
    </n-space>
    <n-text depth="3">
      只開放給國小班的導師:在開放期間,導師可以把自己班裡、只有自己上的兩節課互換
      (例如星期一的數學和星期二的國語),不能排進空堂,也不能動科任、分組、鎖定的課。
      換好之後由你確認、退回不要的,再照常到「版本與發布」發布。
    </n-text>

    <section>
      <h3>開放設定</h3>
      <n-space vertical>
        <n-space v-if="win" align="center" data-testid="hw-state">
          <n-tag :type="STATE_TYPES[win.state]">{{ WINDOW_STATE_LABELS[win.state] }}</n-tag>
          <n-text>
            「{{ win.timetable_name }}」{{ whenText(win.opens_at) }} ~ {{ whenText(win.closes_at) }}
          </n-text>
          <n-text v-if="win.updated_by_name" depth="3">({{ win.updated_by_name }} 設定)</n-text>
        </n-space>
        <n-text v-else depth="3">這學期還沒有開放。</n-text>
        <n-alert v-if="win?.state === 'published'" type="info">
          「{{ win.timetable_name }}」已經發布,導師不能再調整。要再開放,請選一份草稿重新設定。
        </n-alert>

        <n-empty v-if="!drafts.length" description="這學期還沒有草稿,請先排好課表(排課工作台或自動排課)" />
        <n-space v-else-if="canEdit" align="center">
          <n-select
            v-model:value="ttId" :options="draftOptions" style="width: 180px" placeholder="選一份草稿"
            data-testid="hw-draft"
          />
          <n-date-picker
            v-model:value="range" type="datetimerange" format="yyyy-MM-dd HH:mm"
            :time-picker-props="{ format: 'HH:mm' }" start-placeholder="開始" end-placeholder="截止"
            data-testid="hw-range"
          />
          <n-button type="primary" :loading="saving" :disabled="!ttId || !range" data-testid="hw-save" @click="onSave">
            {{ win && win.state !== 'published' ? '更新開放設定' : '開放給導師調整' }}
          </n-button>
          <n-popconfirm v-if="win && (win.state === 'open' || win.state === 'upcoming')" @positive-click="onClose">
            <template #trigger>
              <n-button data-testid="hw-close">提早結束</n-button>
            </template>
            現在就結束,導師不能再調整?
          </n-popconfirm>
        </n-space>
        <n-text depth="3">
          截止時間到分(例如 23:59),時間到就不能再換。開放期間你在排課工作台改這份草稿也可以,
          但不要拿它重跑自動排課,導師換好的會被蓋掉。
        </n-text>
      </n-space>
    </section>

    <section>
      <h3>國小導師名單</h3>
      <n-alert v-if="notReady" type="warning" style="margin-bottom: 8px" data-testid="hw-not-ready">
        有 {{ notReady }} 班的導師還不能使用。導師、帳號都在
        <router-link :to="{ name: 'basedata' }">教師/班級/科目/場地</router-link>
        設定:班級的「導師」欄位每學期各自設定,教師的「登入帳號」可以建立、重設密碼或停用。
        還沒改過初始密碼的,導師第一次登入時會要求先改密碼。
      </n-alert>
      <n-empty v-if="!admin?.roster.length" description="這學期沒有學制為國小的班級" />
      <n-data-table
        v-else :columns="rosterColumns" :data="admin.roster" :row-key="(r: RosterRow) => r.class_id"
        size="small" data-testid="hw-roster"
      />
    </section>

    <section>
      <h3>導師換過的課</h3>
      <n-text v-if="!swaps.length" depth="3">還沒有導師換過課。</n-text>
      <n-data-table
        v-else :columns="swapColumns" :data="swaps" :row-key="(s: HomeroomSwap) => s.id"
        size="small" data-testid="hw-swaps"
      />
      <n-text depth="3" style="display: block; margin-top: 8px">
        退回時要從最後一筆往前退:同一節後來又被換過,前面那一筆就退不回去。
        整班退回會一次退完那一班。
      </n-text>
    </section>
  </n-space>
</template>
