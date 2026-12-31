<script setup lang="ts">
import {
  NAlert, NButton, NCard, NDatePicker, NEmpty, NInput, NModal, NPopconfirm, NRadio,
  NRadioGroup, NSelect, NSpace,
  NSwitch, NTag, NText, NTimePicker, useMessage,
} from 'naive-ui'
import { computed, onMounted, ref } from 'vue'
import type { ApiError } from '@/api/client'
import { listTeachers } from '@/api/basedata'
import {
  cancelLeave, createLeave, getOwnSubstitute, listLeaveTypes, listLeaves,
  listOwnSubstituteTeachers, updateLeave,
} from '@/api/leaves'
import type { AffectedPeriod, LeaveRequest } from '@/api/leaves'
import { listSemesters, defaultSemester } from '@/api/semesters'
import type { SemesterPick } from '@/api/semesters'
import { publishedSemesters } from '@/api/timetables'
import { useAuthStore } from '@/stores/auth'
import { coverHint, proposedBusyText, proposedStatus, skippedText } from './leaveText'
import OwnSubstituteSwitch from './OwnSubstituteSwitch.vue'

const auth = useAuthStore()
const message = useMessage()

// 組長/主任可代登、可看全校;教師只登記自己的假、只看自己的假單
const canManage = computed(() =>
  auth.hasRole('admin') || auth.hasRole('scheduler') || auth.hasRole('director'))

// 自己找好的代課老師(v1.9.21):學校開放了才出現。none = 由教學組安排;
// listed = 教師名單裡的人(含外聘);other = 不在名單,填姓名
const canSwitchOwn = computed(() => auth.hasRole('admin') || auth.hasRole('scheduler'))
const ownEnabled = ref(false)
const ownTeachers = ref<{ id: number; name: string }[]>([])
const own = ref({
  mode: 'none' as 'none' | 'listed' | 'other',
  teacherId: null as number | null,
  name: '',
  note: '',
})
const ownTeacherOptions = computed(() =>
  ownTeachers.value
    .filter((t) => t.id !== form.value.teacherId)
    .map((t) => ({ label: t.name, value: t.id })))
const ownReady = computed(() =>
  !ownEnabled.value || own.value.mode === 'none'
  || (own.value.mode === 'listed' ? own.value.teacherId !== null : !!own.value.name.trim()))

function resetOwn() {
  own.value = { mode: 'none', teacherId: null, name: '', note: '' }
}
async function loadOwn() {
  if (!sid.value) return
  ownEnabled.value = (await getOwnSubstitute()).enabled
  ownTeachers.value = ownEnabled.value ? await listOwnSubstituteTeachers(sid.value) : []
}
async function onOwnChange() {
  resetOwn()
  await loadOwn()
}
function ownBody() {
  if (!ownEnabled.value || own.value.mode === 'none') return null
  const { mode, teacherId, name, note } = own.value
  return mode === 'listed' ? { teacher_id: teacherId, note } : { name, note }
}

const semesters = ref<SemesterPick[]>([])
const sid = ref<number | null>(null)
const leaveTypes = ref<Record<string, string>>({})
const teachers = ref<{ id: number; name: string }[]>([])
const leaves = ref<LeaveRequest[]>([])
const saving = ref(false)

// 後端的保護性上限(leaves.MAX_LEAVE_ROWS)。剛好取到上限筆數,幾乎必然是被截斷了。
const MAX_LEAVE_ROWS = 1000
const truncated = computed(() => leaves.value.length >= MAX_LEAVE_ROWS)

const form = ref({
  teacherId: null as number | null,
  // 假別沒有預設、一定要選(v1.4.4):先前預設病假,組長登公假沒改到,登記後又改不回來
  leaveType: null as string | null,
  // NDatePicker 給的是 timestamp,送出前才轉成 YYYY-MM-DD
  startDate: null as number | null,
  endDate: null as number | null,
  halfDay: false,
  startTime: null as number | null,
  endTime: null as number | null,
  reason: '',
})

const semesterOptions = computed(() => semesters.value.map((s) => ({ label: s.label, value: s.id })))
const teacherOptions = computed(() => teachers.value.map((t) => ({ label: t.name, value: t.id })))
const typeOptions = computed(() =>
  Object.entries(leaveTypes.value).map(([value, label]) => ({ label, value })))

/** 本機日期,不用 toISOString——那會轉成 UTC,台灣時區的凌晨會倒退一天。 */
function toDate(ts: number | null): string | null {
  if (ts === null) return null
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
function toTime(ts: number | null): string | null {
  if (ts === null) return null
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function reload() {
  if (!sid.value) return
  // 沒有請假的調課(v1.4.5)只在「調代課處理」與「調代課紀錄」出現,不算請假
  leaves.value = (await listLeaves(sid.value)).filter((l) => l.leave_type !== 'swap_only')
  if (canManage.value) {
    teachers.value = await listTeachers(sid.value)
  }
}

async function onSemesterChange(id: number) {
  sid.value = id
  own.value.teacherId = null // 每學期的教師是分開的
  await Promise.all([reload(), loadOwn()])
}

onMounted(async () => {
  leaveTypes.value = await listLeaveTypes()
  semesters.value = canManage.value ? await listSemesters() : await publishedSemesters()
  if (semesters.value.length) await onSemesterChange(defaultSemester(semesters.value).id)
})

const canSubmit = computed(() =>
  !!sid.value && !!form.value.leaveType && !!form.value.startDate && !!form.value.endDate
  && (!canManage.value || !!form.value.teacherId) && ownReady.value)

async function onSubmit() {
  if (!sid.value || !canSubmit.value) return
  saving.value = true
  try {
    const created = await createLeave(sid.value, {
      teacher_id: canManage.value ? form.value.teacherId : null,
      leave_type: form.value.leaveType!,
      start_date: toDate(form.value.startDate)!,
      end_date: toDate(form.value.endDate)!,
      start_time: form.value.halfDay ? toTime(form.value.startTime) : null,
      end_time: form.value.halfDay ? toTime(form.value.endTime) : null,
      reason: form.value.reason,
      proposed: ownBody(),
    })
    const covers = created.homeroom_covers.length
      ? `;導師班需代導 ${created.homeroom_covers.length} 天次,請到「調代課處理」安排`
      : ''
    const skipped = skippedText(created.skipped ?? [])
    message.success(
      (created.affected_count
        ? `已登記,共 ${created.affected_count} 節課受影響`
        : skipped ? '已登記' : '已登記(這段期間沒有課)') + skipped + covers,
      { duration: skipped ? 8000 : 3000 },
    )
    const busy = proposedBusyText(created.proposed_name, created.proposed_busy ?? [])
    if (busy) message.warning(busy, { duration: 15000, closable: true })
    form.value.reason = ''
    resetOwn()
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '登記失敗')
    await loadOwn() // 組長可能剛好關閉了這項功能,讓畫面跟上
  } finally {
    saving.value = false
  }
}

async function onCancel(leave: LeaveRequest) {
  const result = await cancelLeave(leave.id)
  if (result.notified_teachers.length) {
    message.success(`已銷假,已通知 ${result.notified_teachers.join('、')} 取消代課或代導`)
  } else {
    message.success('已銷假')
  }
  await reload()
}

// 修改假單(v1.4.4):只能改假別與事由。已安排代課的計費方式不會跟著變,要到「調代課處理」改
const editLeave = ref<LeaveRequest | null>(null)
const editType = ref('')
const editReason = ref('')
const editSaving = ref(false)
const editHasSubs = computed(() =>
  !!editLeave.value?.affected_periods.some((p) => p.sub_type === 'substitute'))

function openEdit(l: LeaveRequest) {
  editLeave.value = l
  editType.value = l.leave_type
  editReason.value = l.reason
}

async function saveEdit() {
  const l = editLeave.value
  if (!l) return
  editSaving.value = true
  try {
    await updateLeave(l.id, { leave_type: editType.value, reason: editReason.value })
    message.success(editHasSubs.value && editType.value !== l.leave_type
      ? '已修改假別;已安排代課的計費方式沒有變,需要的話請到「調代課處理」修改'
      : '已修改', { duration: 6000 })
    editLeave.value = null
    await reload()
  } catch (e) {
    message.error((e as ApiError).message || '修改失敗')
  } finally {
    editSaving.value = false
  }
}

// 已取消不該和「待處理」一樣搶眼——組長掃過這張表時,要一眼看出還有幾節沒人處理。
// (Naive 的 type="default" 在此情境仍沿用前一次的主題色,索性不用 tag。)
const STATUS_TAG: Record<AffectedPeriod['status'], { type: string; label: string }> = {
  pending: { type: 'warning', label: '待處理' },
  resolved: { type: 'info', label: '已確認' },
  completed: { type: 'success', label: '已完成' },
  cancelled: { type: 'default', label: '已取消' },
}

const WEEKDAYS = ['週日', '週一', '週二', '週三', '週四', '週五', '週六']

/** 「2026-11-11(週三)」——沒有星期,教學組長無從一眼看出為什麼跨了六天卻只有一天有課。 */
function withWeekday(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${iso}(${WEEKDAYS[new Date(y, m - 1, d).getDay()]})`
}

function rangeText(l: LeaveRequest): string {
  if (l.start_date !== l.end_date) {
    return `${withWeekday(l.start_date)} ~ ${withWeekday(l.end_date)}`
  }
  if (l.start_time || l.end_time) {
    const from = l.start_time?.slice(0, 5) ?? '上課起'
    const to = l.end_time?.slice(0, 5) ?? '放學'
    return `${withWeekday(l.start_date)} ${from}~${to}`
  }
  return `${withWeekday(l.start_date)} 整天`
}
</script>

<template>
  <n-space vertical size="large">
    <n-space align="center">
      <h2 style="margin: 0">請假登記</h2>
      <n-select
        :value="sid" :options="semesterOptions" style="width: 220px"
        placeholder="選擇學期" @update:value="onSemesterChange"
      />
    </n-space>

    <n-empty v-if="!sid" description="尚無可登記請假的學期" />

    <template v-else>
      <own-substitute-switch v-if="canSwitchOwn" :enabled="ownEnabled" @change="onOwnChange" />

      <n-card :title="canManage ? '登記請假(可代教師登記)' : '登記我的請假'" size="small">
        <n-space vertical>
          <n-space align="center" :wrap="true">
            <template v-if="canManage">
              <n-text>教師</n-text>
              <n-select
                v-model:value="form.teacherId" :options="teacherOptions" filterable
                style="width: 160px" placeholder="選擇教師" data-testid="lv-teacher"
              />
            </template>
            <n-text>假別</n-text>
            <n-select
              v-model:value="form.leaveType" :options="typeOptions" placeholder="請選擇"
              style="width: 170px" data-testid="lv-type"
            />
            <n-text>起</n-text>
            <n-date-picker v-model:value="form.startDate" type="date" data-testid="lv-start" />
            <n-text>訖</n-text>
            <n-date-picker v-model:value="form.endDate" type="date" data-testid="lv-end" />
          </n-space>

          <n-space align="center">
            <n-switch v-model:value="form.halfDay" data-testid="lv-halfday" />
            <n-text>指定時間(半天假)</n-text>
            <template v-if="form.halfDay">
              <n-time-picker
                v-model:value="form.startTime" format="HH:mm" data-testid="lv-start-time"
              />
              <n-text>~</n-text>
              <n-time-picker
                v-model:value="form.endTime" format="HH:mm" data-testid="lv-end-time"
              />
            </template>
          </n-space>

          <n-input
            v-model:value="form.reason" maxlength="200"
            :placeholder="form.leaveType === 'other' ? '事由(選「其他」時必填,例如:捐贈骨髓假)' : '事由(選填)'"
            data-testid="lv-reason"
          />

          <div v-if="ownEnabled" data-testid="lv-own">
            <n-space vertical size="small">
              <n-space align="center">
                <n-text id="lv-own-label">是否已找好代課老師</n-text>
                <n-radio-group v-model:value="own.mode" aria-labelledby="lv-own-label">
                  <n-space>
                    <n-radio value="none" data-testid="lv-own-none">否,由教學組安排</n-radio>
                    <n-radio value="listed" data-testid="lv-own-listed">
                      是,在教師名單內(含外聘)
                    </n-radio>
                    <n-radio value="other" data-testid="lv-own-other">是,不在名單內</n-radio>
                  </n-space>
                </n-radio-group>
              </n-space>
              <template v-if="own.mode !== 'none'">
                <n-space align="center">
                  <n-select
                    v-if="own.mode === 'listed'" v-model:value="own.teacherId"
                    :options="ownTeacherOptions" filterable placeholder="選擇代課老師"
                    style="width: 180px" data-testid="lv-own-teacher"
                  />
                  <n-input
                    v-else v-model:value="own.name" maxlength="64" placeholder="代課老師姓名"
                    style="width: 180px" data-testid="lv-own-name"
                  />
                  <n-input
                    v-model:value="own.note" maxlength="200" style="width: 420px"
                    placeholder="說明(選填),例如聯絡方式、哪幾節由誰代" data-testid="lv-own-note"
                  />
                </n-space>
                <n-text type="warning" data-testid="lv-own-hint">
                  這裡填的是人選,要等教學組確認、指派後才算安排好。
                  <template v-if="own.mode === 'other'">
                    不在名單內的老師,請另外把代課需要的文件交到教學組。
                  </template>
                </n-text>
              </template>
            </n-space>
          </div>
          <n-text depth="3">
            受影響節次依「已發布課表」自動展開;週末與沒有課的日子不會列入。
          </n-text>
          <div>
            <n-button
              type="primary" :loading="saving" :disabled="!canSubmit"
              data-testid="lv-submit" @click="onSubmit"
            >
              登記請假
            </n-button>
          </div>
        </n-space>
      </n-card>

      <n-alert v-if="truncated" type="warning" :bordered="false" data-testid="lv-truncated">
        只顯示最新的 {{ MAX_LEAVE_ROWS }} 張假單,更早的未列出;要查更早的請到「調代課紀錄」以日期區間查詢。
      </n-alert>

      <n-empty v-if="!leaves.length" description="尚無請假紀錄" />
      <n-card
        v-for="l in leaves" :key="l.id" size="small" data-testid="lv-card"
        :title="`${l.teacher_name} · ${l.leave_type_label} · ${rangeText(l)}`"
      >
        <template #header-extra>
          <n-space align="center">
            <n-tag v-if="l.status === 'cancelled'" type="default" size="small">已銷假</n-tag>
            <n-tag v-else type="warning" size="small" data-testid="lv-pending">
              待處理 {{ l.pending_count }} 節
            </n-tag>
            <n-tag
              v-if="l.status !== 'cancelled' && l.homeroom_covers.length" type="warning"
              size="small" data-testid="lv-cover-pending"
            >
              待代導 {{ l.cover_pending_count }} 天
            </n-tag>
            <n-button
              v-if="canManage && l.status === 'registered'" size="small" tertiary
              data-testid="lv-edit" @click="openEdit(l)"
            >
              修改
            </n-button>
            <n-popconfirm v-if="l.status === 'registered'" @positive-click="onCancel(l)">
              <template #trigger>
                <n-button size="small" tertiary type="error" data-testid="lv-cancel">銷假</n-button>
              </template>
              銷假將取消所有受影響節次的處置與代導,已被指派的代課、代導教師會收到取消通知。確定?
            </n-popconfirm>
          </n-space>
        </template>

        <n-space vertical size="small">
          <n-text v-if="l.reason" depth="3">事由:{{ l.reason }}</n-text>
          <n-text v-if="l.proposed_name" data-testid="lv-proposed">
            自己找好的代課老師:{{ l.proposed_name }}
            <n-text :type="l.pending_count && l.status !== 'cancelled' ? 'warning' : 'default'">
              ({{ proposedStatus(l) }})
            </n-text>
            <n-text v-if="l.proposed_note" depth="3"> · {{ l.proposed_note }}</n-text>
          </n-text>
          <n-alert v-if="!l.affected_count" type="info" :bordered="false">
            這段期間沒有要處理的課(週末、課表尚未發布,或這些課已經在別筆調課、假單裡處理)
          </n-alert>
          <table v-else class="data-table" data-testid="lv-affected">
            <thead>
              <tr><th>日期</th><th>節次</th><th>班級</th><th>科目</th><th>場地</th><th>狀態</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in l.affected_periods" :key="p.id">
                <td>{{ withWeekday(p.date) }}</td>
                <td>{{ p.period_name }}</td>
                <td>{{ p.class_names }}</td>
                <td>{{ p.subject_name }}</td>
                <td>{{ p.room_name || '—' }}</td>
                <td>
                  <n-text v-if="p.status === 'cancelled'" depth="3" data-testid="lv-status">
                    已取消
                  </n-text>
                  <n-tag
                    v-else size="small" data-testid="lv-status"
                    :type="STATUS_TAG[p.status].type as never"
                  >
                    {{ STATUS_TAG[p.status].label }}
                  </n-tag>
                  <n-text v-if="p.handler_name" depth="3"> · {{ p.handler_name }}</n-text>
                </td>
              </tr>
            </tbody>
          </table>
          <n-text v-if="l.homeroom_covers.length" data-testid="lv-covers">
            代導:{{ [...new Set(l.homeroom_covers.map((c) => c.class_name))].join('、') }}
            共 {{ l.homeroom_covers.length }} 天次
            <n-text depth="3" data-testid="lv-covers-hint">({{ coverHint(l) }})</n-text>
          </n-text>
          <n-text depth="3">登記人:{{ l.created_by_name }}</n-text>
        </n-space>
      </n-card>
    </template>

    <n-modal
      :show="!!editLeave" preset="card" style="max-width: 480px" data-testid="lv-edit-modal"
      :title="`修改假單:${editLeave?.teacher_name ?? ''}`" @update:show="editLeave = null"
    >
      <n-space vertical>
        <n-text depth="3">
          只能修改假別與事由。日期或時間登記錯了,請銷假後重新登記(已經上過的課不能用這個方式)。
        </n-text>
        <n-space align="center">
          <n-text style="min-width: 40px">假別</n-text>
          <n-select
            v-model:value="editType" :options="typeOptions" style="width: 160px"
            data-testid="lv-edit-type"
          />
        </n-space>
        <n-input
          v-model:value="editReason" maxlength="200"
          :placeholder="editType === 'other' ? '事由(選「其他」時必填)' : '事由(選填)'"
          data-testid="lv-edit-reason"
        />
        <n-alert
          v-if="editHasSubs && editLeave && editType !== editLeave.leave_type"
          type="warning" :bordered="false" data-testid="lv-edit-billing-hint"
        >
          已安排的代課,計費方式<strong>不會自動變更</strong>;需要的話請到「調代課處理」,
          按假單右上角的「修改計費方式」一併修改。
        </n-alert>
        <n-space justify="end">
          <n-button @click="editLeave = null">取消</n-button>
          <n-button
            type="primary" :loading="editSaving" data-testid="lv-edit-save" @click="saveEdit"
          >
            儲存
          </n-button>
        </n-space>
      </n-space>
    </n-modal>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td {
  border: 1px solid var(--n-border-color, #e0e0e0); padding: 6px 10px; text-align: left;
}
.data-table th { background: rgba(128, 128, 128, 0.08); font-weight: 600; }
</style>
