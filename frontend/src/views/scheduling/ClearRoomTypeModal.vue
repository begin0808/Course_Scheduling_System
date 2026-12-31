<script setup lang="ts">
// 批次清除場地類型(v1.9.20):老師把「普通教室」當成「在原班上課」填進配課,
// 自動排課就替每門課挑了一間教室。一筆一筆改太慢,這裡依科目勾選、一次清掉。
import { NButton, NCheckbox, NCheckboxGroup, NModal, NSelect, NSpace, NText, useMessage } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import type { ApiError } from '@/api/client'
import { clearRoomType } from '@/api/assignments'
import type { Assignment } from '@/api/assignments'
import { ROOM_TYPE_LABELS } from '@/api/basedata'
import type { RoomType } from '@/api/basedata'
import { groupByType } from './roomNeed'

const props = defineProps<{ semesterId: number; assignments: Assignment[] }>()
const emit = defineEmits<{ done: [] }>()
const show = defineModel<boolean>('show', { required: true })
const message = useMessage()

const groups = computed(() => groupByType(props.assignments))
const typeOptions = computed(() => [...groups.value].map(([t, g]) => ({
  value: t, label: `${ROOM_TYPE_LABELS[t]}(${g.reduce((n, x) => n + x.ids.length, 0)} 筆)`,
})))
const type = ref<RoomType | null>(null)
const picked = ref<number[]>([])
const busy = ref(false)

const subjects = computed(() => (type.value && groups.value.get(type.value)) || [])
const ids = computed(() =>
  subjects.value.filter((g) => picked.value.includes(g.subjectId)).flatMap((g) => g.ids))

function selectAll() {
  picked.value = subjects.value.map((g) => g.subjectId)
}
watch(show, (open) => {
  if (!open) return
  // 最常見的誤填是「普通教室」,有的話先選它
  type.value = groups.value.has('normal') ? 'normal' : [...groups.value.keys()][0] ?? null
  selectAll()
})
function onType(t: RoomType) {
  type.value = t
  selectAll()
}

async function onClear() {
  busy.value = true
  try {
    const { cleared } = await clearRoomType(props.semesterId, ids.value)
    show.value = false
    message.success(`已清除 ${cleared} 筆場地類型,重新自動排課後就不會再帶出教室`)
    emit('done')
  } catch (e) {
    message.error((e as ApiError).detail || '清除失敗')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <n-modal v-model:show="show" preset="card" title="清除場地類型" style="max-width: 520px">
    <n-space vertical data-testid="clear-room-modal">
      <n-text depth="3">
        下面的課填了場地類型、沒有指定場地,自動排課會從該類型的場地挑一間。
        在原班上課的科目不用填,請勾選後清除;要由系統分配教室的科目,請取消勾選。
      </n-text>
      <n-select
        :value="type" :options="typeOptions" data-testid="clear-room-type" @update:value="onType"
      />
      <n-space size="small">
        <n-button size="tiny" @click="selectAll">全選</n-button>
        <n-button size="tiny" data-testid="clear-room-none" @click="picked = []">全不選</n-button>
      </n-space>
      <n-checkbox-group v-model:value="picked" style="max-height: 40vh; overflow-y: auto">
        <n-space>
          <n-checkbox
            v-for="g in subjects" :key="g.subjectId" :value="g.subjectId"
            :label="`${g.name}(${g.ids.length} 筆)`"
          />
        </n-space>
      </n-checkbox-group>
      <n-text depth="3">已指定的場地和已經排好的課表都不會變動。</n-text>
      <n-button
        type="primary" :disabled="!ids.length" :loading="busy"
        data-testid="clear-room-submit" @click="onClear"
      >
        清除 {{ ids.length }} 筆
      </n-button>
    </n-space>
  </n-modal>
</template>
