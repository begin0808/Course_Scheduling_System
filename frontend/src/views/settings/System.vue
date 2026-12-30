<script setup lang="ts">
import {
  NAlert, NButton, NCard, NInput, NInputNumber, NPopconfirm, NSpace, NTag, NText,
  NUpload,
  useDialog, useMessage,
} from 'naive-ui'
import type { UploadCustomRequestOptions } from 'naive-ui'
import { computed, h, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { ApiError } from '@/api/client'
import {
  createBackup, deleteBackup, downloadBackup, listBackups, restoreBackup, restoreUpload,
} from '@/api/backups'
import type { Backup, RestoreResult } from '@/api/backups'
import {
  demoDataStatus, getSchedulingSettings, getSchoolSettings, loadDemoData,
  saveSchedulingSettings, saveSchoolSettings,
} from '@/api/assignments'
import { getSmtp, saveSmtp, testSmtp } from '@/api/notifications'
import { getPatrolSettings, savePatrolSettings } from '@/api/substitutionLog'
import {
  RELEASES_URL, UPGRADE_GUIDE_URL, dismissUpgradeNotice, getUpdateStatus, getUpgradeNotice,
} from '@/api/system'
import type { UpdateStatus, UpgradeNotice } from '@/api/system'
import { resetWizard } from '@/api/wizard'
import { useAuthStore } from '@/stores/auth'
import { useWizardStore } from '@/stores/wizard'

const router = useRouter()
const message = useMessage()
const dialog = useDialog()
const wizard = useWizardStore()
const auth = useAuthStore()

const isAdmin = () => auth.hasRole('admin')

// ── 系統版本與新版本提醒 ──
const update = ref<UpdateStatus | null>(null)
const checkingUpdate = ref(false)

function twTime(iso: string): string {
  if (!iso) return ''
  return new Date(iso).toLocaleString('zh-TW', { hour12: false })
}

async function loadUpdate(refresh = false) {
  checkingUpdate.value = true
  try {
    update.value = await getUpdateStatus(refresh)
    if (refresh && update.value.error) message.warning(update.value.error)
    else if (refresh) {
      message.success(update.value.update_available
        ? `有新版本 ${update.value.latest}` : '目前已是最新版本')
    }
  } catch (e) {
    message.error((e as ApiError).message || '無法取得版本資訊')
  } finally {
    checkingUpdate.value = false
  }
}

// ── 結構升級後的一次性提示(v1.3.0):升級前自動備份了哪一份 ──
const upgradeNotice = ref<UpgradeNotice | null>(null)
async function loadUpgradeNotice() {
  try {
    upgradeNotice.value = await getUpgradeNotice()
  } catch {
    upgradeNotice.value = null // 舊資料或權限問題:不顯示即可,不影響其他功能
  }
}
async function onDismissUpgradeNotice() {
  await dismissUpgradeNotice()
  upgradeNotice.value = null
}

// ── 備份與還原 ──
const backups = ref<Backup[]>([])
const busy = ref(false)

function humanSize(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

async function reloadBackups() {
  if (!isAdmin()) return
  backups.value = await listBackups()
}

async function onCreateBackup() {
  busy.value = true
  try {
    await createBackup()
    message.success('已建立備份')
    await reloadBackups()
  } catch (e) {
    message.error((e as ApiError).message || '備份失敗')
  } finally {
    busy.value = false
  }
}

async function onDeleteBackup(name: string) {
  await deleteBackup(name)
  message.success('已刪除備份')
  await reloadBackups()
}

async function redirectToLogin() {
  await auth.logout().catch(() => {})
  router.push({ name: 'login' })
}

async function afterRestore(r: RestoreResult) {
  // 還原後所有 session 已失效,需重新登入。若有可忽略的警告,先以對話框讓管理員看見
  // (訊息在導向登入頁後會消失,警告不能只用一閃即逝的 toast)。
  if (r.warnings.length > 0) {
    dialog.warning({
      title: '還原完成,但有可忽略的警告',
      content: () => h('div', [
        h('p', `現狀已備份為 ${r.presafe_backup}。以下警告不影響資料,通常為跨版本的設定參數:`),
        ...r.warnings.map((w) => h('p', { style: 'font-size:12px;color:#999;margin:4px 0' }, w)),
      ]),
      positiveText: '知道了,重新登入',
      maskClosable: false,
      onPositiveClick: redirectToLogin,
      onClose: redirectToLogin,
    })
    return
  }
  message.success(`還原完成(現狀已備份為 ${r.presafe_backup}),請重新登入`)
  await redirectToLogin()
}

async function onRestore(name: string) {
  busy.value = true
  try {
    const r = await restoreBackup(name)
    await afterRestore(r)
  } catch (e) {
    message.error((e as ApiError).message || '還原失敗')
  } finally {
    busy.value = false
  }
}

async function onUploadRestore({ file, onFinish, onError }: UploadCustomRequestOptions) {
  busy.value = true
  try {
    const r = await restoreUpload(file.file as File)
    onFinish()
    await afterRestore(r)
  } catch (e) {
    onError()
    message.error((e as Error).message || '上傳還原失敗')
  } finally {
    busy.value = false
  }
}

// 密碼欄位沒填用 null 表示(v1.7.0,數發部源碼檢測「空字串密碼」);沒填就沿用已存的密碼
const smtp = ref({
  host: '', port: 587, user: '', password: null as string | null, sender: '', sender_name: '',
})
const configured = ref(false)
const hasPassword = ref(false)
const savingSmtp = ref(false)
// 寄測試信(v1.5.1):用「已儲存」的設定寄,所以畫面上改了還沒儲存時不能按,免得測到舊設定
const savedSmtp = ref('')
const smtpKey = () => JSON.stringify({ ...smtp.value, password: null })
const smtpDirty = computed(() => smtpKey() !== savedSmtp.value || !!smtp.value.password)
const testTo = ref('')
const testingSmtp = ref(false)
const testResult = ref<{ ok: boolean, text: string } | null>(null)

const maxOvertime = ref(8)
const savingScheduling = ref(false)

const schoolName = ref('')

// ── 巡堂表的記錄說明(各校的代碼不同)──
const patrolLegend = ref('')
const savingPatrol = ref(false)
async function onSavePatrol() {
  savingPatrol.value = true
  try {
    // 留空送出 = 恢復預設;後端會回傳實際生效的文字
    patrolLegend.value = (await savePatrolSettings({ legend: patrolLegend.value })).legend
    message.success('已儲存巡堂表設定')
  } catch (e) {
    message.error((e as ApiError).message || '儲存失敗')
  } finally {
    savingPatrol.value = false
  }
}
const savingSchool = ref(false)

async function onSaveSchool() {
  if (!schoolName.value.trim()) { message.warning('請輸入校名'); return }
  savingSchool.value = true
  try {
    schoolName.value = (await saveSchoolSettings({ school_name: schoolName.value })).school_name
    message.success('已更新校名')
  } catch (e) {
    message.error((e as ApiError).message || '儲存失敗')
  } finally {
    savingSchool.value = false
  }
}

onMounted(async () => {
  if (!isAdmin()) return
  // 查新版本可能要連外等幾秒,不擋住其他設定載入
  void loadUpdate()
  void loadUpgradeNotice()
  const s = await getSmtp()
  smtp.value = {
    host: s.host, port: s.port, user: s.user, password: null,
    sender: s.sender, sender_name: s.sender_name,
  }
  savedSmtp.value = smtpKey()
  configured.value = s.configured
  hasPassword.value = s.has_password
  maxOvertime.value = (await getSchedulingSettings()).max_overtime
  schoolName.value = (await getSchoolSettings()).school_name
  patrolLegend.value = (await getPatrolSettings()).legend
  const demo = await demoDataStatus()
  demoAvailable.value = demo.available
  demoReason.value = demo.reason
  demoSchool.value = demo.school_name
  await reloadBackups()
})

// ── 示範資料 ──
const demoAvailable = ref(false)
const demoReason = ref('')
const demoSchool = ref('')
const loadingDemo = ref(false)

async function onLoadDemo() {
  loadingDemo.value = true
  try {
    const r = await loadDemoData()
    schoolName.value = r.school_name
    demoAvailable.value = false
    demoReason.value = '示範資料已載入。'
    message.success(
      `已建立 ${r.classes} 班、${r.teachers} 位教師、${r.assignments} 筆配課`
      + `(共 ${r.total_periods} 節)。可以到「自動排課」試跑了。`,
      { duration: 8000 },
    )
  } catch (e) {
    message.error((e as ApiError).message || '載入失敗')
  } finally {
    loadingDemo.value = false
  }
}

async function onSaveScheduling() {
  savingScheduling.value = true
  try {
    const s = await saveSchedulingSettings({ max_overtime: maxOvertime.value })
    maxOvertime.value = s.max_overtime
    message.success('已儲存排課設定')
  } catch (e) {
    message.error((e as ApiError).message || '儲存失敗')
  } finally {
    savingScheduling.value = false
  }
}

async function onSaveSmtp() {
  savingSmtp.value = true
  try {
    const s = await saveSmtp(smtp.value)
    configured.value = s.configured
    hasPassword.value = s.has_password
    smtp.value.password = null
    // 後端會整理空白,也會把「名稱 <信箱>」拆成兩欄,用存好的值更新畫面
    smtp.value.sender = s.sender
    smtp.value.sender_name = s.sender_name
    savedSmtp.value = smtpKey()
    testResult.value = null
    message.success('已儲存 SMTP 設定')
  } catch (e) {
    message.error((e as ApiError).message || '儲存失敗')
  } finally {
    savingSmtp.value = false
  }
}

async function onTestSmtp() {
  // Enter 也會觸發,條件要和按鈕的 disabled 一致
  if (testingSmtp.value || !configured.value || smtpDirty.value || !testTo.value.trim()) return
  testingSmtp.value = true
  testResult.value = null
  try {
    const r = await testSmtp(testTo.value.trim())
    testResult.value = { ok: true, text: `已寄出測試信到 ${r.to},請到信箱確認(也看一下垃圾郵件匣)。` }
  } catch (e) {
    testResult.value = { ok: false, text: (e as ApiError).message || '寄送失敗' }
  } finally {
    testingSmtp.value = false
  }
}

async function onResetWizard() {
  await resetWizard()
  await wizard.fetch()
  message.success('已重新啟動設定精靈')
  router.push({ name: 'wizard' })
}
</script>

<template>
  <n-space vertical size="large">
    <h1 style="margin: 0">系統管理</h1>

    <n-card v-if="isAdmin()" title="系統版本" data-testid="version-card">
      <n-space vertical>
        <n-alert
          v-if="upgradeNotice" :type="upgradeNotice.error ? 'error' : 'success'"
          :title="`系統已升級到 ${upgradeNotice.version}(${upgradeNotice.at})`"
          data-testid="upgrade-notice"
        >
          <template v-if="!upgradeNotice.error">
            升級時資料庫結構有變更,系統在升級前已<b>自動備份</b>:<code>{{ upgradeNotice.backup }}</code>。
            這份備份在下方「資料備份與還原」的清單裡(標示「升級前自動備份」),不會被每日備份輪替刪除。
            若要退回舊版,請先用這份備份還原,再照升級指南把版本號改回舊版。
          </template>
          <template v-else>
            升級前的<b>自動備份沒有成功</b>({{ upgradeNotice.error }}),系統已照常升級、可以正常使用。
            建議現在就按下方「立即備份」留一份。若要退回舊版,可用升級前一晚的每日自動備份還原,
            或照升級指南的「退回指令」操作。
          </template>
          <div style="margin-top: 6px">
            <a :href="UPGRADE_GUIDE_URL" target="_blank" rel="noopener">升級指南</a>
            ・
            <n-button text type="primary" data-testid="upgrade-notice-dismiss" @click="onDismissUpgradeNotice">
              知道了
            </n-button>
          </div>
        </n-alert>
        <n-space align="center">
          <n-text style="width: 72px">目前版本</n-text>
          <n-tag :type="update?.update_available ? 'warning' : 'success'" data-testid="version-current">
            {{ update?.current ?? '讀取中…' }}
          </n-tag>
          <template v-if="update?.enabled && update.latest">
            <n-text depth="3" style="margin-left: 12px">最新正式版</n-text>
            <n-tag data-testid="version-latest">{{ update.latest }}</n-tag>
          </template>
        </n-space>

        <n-alert
          v-if="update?.update_available" type="warning" :bordered="false"
          data-testid="version-update"
        >
          有新版本 <b>{{ update.latest }}</b> 可以升級。到主機桌面點兩下「升級排課系統」
          (Linux 或 NAS 在安裝資料夾執行 <code>bash upgrade.sh</code>),升級程式會先備份,
          升級失敗可以退回原本的版本。也可以照升級指南手動升級。系統不會自動升級。
          <div style="margin-top: 6px">
            <a :href="update.latest_url || RELEASES_URL" target="_blank" rel="noopener">這一版更新了什麼</a>
            ・
            <a :href="UPGRADE_GUIDE_URL" target="_blank" rel="noopener">升級指南</a>
          </div>
        </n-alert>
        <n-alert
          v-else-if="update?.enabled && update.latest && update.current !== 'dev'
            && !update.current.startsWith('main')"
          type="success" :bordered="false" data-testid="version-uptodate"
        >
          目前已是最新版本。
        </n-alert>
        <n-alert
          v-if="update?.enabled && update.error" type="info" :bordered="false"
          data-testid="version-error"
        >
          {{ update.error }}。不影響系統任何功能;可到
          <a :href="RELEASES_URL" target="_blank" rel="noopener">GitHub Releases</a> 自行查看最新版本。
        </n-alert>
        <n-text v-if="update && !update.enabled" depth="3" data-testid="version-disabled">
          新版本檢查已關閉(<code>.env</code> 設定 <code>UPDATE_CHECK_ENABLED=false</code>)。
        </n-text>

        <n-space v-if="update?.enabled" align="center">
          <n-button
            size="small" :loading="checkingUpdate" data-testid="version-check"
            @click="loadUpdate(true)"
          >
            立即檢查
          </n-button>
          <n-text v-if="update.checked_at" depth="3" style="font-size: 13px">
            上次檢查:{{ twTime(update.checked_at) }}(每天自動檢查一次,只讀取 GitHub 公開的版本資訊,不會傳出學校資料)
          </n-text>
        </n-space>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin()" title="學校資訊" data-testid="school-card">
      <n-space vertical>
        <n-text depth="3">
          校名會顯示在介面、匯出的課表(Excel / PDF / PNG)、代課通知信與 A4 公告單上。
          改完立即生效,不需重新啟動。
        </n-text>
        <n-space align="center">
          <n-text style="width: 72px">校名</n-text>
          <n-input
            v-model:value="schoolName" placeholder="如:臺南市市立敦品國中"
            style="width: 280px" data-testid="school-name"
          />
          <n-button
            type="primary" :loading="savingSchool" data-testid="school-save"
            @click="onSaveSchool"
          >
            儲存
          </n-button>
        </n-space>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin() && demoAvailable" title="示範資料" data-testid="demo-card">
      <n-space vertical>
        <n-text depth="3">
          一鍵建立一所完整的示範國中「{{ demoSchool || '示範國中' }}」,讓你不必先手 key
          資料就能試用全部功能:三個年級共 18 班(701~706、801~806、901~906)、
          48 位教師(含導師、兼行政、外聘)、24 個分科科目、384 筆配課,
          以及專科教室與場地。建好後可直接到「自動排課」試跑。
        </n-text>
        <n-alert type="warning" :show-icon="false">
          僅限「全新、尚未建立任何學期」的系統。示範資料是虛構的,
          <strong>請勿在正式使用的系統上載入</strong>。
        </n-alert>
        <div>
          <n-button
            type="primary" :loading="loadingDemo"
            data-testid="demo-load" @click="onLoadDemo"
          >
            載入示範資料
          </n-button>
        </div>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin()" title="通知信件(SMTP)" data-testid="smtp-card">
      <n-space vertical>
        <n-space align="center">
          <n-text depth="3">
            設定後,調代課通知除站內外會加寄 Email;未設定時系統照常運作,僅站內通知。
          </n-text>
          <n-tag :type="configured ? 'success' : 'default'" data-testid="smtp-status">
            {{ configured ? '已設定' : '未設定' }}
          </n-tag>
        </n-space>
        <n-space align="center" :wrap="true">
          <n-text style="width: 72px">主機</n-text>
          <n-input
            v-model:value="smtp.host" placeholder="smtp.example.com" style="width: 220px"
            data-testid="smtp-host"
          />
          <n-text>連接埠</n-text>
          <n-input-number
            v-model:value="smtp.port" :min="1" :max="65535" style="width: 110px"
            data-testid="smtp-port"
          />
          <n-text depth="3" data-testid="smtp-encryption">
            {{ smtp.port === 465 ? '465 埠:SMTPS 加密' : 'STARTTLS 加密' }}(一律加密並驗證伺服器憑證)
          </n-text>
        </n-space>
        <n-space align="center" :wrap="true">
          <n-text style="width: 72px">寄件人名稱</n-text>
          <n-input
            v-model:value="smtp.sender_name" placeholder="(選填)例如:教務處" :maxlength="64"
            style="width: 220px" data-testid="smtp-sender-name"
          />
          <n-text>寄件人 Email</n-text>
          <n-input
            v-model:value="smtp.sender" placeholder="noreply@school.edu.tw"
            style="width: 220px" data-testid="smtp-sender"
          />
        </n-space>
        <n-text depth="3" style="font-size: 13px">
          收件人看到的寄件人是「寄件人名稱」,沒填就顯示 Email。用 Gmail 寄信時,寄件人 Email 請填和帳號相同的信箱。
        </n-text>
        <n-space align="center" :wrap="true">
          <n-text style="width: 72px">帳號</n-text>
          <n-input v-model:value="smtp.user" placeholder="(選填)" style="width: 160px" />
          <n-text>密碼</n-text>
          <n-input
            v-model:value="smtp.password" type="password"
            :placeholder="hasPassword ? '(已設定,留空不變更)' : '(選填)'" style="width: 160px"
          />
        </n-space>
        <div>
          <n-button
            type="primary" :loading="savingSmtp" data-testid="smtp-save" @click="onSaveSmtp"
          >
            儲存 SMTP 設定
          </n-button>
        </div>
        <n-space align="center" :wrap="true">
          <n-text style="width: 72px">寄測試信</n-text>
          <n-input
            v-model:value="testTo" placeholder="收件人 Email" style="width: 260px"
            data-testid="smtp-test-to" @keyup.enter="onTestSmtp"
          />
          <n-button
            :loading="testingSmtp" :disabled="!configured || smtpDirty || !testTo.trim()"
            data-testid="smtp-test" @click="onTestSmtp"
          >
            寄測試信
          </n-button>
          <n-text v-if="!configured" depth="3" style="font-size: 13px">先填主機與寄件人 Email 並儲存,才能寄測試信</n-text>
          <n-text v-else-if="smtpDirty" depth="3" style="font-size: 13px" data-testid="smtp-test-dirty">
            設定有修改,請先儲存再寄測試信
          </n-text>
        </n-space>
        <n-alert
          v-if="testResult" :type="testResult.ok ? 'success' : 'error'" :show-icon="true"
          data-testid="smtp-test-result"
        >
          {{ testResult.text }}
        </n-alert>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin()" title="資料備份與還原" data-testid="backup-card">
      <n-space vertical>
        <n-space align="center">
          <n-text depth="3">
            每日凌晨自動備份(保留 30 份);也可立即備份、下載保存,或上傳備份檔還原。
            還原前系統會自動先備份現狀,還原後所有人需重新登入。
          </n-text>
        </n-space>
        <n-space align="center">
          <n-button
            type="primary" :loading="busy" data-testid="backup-now" @click="onCreateBackup"
          >
            立即備份
          </n-button>
          <n-upload
            :custom-request="onUploadRestore" :show-file-list="false" accept=".dump"
            :disabled="busy"
          >
            <n-button :disabled="busy" data-testid="backup-upload">上傳備份檔並還原</n-button>
          </n-upload>
        </n-space>

        <n-text v-if="!backups.length" depth="3">尚無備份。</n-text>
        <table v-else class="data-table" data-testid="backup-table">
          <thead>
            <tr><th>時間</th><th>來源</th><th>大小</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="b in backups" :key="b.name" data-testid="backup-row">
              <td>{{ new Date(b.created_at).toLocaleString('zh-TW', { hour12: false }) }}</td>
              <td><n-tag size="small">{{ b.reason_label }}</n-tag></td>
              <td>{{ humanSize(b.size_bytes) }}</td>
              <td>
                <n-space size="small">
                  <n-button size="tiny" @click="downloadBackup(b.name)">下載</n-button>
                  <n-popconfirm @positive-click="() => onRestore(b.name)">
                    <template #trigger>
                      <n-button size="tiny" type="warning" data-testid="backup-restore">
                        還原
                      </n-button>
                    </template>
                    還原將覆蓋目前所有資料(現狀會先自動備份),確定?
                  </n-popconfirm>
                  <n-popconfirm @positive-click="() => onDeleteBackup(b.name)">
                    <template #trigger>
                      <n-button size="tiny" tertiary>刪除</n-button>
                    </template>
                    確定刪除此備份?
                  </n-popconfirm>
                </n-space>
              </td>
            </tr>
          </tbody>
        </table>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin()" title="排課設定" data-testid="scheduling-card">
      <n-space vertical>
        <n-text depth="3">
          超鐘點上限依各縣市/各校規定自訂。上限是「應授節數 + N」——應授本身因身分而異
          (例:臺南市國文科專任 16 節、兼任導師 11 節、兼任主任 6 節),固定值對誰都不合適。
        </n-text>
        <n-space align="center">
          <span>超鐘點上限</span>
          <n-input-number
            v-model:value="maxOvertime" :min="0" :max="20" style="width: 120px"
            data-testid="max-overtime"
          />
          <n-text depth="3">節(0 = 不限制)</n-text>
        </n-space>
        <n-text depth="3" style="font-size: 12px">
          超過上限的配課會被擋下。未填「基本鐘點」的教師不受此限——那代表資料尚未建立,
          而非真的不用上課。
        </n-text>
        <div>
          <n-button
            type="primary" :loading="savingScheduling" data-testid="scheduling-save"
            @click="onSaveScheduling"
          >
            儲存排課設定
          </n-button>
        </div>
      </n-space>
    </n-card>

    <n-card v-if="isAdmin()" title="巡堂表" data-testid="patrol-card">
      <n-space vertical>
        <n-text depth="3">
          印在巡堂表下方的「記錄說明」。授課情形、學生學習的代碼各校不同,請改成貴校的寫法;
          一行一項。清空後儲存會恢復預設內容。巡堂表在「今日調代課看板」列印。
        </n-text>
        <n-input
          v-model:value="patrolLegend" type="textarea" :autosize="{ minRows: 3, maxRows: 6 }"
          maxlength="500" show-count data-testid="patrol-legend-input"
        />
        <div>
          <n-button
            type="primary" :loading="savingPatrol" data-testid="patrol-save" @click="onSavePatrol"
          >
            儲存巡堂表設定
          </n-button>
        </div>
      </n-space>
    </n-card>

    <n-card title="設定精靈">
      <n-space vertical>
        <n-text depth="3">重新執行首次設定的引導流程(不會刪除既有資料)。</n-text>
        <n-popconfirm @positive-click="onResetWizard">
          <template #trigger>
            <n-button>重新啟動設定精靈</n-button>
          </template>
          確定重新啟動設定精靈?
        </n-popconfirm>
      </n-space>
    </n-card>
  </n-space>
</template>

<style scoped>
.data-table { border-collapse: collapse; width: 100%; }
.data-table th, .data-table td {
  border: 1px solid var(--n-border-color, #e0e0e0); padding: 6px 10px; text-align: left;
}
.data-table th { background: rgba(128, 128, 128, 0.08); font-weight: 600; }
</style>
