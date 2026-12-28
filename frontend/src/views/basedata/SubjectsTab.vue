<script setup lang="ts">
import {
  NButton, NCascader, NCheckbox, NInput, NInputNumber, NModal, NPopconfirm, NSelect, NSpace, NTag,
  NText, useMessage,
} from 'naive-ui'
import { onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import {
  HR_SEP, ROOM_TYPE_LABELS, createSubject, deleteSubject, getSubjectHrOptions, hrPath, hrText,
  listSubjects, updateSubject,
} from '@/api/basedata'
import type { HrOption, RoomType, Subject } from '@/api/basedata'
import { useReorder } from './useReorder'

const props = defineProps<{ semesterId: number }>()
const message = useMessage()

const items = ref<Subject[]>([])
const search = ref('')

const roomTypeOptions = (Object.keys(ROOM_TYPE_LABELS) as RoomType[]).map((t) => ({
  label: ROOM_TYPE_LABELS[t], value: t,
}))

// 人資網對應(v1.9.13):國教署選單 + 還沒設定的科目系統猜的對應
const hrOptions = ref<HrOption[]>([])
const hrGuesses = ref<Record<string, string>>({})

async function loadHr() {
  try {
    const r = await getSubjectHrOptions(props.semesterId)
    hrOptions.value = Array.isArray(r?.options) ? r.options : []
    hrGuesses.value = r?.guesses && !Array.isArray(r.guesses) ? r.guesses : {}
  } catch {
    hrOptions.value = []
    hrGuesses.value = {}
  }
}

/** 路徑是不是選到底了(本土語文要選到語言別才算) */
function isLeaf(path: string): boolean {
  let level: HrOption[] | undefined = hrOptions.value
  let node: HrOption | undefined
  const parts = path.split(HR_SEP)
  for (let i = 1; i <= parts.length; i++) {
    node = level?.find((o) => o.value === parts.slice(0, i).join(HR_SEP))
    if (!node) return false
    level = node.children
  }
  return !!node && !node.children?.length
}

/** 表格顯示:自己設定的 → 黑字;系統猜的 → 加「自動」標籤;猜到一半(本土語文)→ 提醒選語言別 */
function hrCell(s: Subject): { text: string, auto: boolean, partial: boolean } | null {
  const stored = hrPath(s)
  if (stored) return { text: hrText(stored), auto: false, partial: false }
  const g = hrGuesses.value[String(s.id)]
  return g ? { text: hrText(g), auto: true, partial: !isLeaf(g) } : null
}

async function reload() {
  items.value = await listSubjects(props.semesterId, search.value || undefined)
  await loadHr()
}
onMounted(reload)

const { positionOf, groupSize, canMove, move, moveTo } = useReorder('subjects', items, reload)
const position = ref<number | null>(null)

const show = ref(false)
const editingId = ref<number | null>(null)
const form = ref<{
  name: string
  domain: string
  required_room_type: RoomType | null
  default_block_size: number
  is_major: boolean
  hr: string | null
}>({ name: '', domain: '', required_room_type: null, default_block_size: 1, is_major: false, hr: null })
/** 對話框裡的人資網對應是系統猜的(還沒存過) */
const hrIsGuess = ref(false)

function openCreate() {
  editingId.value = null
  form.value = {
    name: '', domain: '', required_room_type: null, default_block_size: 1, is_major: false, hr: null,
  }
  hrIsGuess.value = false
  show.value = true
}
function openEdit(s: Subject) {
  editingId.value = s.id
  const stored = hrPath(s)
  // 猜到一半的(本土語文還沒選語言別)不預先帶入,免得改別的欄位也存不了
  const raw = hrGuesses.value[String(s.id)] ?? null
  const guess = raw && isLeaf(raw) ? raw : null
  form.value = {
    name: s.name, domain: s.domain ?? '',
    required_room_type: s.required_room_type, default_block_size: s.default_block_size,
    is_major: s.is_major, hr: stored ?? guess,
  }
  hrIsGuess.value = !stored && !!guess
  position.value = positionOf(s.id)
  show.value = true
}
function onHrChange(v: string | null) {
  form.value.hr = v
  hrIsGuess.value = false
}

async function save() {
  if (!form.value.name) {
    message.warning('請輸入科目名稱')
    return
  }
  const [hrCat, hrDom, hrSubj, hrSub] = form.value.hr ? form.value.hr.split(HR_SEP) : []
  const body = {
    name: form.value.name,
    domain: form.value.domain || null,
    required_room_type: form.value.required_room_type,
    default_block_size: form.value.default_block_size,
    is_major: form.value.is_major,
    hr_category: hrCat ?? null,
    hr_domain: hrDom ?? null,
    hr_subject: hrSubj ?? null,
    hr_sub_subject: hrSub ?? null,
  }
  try {
    if (editingId.value) {
      await updateSubject(editingId.value, body)
      if (position.value) await moveTo(editingId.value, position.value)
    } else await createSubject(props.semesterId, body)
    show.value = false
    message.success('已儲存')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '儲存失敗')
  }
}

async function remove(s: Subject) {
  try {
    await deleteSubject(s.id)
    message.success('已刪除')
    await reload()
  } catch (e) {
    message.error((e as ApiError).detail || '刪除失敗')
  }
}
</script>

<template>
  <n-space vertical>
    <n-space>
      <n-input v-model:value="search" placeholder="搜尋科目名稱" clearable style="width: 200px" @input="reload" />
      <n-button type="primary" @click="openCreate">新增科目</n-button>
    </n-space>

    <table class="data-table">
      <thead>
        <tr>
          <th class="order">順序</th><th>名稱</th><th>領域/群別</th><th>需要場地</th><th>預設連堂</th><th>主科</th>
          <th>人資網對應</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="s in items" :key="s.id" data-testid="sub-row">
          <td class="order">
            <n-button
              size="tiny" quaternary :disabled="!canMove(s.id, -1)" :data-testid="`sub-up-${s.name}`"
              title="往上移" @click="move(s.id, -1)"
            >
              ↑
            </n-button>
            <n-button
              size="tiny" quaternary :disabled="!canMove(s.id, 1)" :data-testid="`sub-down-${s.name}`"
              title="往下移" @click="move(s.id, 1)"
            >
              ↓
            </n-button>
          </td>
          <td>{{ s.name }}</td>
          <td>{{ s.domain || '—' }}</td>
          <td>{{ s.required_room_type ? ROOM_TYPE_LABELS[s.required_room_type] : '不限' }}</td>
          <td>{{ s.default_block_size > 1 ? `${s.default_block_size} 連堂` : '一般' }}</td>
          <td>
            <n-tag v-if="s.is_major" size="small" type="info" :data-testid="`sub-major-${s.name}`">主科</n-tag>
            <span v-else>—</span>
          </td>
          <td :data-testid="`sub-hr-${s.name}`">
            <template v-if="hrCell(s)">
              <n-text :depth="hrCell(s)!.auto ? 3 : 1">{{ hrCell(s)!.text }}</n-text>
              <n-tag v-if="hrCell(s)!.partial" size="tiny" type="warning" :bordered="false" style="margin-left: 4px">
                要選語言別
              </n-tag>
              <n-tag v-else-if="hrCell(s)!.auto" size="tiny" :bordered="false" style="margin-left: 4px">自動</n-tag>
            </template>
            <span v-else>—</span>
          </td>
          <td>
            <n-space>
              <n-button size="tiny" @click="openEdit(s)">編輯</n-button>
              <n-popconfirm @positive-click="remove(s)">
                <template #trigger><n-button size="tiny" type="error" ghost>刪除</n-button></template>
                確定刪除此科目?
              </n-popconfirm>
            </n-space>
          </td>
        </tr>
        <tr v-if="items.length === 0"><td colspan="8"><n-text depth="3">尚無科目</n-text></td></tr>
      </tbody>
    </table>

    <n-modal v-model:show="show" preset="card" :title="editingId ? '編輯科目' : '新增科目'" style="max-width: 460px">
      <n-space vertical>
        <n-text>名稱</n-text>
        <n-input v-model:value="form.name" data-testid="sub-name" placeholder="如:數學" />
        <n-text>領域/群別(選填)</n-text>
        <n-input v-model:value="form.domain" placeholder="如:數學領域" />
        <n-text>需要場地類型(選填)</n-text>
        <n-select v-model:value="form.required_room_type" :options="roomTypeOptions" clearable placeholder="不限" />
        <n-text>預設連堂長度</n-text>
        <n-input-number v-model:value="form.default_block_size" :min="1" :max="8" />
        <n-checkbox v-model:checked="form.is_major" data-testid="sub-is-major">
          主科(自動排課會盡量排在上午)
        </n-checkbox>
        <n-text>人資網對應(選填,匯出國教署人資網配課表用)</n-text>
        <n-cascader
          :value="form.hr" :options="hrOptions" check-strategy="child" filterable clearable
          :show-path="true" separator=" ／ " placeholder="類別 ／ 領域 ／ 科目(本土語文要選到語言別)"
          data-testid="sub-hr" @update:value="onHrChange"
        />
        <n-text v-if="hrIsGuess" depth="3" style="font-size: 12px" data-testid="sub-hr-guess">
          這是系統依科目名稱自動對應的,按「儲存」就會記下來;不對的話請重選。
        </n-text>
        <template v-if="editingId">
          <n-text>順序:排第幾個(共 {{ groupSize(editingId) }} 個)</n-text>
          <n-input-number
            v-model:value="position" :min="1" :max="groupSize(editingId)" data-testid="sub-position"
          />
        </template>
        <n-button type="primary" data-testid="sub-save" @click="save">儲存</n-button>
      </n-space>
    </n-modal>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td { border: 1px solid var(--n-border-color, #e0e0e0); padding: 8px 10px; text-align: left; }
.data-table th { background: rgba(128,128,128,0.08); font-weight: 600; }
.data-table .order { width: 64px; white-space: nowrap; padding: 4px; }
</style>
