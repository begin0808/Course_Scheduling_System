<script setup lang="ts">
import {
  NAlert, NButton, NCheckbox, NList, NListItem, NRadioButton, NRadioGroup, NSpace, NText, NUpload,
  useMessage,
} from 'naive-ui'
import type { UploadFileInfo } from 'naive-ui'
import { computed, ref } from 'vue'
import { ENTITY_LABELS, downloadTemplate, uploadImport } from '@/api/imports'
import type { ImportEntity, ImportResult } from '@/api/imports'
import InitialPasswords from '@/components/InitialPasswords.vue'

const props = defineProps<{ semesterId: number }>()
const emit = defineEmits<{ imported: [] }>()
const message = useMessage()

const entity = ref<ImportEntity>('subjects')
const createAccounts = ref(false)
// 既有教師改為更新而非報錯:每學年職務異動要改幾十位老師(使用者回報 #18)
const updateExisting = ref(false)
const selectedFile = ref<File | null>(null)
const uploading = ref(false)
const result = ref<ImportResult | null>(null)
// 匯入時建立的教師帳號與系統產生的初始密碼(v1.6.0):每位老師不同,只顯示這一次
const accountsShow = ref(false)

const isTeacher = computed(() => entity.value === 'teachers')
const isTimetable = computed(() => entity.value === 'timetable')

async function onDownload() {
  try {
    await downloadTemplate(entity.value)
  } catch {
    message.error('範本下載失敗')
  }
}

function onFileChange(data: { fileList: UploadFileInfo[] }) {
  selectedFile.value = data.fileList[0]?.file ?? null
  result.value = null
}

async function onUpload() {
  if (!selectedFile.value) {
    message.warning('請先選擇檔案')
    return
  }
  uploading.value = true
  result.value = null
  try {
    const r = await uploadImport(
      entity.value, props.semesterId, selectedFile.value,
      isTeacher.value && createAccounts.value,
      isTeacher.value && updateExisting.value,
    )
    result.value = r
    if (r.accounts?.length) accountsShow.value = true
    if (r.errors.length === 0) {
      message.success(isTimetable.value
        ? `排入 ${r.imported} 節課`
        : r.updated
          ? `成功新增 ${r.imported} 筆、更新 ${r.updated} 筆`
          : `成功匯入 ${r.imported} 筆`)
      emit('imported')
    } else {
      message.error('匯入未完成,請修正錯誤後重試')
    }
  } catch (e) {
    message.error((e as Error).message || '匯入失敗')
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <n-space vertical size="large" style="max-width: 640px">
    <n-alert type="info" :show-icon="true">
      匯入步驟:① 選擇資料類型 → ② 下載範本並填寫(第 4 列起填;沒改過的說明列、範例列會自動略過)→ ③ 上傳。
      任一列有誤將全部不匯入,並列出錯誤列號。
    </n-alert>

    <n-space vertical>
      <n-text strong>① 資料類型</n-text>
      <n-radio-group v-model:value="entity">
        <n-radio-button v-for="(label, key) in ENTITY_LABELS" :key="key" :value="key">
          {{ label }}
        </n-radio-button>
      </n-radio-group>
    </n-space>

    <n-space vertical>
      <n-text strong>② 下載範本</n-text>
      <n-button @click="onDownload">下載「{{ ENTITY_LABELS[entity] }}」範本</n-button>
      <n-alert v-if="isTimetable" type="default" :show-icon="false" data-testid="import-timetable-hint">
        學期中才開始用系統、課表已經排好時使用。先匯入科目、教師、班級(場地在「場地」頁建立),
        再把原本的課表整理成一節一列:班級、星期、節次、科目、教師。節次填第幾節的數字(早自習、午休不算)
        或節次表上的名稱都可以。<br>
        匯入後會建立一份新的草稿、課全部鎖定,配課自動產生;同一班同一節有兩筆以上(跑班、分組)
        會先略過並列出來。到「排課工作台」檢查沒問題再發布。
      </n-alert>
    </n-space>

    <n-space vertical>
      <n-text strong>③ 上傳填好的檔案</n-text>
      <n-checkbox v-if="isTeacher" v-model:checked="createAccounts">
        同時建立教師登入帳號(每位老師各自產生初始密碼,匯入後列出清單;首次登入需更改)
      </n-checkbox>
      <n-checkbox v-if="isTeacher" v-model:checked="updateExisting" data-testid="import-update">
        既有教師改為更新資料(以姓名＋身分末四碼比對)
      </n-checkbox>
      <n-text v-if="isTeacher && updateExisting" depth="3" style="font-size: 13px">
        只覆蓋有填的欄位,空白保留原值;行政職稱填「無」代表卸任,數字欄要歸零請填 0。
        既有教師的登入帳號不會在這裡建立。
      </n-text>
      <n-upload :max="1" :default-upload="false" accept=".xlsx" @change="onFileChange">
        <n-button>選擇檔案</n-button>
      </n-upload>
      <n-button type="primary" :loading="uploading" :disabled="!selectedFile" @click="onUpload">
        開始匯入
      </n-button>
    </n-space>

    <n-alert v-if="result && result.errors.length === 0" type="success" data-testid="import-ok">
      <template v-if="result.updated">
        新增 {{ result.imported }} 筆、更新 {{ result.updated }} 筆。
      </template>
      <template v-else-if="isTimetable">排入 {{ result.imported }} 節課,詳細情形見下方說明。</template>
      <template v-else>成功匯入 {{ result.imported }} 筆資料。</template>
      <template v-if="result.accounts?.length">
        建立了 {{ result.accounts.length }} 個登入帳號,
        <a href="#" data-testid="import-accounts-open" @click.prevent="accountsShow = true">查看初始密碼清單</a>
        (離開這一頁後就查不到了)。
      </template>
    </n-alert>
    <n-alert
      v-if="result?.notes?.length" type="info" :show-icon="true" data-testid="import-notes"
    >
      <div v-for="(note, i) in result.notes" :key="i">{{ note }}</div>
    </n-alert>
    <initial-passwords
      v-if="result?.accounts?.length" v-model:show="accountsShow" :accounts="result.accounts"
      title="教師帳號初始密碼(只顯示這一次)"
    />
    <n-alert v-if="result && result.errors.length > 0" type="error" title="匯入失敗(資料庫未寫入)">
      <n-list>
        <n-list-item v-for="(err, i) in result.errors" :key="i">
          <n-text>{{ err }}</n-text>
        </n-list-item>
      </n-list>
    </n-alert>
  </n-space>
</template>
