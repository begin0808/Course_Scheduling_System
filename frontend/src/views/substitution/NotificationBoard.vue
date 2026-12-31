<script setup lang="ts">
import { NButton, NCheckbox, NEmpty, NSelect, NSpace, NTag, NText, useMessage } from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import { notificationBoard, remind } from '@/api/notifications'
import type { BoardEntry } from '@/api/notifications'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'

const message = useMessage()

const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const entries = ref<BoardEntry[]>([])
const unackOnly = ref(true) // 預設只看未確認——那才是組長要追的

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))

const TYPE_LABEL: Record<string, string> = {
  substitution_assigned: '代課通知',
  substitution_cancelled: '代課取消',
  leave_registered: '請假登記',
  leave_cancelled: '銷假',
  timetable_published: '課表發布',
}

async function reload() {
  if (sid.value === null) return
  entries.value = await notificationBoard(sid.value, { unacknowledgedOnly: unackOnly.value })
}

async function onSemesterChange(id: number) {
  sid.value = id
  await reload()
}

onMounted(async () => {
  semesters.value = await listSemesters()
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

async function onRemind(e: BoardEntry) {
  try {
    await remind(e.id)
    message.success(`已再次提醒 ${e.teacher_name}`)
    await reload()
  } catch (err) {
    message.error((err as { message?: string }).message || '提醒失敗')
  }
}

function ackTag(e: BoardEntry): { type: string; label: string } {
  if (e.acknowledged_at) return { type: 'success', label: '已確認' }
  if (e.read_at) return { type: 'info', label: '已讀未確認' }
  return { type: 'warning', label: '未讀' }
}

// 收得到 Email、但登入不了系統的老師,通知會一直停在「未讀」(v1.9.20)
const ACCOUNT_NOTE: Record<string, string> = { none: '沒有綁定帳號', disabled: '帳號已停用' }
const accountNote = (e: BoardEntry): string =>
  (!e.acknowledged_at && e.account && ACCOUNT_NOTE[e.account]) || ''
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center">
      <h2 style="margin: 0">通知確認看板</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        placeholder="選擇學期" @update:value="onSemesterChange"
      />
      <n-checkbox v-model:checked="unackOnly" data-testid="board-unackonly" @update:checked="reload">
        只看未確認
      </n-checkbox>
    </n-space>

    <n-text depth="3">
      老師要登入系統,在右上角鈴鐺看過才算已讀,按「確認收到」才算已確認;只看 Email 不會改變狀態。
      沒有綁定帳號的老師,請到「基礎資料 → 教師」編輯,綁定或建立帳號。
    </n-text>

    <n-empty v-if="!entries.length" description="沒有符合條件的通知" />
    <table v-else class="data-table" data-testid="board-table">
      <thead>
        <tr><th>教師</th><th>類型</th><th>內容</th><th>狀態</th><th>操作</th></tr>
      </thead>
      <tbody>
        <tr v-for="e in entries" :key="e.id" data-testid="board-row">
          <td>{{ e.teacher_name }}</td>
          <td>{{ TYPE_LABEL[e.type] ?? e.type }}</td>
          <td>{{ e.title }}</td>
          <td>
            <n-space size="small">
              <n-tag size="small" :type="ackTag(e).type as never">{{ ackTag(e).label }}</n-tag>
              <n-tag v-if="accountNote(e)" size="small" type="error" data-testid="board-account">
                {{ accountNote(e) }}
              </n-tag>
            </n-space>
          </td>
          <td>
            <n-button
              v-if="!e.acknowledged_at" size="tiny" data-testid="board-remind"
              @click="onRemind(e)"
            >
              再次提醒
            </n-button>
            <n-text v-else depth="3">—</n-text>
          </td>
        </tr>
      </tbody>
    </table>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td {
  border: 1px solid var(--n-border-color, #e0e0e0); padding: 6px 10px; text-align: left;
}
.data-table th { background: rgba(128, 128, 128, 0.08); font-weight: 600; }
</style>
