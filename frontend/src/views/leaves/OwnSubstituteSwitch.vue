<script setup lang="ts">
// 開放老師請假時填寫自己找好的代課老師(v1.9.21)。只有教學組長看得到;預設關閉,
// 沒開放的學校老師端完全不出現這個功能,免得老師以為學校有這個機制
import { NCard, NModal, NSpace, NButton, NSwitch, NText, useMessage } from 'naive-ui'
import { ref } from 'vue'
import type { ApiError } from '@/api/client'
import { setOwnSubstitute } from '@/api/leaves'

const props = defineProps<{ enabled: boolean }>()
const emit = defineEmits<{ change: [enabled: boolean] }>()
const message = useMessage()
const confirming = ref(false)
const saving = ref(false)

function onToggle(next: boolean) {
  // 開放會影響全校老師的畫面,先說明再確認;關閉直接生效
  if (next) confirming.value = true
  else void save(false)
}

async function save(next: boolean) {
  saving.value = true
  try {
    const r = await setOwnSubstitute(next)
    emit('change', r.enabled)
    confirming.value = false
    message.success(r.enabled
      ? '已開放,老師請假時可以填寫自己找好的代課老師'
      : '已關閉;先前填的人選仍會留在假單上')
  } catch (e) {
    message.error((e as ApiError).message || '設定失敗')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <n-card size="small" data-testid="lv-own-card">
    <n-space align="center">
      <n-switch
        :value="props.enabled" :loading="saving" aria-label="開放老師填寫自己找好的代課老師"
        data-testid="lv-own-switch" @update:value="onToggle"
      />
      <n-text>開放老師填寫自己找好的代課老師</n-text>
      <n-text depth="3">
        {{ props.enabled
          ? '目前開放:老師填的人選要由您在「調代課處理」指派後才算數。'
          : '目前關閉:老師的畫面不會出現這個功能。' }}
      </n-text>
    </n-space>
    <n-modal
      v-model:show="confirming" preset="card" title="開放老師填寫代課老師?"
      style="max-width: 480px" data-testid="lv-own-confirm"
    >
      <n-space vertical>
        <n-text>開放後,全校老師登記請假時都會看到「是否已找好代課老師」。</n-text>
        <n-text>老師填的只是人選,不會直接安排、也不會通知對方;要由您到「調代課處理」指派才生效。</n-text>
        <n-space justify="end">
          <n-button @click="confirming = false">取消</n-button>
          <n-button
            type="primary" :loading="saving" data-testid="lv-own-confirm-ok" @click="save(true)"
          >
            開放
          </n-button>
        </n-space>
      </n-space>
    </n-modal>
  </n-card>
</template>
