<script setup lang="ts">
// 開放手機巡堂、指定巡堂人員、改選項(v1.9.22)。只有教學組長看得到;預設關閉,
// 沒開放的學校不會出現「巡堂」,免得老師以為學校有這個機制
import {
  NButton, NCard, NFormItem, NInput, NModal, NSelect, NSpace, NSwitch, NText, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import { getPatrolSetup, savePatrolSetup, setPatrolEnabled } from '@/api/patrol'
import type { PatrolSetup } from '@/api/patrol'

const emit = defineEmits<{ change: [] }>()
const message = useMessage()
const setup = ref<PatrolSetup | null>(null)
const userIds = ref<number[]>([])
const teaching = ref('')
const learning = ref('')
const confirming = ref(false)
const saving = ref(false)
const expanded = ref(false) // 平常收起來,剛開放時自動展開讓組長指定人員

const people = computed(() => (setup.value?.candidates ?? []).map((c) => ({
  label: c.display_name && c.display_name !== c.username
    ? `${c.display_name}(${c.username})` : c.username,
  value: c.id,
})))
const lines = (s: string) => s.split('\n').map((x) => x.trim()).filter(Boolean)

function fill(s: PatrolSetup) {
  setup.value = s
  userIds.value = s.user_ids
  teaching.value = s.teaching_options.join('\n')
  learning.value = s.learning_options.join('\n')
}
onMounted(async () => {
  try {
    fill(await getPatrolSetup())
  } catch (e) {
    message.error((e as ApiError).message || '無法載入巡堂設定')
  }
})

function onToggle(next: boolean) {
  if (next) confirming.value = true
  else void toggle(false)
}
async function toggle(next: boolean) {
  saving.value = true
  try {
    const r = await setPatrolEnabled(next)
    if (setup.value) setup.value = { ...setup.value, enabled: r.enabled } // 還沒存的修改不動
    confirming.value = false
    expanded.value = r.enabled
    message.success(r.enabled ? '已開放手機巡堂' : '已關閉;先前的巡堂紀錄仍會保留')
    emit('change')
  } catch (e) {
    message.error((e as ApiError).message || '設定失敗')
  } finally {
    saving.value = false
  }
}
async function save() {
  saving.value = true
  try {
    fill(await savePatrolSetup({
      teaching_options: lines(teaching.value), learning_options: lines(learning.value),
      user_ids: userIds.value,
    }))
    message.success('已儲存巡堂設定')
    emit('change')
  } catch (e) {
    const err = e as ApiError
    message.error(err.status === 422 ? '選項最多 10 項,每項最多 20 個字' : err.message || '儲存失敗')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <n-card v-if="setup" size="small" data-testid="pt-setup">
    <n-space align="center">
      <n-switch
        :value="setup.enabled" :loading="saving" aria-label="開放用手機或平板巡堂"
        data-testid="pt-switch" @update:value="onToggle"
      />
      <n-text>開放用手機或平板巡堂</n-text>
      <n-text depth="3">
        {{ setup.enabled
          ? '目前開放:您、教務主任、系統管理員和指定的巡堂人員,選單會出現「巡堂」。'
          : '目前關閉:選單不會出現「巡堂」。' }}
      </n-text>
      <n-button
        v-if="setup.enabled" size="small" :aria-expanded="expanded" data-testid="pt-expand"
        @click="expanded = !expanded"
      >
        {{ expanded ? '收合設定' : '巡堂人員與選項' }}
      </n-button>
    </n-space>

    <div v-if="setup.enabled && expanded" class="detail">
      <n-form-item label="巡堂人員(校長、各處室主任等)" :show-feedback="false">
        <n-select
          v-model:value="userIds" :options="people" multiple filterable
          placeholder="不指定,只由教學組長、教務主任巡堂" data-testid="pt-people"
        />
      </n-form-item>
      <n-text depth="3" class="tip">
        指定的人只看得到自己填的紀錄。名單裡是有帳號的老師;找不到時,請先到「基礎資料 › 教師」建立登入帳號。
      </n-text>
      <div class="options">
        <n-form-item label="授課情形的選項(一行一項)" :show-feedback="false">
          <n-input
            v-model:value="teaching" type="textarea" :autosize="{ minRows: 3, maxRows: 10 }"
            data-testid="pt-teaching"
          />
        </n-form-item>
        <n-form-item label="學生學習的選項(一行一項)" :show-feedback="false">
          <n-input
            v-model:value="learning" type="textarea" :autosize="{ minRows: 3, maxRows: 10 }"
            data-testid="pt-learning"
          />
        </n-form-item>
      </div>
      <n-text depth="3" class="tip">清空後儲存會恢復預設。改選項不影響已經填的紀錄。</n-text>
      <n-button type="primary" :loading="saving" data-testid="pt-save" @click="save">儲存設定</n-button>
    </div>

    <n-modal
      v-model:show="confirming" preset="card" title="開放用手機或平板巡堂?"
      style="max-width: 480px" data-testid="pt-confirm"
    >
      <n-space vertical>
        <n-text>開放後,您、教務主任、系統管理員的選單會出現「巡堂」,點班級就能記錄。</n-text>
        <n-text>要讓校長或其他主任巡堂,開放後再指定人員。其他老師看不到這個功能,也看不到紀錄。</n-text>
        <n-space justify="end">
          <n-button @click="confirming = false">取消</n-button>
          <n-button type="primary" :loading="saving" data-testid="pt-confirm-ok" @click="toggle(true)">
            開放
          </n-button>
        </n-space>
      </n-space>
    </n-modal>
  </n-card>
</template>

<style scoped>
.detail { margin-top: 14px; display: flex; flex-direction: column; gap: 8px; align-items: stretch; }
.detail > .n-button { align-self: flex-start; }
.options { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; }
.tip { font-size: 13px; }
</style>
