<script setup lang="ts">
// 調整我班的課表(v1.9.0):國小導師在教學組長開放的期間,把自己班裡、只有自己上的兩節課互換。
// 校長的建議:「程式先預排,導師可以更換自己的課(今天數學改國語、明天國語改數學)」。
import {
  NAlert, NEmpty, NList, NListItem, NSelect, NSpace, NSpin, NTag, NText, useDialog, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import TimetableGrid from '@/components/timetable/TimetableGrid.vue'
import type { GridEntry, PeriodCell } from '@/components/timetable/types'
import {
  getMyClassTimetable, getMyHomeroom, getSwapOptions, swapErrorText, swapMyLessons, whenText,
} from '@/api/homeroomSwaps'
import type { MyClassTimetable, MyHomeroom, SwapOption } from '@/api/homeroomSwaps'
import { slotName, swapMarks, toGridEntries } from './homeroomText'

const message = useMessage()
const dialog = useDialog()

const loading = ref(true)
const me = ref<MyHomeroom | null>(null)
const classId = ref<number | null>(null)
const data = ref<MyClassTimetable | null>(null)
const error = ref('')
const selected = ref<number | null>(null)
const options = ref<SwapOption[] | null>(null)
const busy = ref(false)

const classOptions = computed(() => (me.value?.classes ?? []).map((c) => ({ label: c.name, value: c.id })))
const editable = computed(() => data.value?.window.state === 'open')
const periods = computed<PeriodCell[]>(() => data.value?.period_table.periods ?? [])
const gridEntries = computed<GridEntry[]>(() => toGridEntries(data.value?.entries ?? []))
const marking = computed(() =>
  swapMarks(data.value?.entries ?? [], editable.value, selected.value, options.value))

async function loadClass(id: number) {
  if (!me.value?.semester_id) return
  classId.value = id
  selected.value = null
  options.value = null
  error.value = ''
  try {
    data.value = await getMyClassTimetable(me.value.semester_id, id)
  } catch (e) {
    data.value = null
    error.value = swapErrorText(e)
  }
}

onMounted(async () => {
  try {
    me.value = await getMyHomeroom()
    if (me.value.classes.length) await loadClass(me.value.classes[0].id)
  } finally {
    loading.value = false
  }
})

function label(id: number): string {
  const e = data.value?.entries.find((x) => x.id === id)
  if (!e) return ''
  const span = e.span > 1 ? `(${e.span} 連堂)` : ''
  return `${slotName(periods.value, e.weekday, e.period_no)}${e.subject}${span}`
}

async function onSelect(g: GridEntry) {
  if (!editable.value || busy.value || !data.value || !me.value?.semester_id) return
  const id = Number(g.id)
  const e = data.value.entries.find((x) => x.id === id)
  if (!e) return
  if (selected.value === null) {
    if (e.blocked_reason) {
      message.info(e.blocked_reason)
      return
    }
    selected.value = id
    options.value = null
    try {
      options.value = await getSwapOptions(me.value.semester_id, data.value.class_id, id)
    } catch (err) {
      selected.value = null
      message.error(swapErrorText(err))
    }
    return
  }
  if (id === selected.value) {
    selected.value = null
    options.value = null
    return
  }
  const o = options.value?.find((x) => x.entry_id === id)
  if (!o) return
  if (!o.ok) {
    message.warning([o.reason, ...o.conflicts].filter(Boolean).join(';'))
    return
  }
  const a = selected.value
  dialog.info({
    title: '互換這兩節課?',
    content: `「${label(a)}」和「${label(id)}」互換。`,
    positiveText: '互換',
    negativeText: '取消',
    onPositiveClick: () => doSwap(a, id),
  })
}

async function doSwap(a: number, b: number) {
  if (!data.value || !me.value?.semester_id) return
  busy.value = true
  try {
    data.value = await swapMyLessons(me.value.semester_id, data.value.class_id, a, b)
    message.success('已互換')
  } catch (err) {
    message.error(swapErrorText(err))
  } finally {
    selected.value = null
    options.value = null
    busy.value = false
  }
}
</script>

<template>
  <n-space vertical size="large">
    <h2 style="margin: 0">調整我班的課表</h2>
    <n-spin v-if="loading" />
    <n-empty
      v-else-if="!me?.classes.length"
      description="教學組長還沒有開放調整課表(只開放給國小班的導師)。"
      data-testid="mh-none"
    />
    <template v-else>
      <n-space align="center">
        <n-text>{{ me.semester_name }}</n-text>
        <n-select
          v-if="classOptions.length > 1" :value="classId" :options="classOptions" style="width: 140px"
          @update:value="loadClass"
        />
        <n-text v-else strong>{{ me.classes[0].name }}</n-text>
      </n-space>

      <n-alert v-if="error" type="warning" data-testid="mh-error">{{ error }}</n-alert>
      <template v-if="data">
        <n-alert v-if="data.window.state === 'open'" type="info" data-testid="mh-open">
          開放到 <b>{{ whenText(data.window.closes_at) }}</b>。先點一節自己的課,
          虛線框的就是可以和它互換的課,再點那一節就會互換。灰色的是科任老師或教學組長鎖定的課,不能動。
          換好之後由教學組長確認、發布,發布前都還可以再換。
        </n-alert>
        <n-alert v-else-if="data.window.state === 'upcoming'" type="default" data-testid="mh-upcoming">
          {{ whenText(data.window.opens_at) }} 開始開放調整(到 {{ whenText(data.window.closes_at) }})。
        </n-alert>
        <n-alert v-else type="default" data-testid="mh-closed">
          已在 {{ whenText(data.window.closes_at) }} 截止,要換課請找教學組長。
        </n-alert>
        <n-text v-if="selected !== null" depth="3" data-testid="mh-selected">
          已選「{{ label(selected) }}」,請點要和它互換的那一節(再點一次取消)。
        </n-text>

        <timetable-grid
          :periods="periods" :entries="gridEntries" :num-weekdays="data.period_table.num_weekdays"
          :marks="marking.marks" :titles="marking.titles" readonly
          data-testid="mh-grid"
          @select="onSelect"
        />

        <div>
          <h3 style="margin: 8px 0">換過的課</h3>
          <n-text v-if="!data.swaps.length" depth="3">還沒有換過。</n-text>
          <n-list v-else bordered data-testid="mh-swaps">
            <n-list-item v-for="s in data.swaps" :key="s.id">
              <n-space align="center">
                <n-text depth="3">{{ whenText(s.created_at) }}</n-text>
                <span :style="s.reverted_at ? 'text-decoration: line-through; opacity: 0.6' : ''">{{ s.text }}</span>
                <n-tag v-if="s.reverted_at" size="small" type="warning">
                  教學組長已退回({{ s.reverted_by_name }})
                </n-tag>
              </n-space>
            </n-list-item>
          </n-list>
        </div>
      </template>
    </template>
  </n-space>
</template>
