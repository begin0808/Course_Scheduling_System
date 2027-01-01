import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useWizardStore } from '@/stores/wizard'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { public: true },
  },
  {
    path: '/change-password',
    name: 'change-password',
    component: () => import('@/views/ChangePassword.vue'),
  },
  {
    path: '/wizard',
    name: 'wizard',
    component: () => import('@/views/wizard/Wizard.vue'),
  },
  {
    // 獨立 A4 通知單列印頁,不套用側邊欄版面(乾淨一頁供列印)
    path: '/daily-board/print',
    name: 'daily-board-print',
    component: () => import('@/views/substitution/DailyBoardPrint.vue'),
  },
  {
    // 調課通知單(教師/班級)列印頁,同樣不套側邊欄
    path: '/swap-slips/print',
    name: 'swap-slips-print',
    component: () => import('@/views/substitution/SlipsPrint.vue'),
  },
  {
    // 代課通知單(教師/班級)列印頁:與調課單同一個元件,版面相同、表頭不同
    path: '/substitute-slips/print',
    name: 'substitute-slips-print',
    component: () => import('@/views/substitution/SlipsPrint.vue'),
  },
  {
    // 代導通知單列印頁(v1.4.0):一位代導老師一張
    path: '/homeroom-cover-slips/print',
    name: 'homeroom-cover-slips-print',
    component: () => import('@/views/substitution/CoverSlipsPrint.vue'),
  },
  {
    // 巡堂表列印頁(A4 橫式),不套側邊欄
    path: '/patrol-sheets/print',
    name: 'patrol-sheets-print',
    component: () => import('@/views/substitution/PatrolPrint.vue'),
  },
  {
    // 列印「這一節」(v1.9.22):一班一列的 A4 直式清單
    path: '/patrol-period/print',
    name: 'patrol-period-print',
    component: () => import('@/views/patrol/PatrolPeriodPrint.vue'),
  },
  {
    // 列印巡堂紀錄(v1.9.22)
    path: '/patrol-records/print',
    name: 'patrol-records-print',
    component: () => import('@/views/patrol/PatrolRecordsPrint.vue'),
  },
  {
    // 手機/平板巡堂(v1.9.22):不套側邊欄,整個寬度留給班級
    path: '/patrol',
    name: 'patrol',
    component: () => import('@/views/patrol/PatrolRound.vue'),
  },
  {
    // 假單調代課總表列印頁(v1.9.14):一張假單一張 A4,不套側邊欄
    path: '/leave-summary/print',
    name: 'leave-summary-print',
    component: () => import('@/views/substitution/LeaveSummaryPrint.vue'),
  },
  {
    // 全校教師週總表列印頁(v1.4.14,A3 橫式),不套側邊欄
    path: '/teacher-week/print',
    name: 'teacher-week-print',
    component: () => import('@/views/substitution/TeacherWeekPrint.vue'),
  },
  {
    path: '/',
    component: () => import('@/layouts/MainLayout.vue'),
    children: [
      {
        path: '',
        name: 'dashboard',
        component: () => import('@/views/Dashboard.vue'),
      },
      {
        path: 'settings/semesters',
        name: 'semesters',
        component: () => import('@/views/settings/Semesters.vue'),
      },
      {
        path: 'basedata',
        name: 'basedata',
        component: () => import('@/views/basedata/BaseData.vue'),
      },
      {
        path: 'scheduling/assignments',
        name: 'assignments',
        component: () => import('@/views/scheduling/Assignments.vue'),
      },
      {
        path: 'timetable-query',
        name: 'timetable-query',
        component: () => import('@/views/TimetableQuery.vue'),
      },
      {
        path: 'scheduling/workbench',
        name: 'workbench',
        component: () => import('@/views/scheduling/Workbench.vue'),
      },
      {
        path: 'scheduling/auto',
        name: 'auto-schedule',
        component: () => import('@/views/scheduling/AutoSchedule.vue'),
      },
      {
        path: 'leaves',
        name: 'leaves',
        component: () => import('@/views/leaves/Leaves.vue'),
      },
      {
        path: 'substitutions',
        name: 'substitutions',
        component: () => import('@/views/substitution/Substitutions.vue'),
      },
      {
        path: 'notification-board',
        name: 'notification-board',
        component: () => import('@/views/substitution/NotificationBoard.vue'),
      },
      {
        path: 'daily-board',
        name: 'daily-board',
        component: () => import('@/views/substitution/DailyBoard.vue'),
      },
      {
        // 空堂查詢(v1.9.21)
        path: 'free-teachers',
        name: 'free-teachers',
        component: () => import('@/views/substitution/FreeTeachers.vue'),
      },
      {
        // 巡堂紀錄查詢與設定(v1.9.22)
        path: 'patrol-records',
        name: 'patrol-records',
        component: () => import('@/views/patrol/PatrolRecords.vue'),
      },
      {
        path: 'substitution-log',
        name: 'substitution-log',
        component: () => import('@/views/substitution/SubstitutionLog.vue'),
      },
      {
        path: 'substitution-stats',
        name: 'substitution-stats',
        component: () => import('@/views/substitution/SubstitutionStats.vue'),
      },
      {
        // 停課日(v1.4.19)
        path: 'suspensions',
        name: 'suspensions',
        component: () => import('@/views/substitution/Suspensions.vue'),
      },
      {
        // 上課日對調(v1.7.10)
        path: 'day-swaps',
        name: 'day-swaps',
        component: () => import('@/views/substitution/DaySwaps.vue'),
      },
      {
        // 導師調整課表(v1.9.0):組長開放、看異動;國小導師調整自己班
        path: 'scheduling/homeroom',
        name: 'homeroom-window',
        component: () => import('@/views/homeroom/HomeroomWindow.vue'),
      },
      {
        path: 'my-homeroom',
        name: 'my-homeroom',
        component: () => import('@/views/homeroom/MyHomeroom.vue'),
      },
      {
        path: 'scheduling/versions',
        name: 'versions',
        component: () => import('@/views/scheduling/Versions.vue'),
      },
      {
        path: 'scheduling/timetable-demo',
        name: 'timetable-demo',
        component: () => import('@/views/scheduling/TimetableGridDemo.vue'),
      },
      {
        path: 'settings/period-tables/:id',
        name: 'period-table-editor',
        component: () => import('@/views/settings/PeriodTableEditor.vue'),
      },
      {
        path: 'settings/system',
        name: 'system',
        component: () => import('@/views/settings/System.vue'),
      },
      {
        // 帳號與角色管理(v1.3.1):限系統管理員
        path: 'settings/accounts',
        name: 'accounts',
        component: () => import('@/views/settings/Accounts.vue'),
        meta: { adminOnly: true },
      },
    ],
  },
]

export const router = createRouter({
  history: createWebHistory(),
  routes,
})

const AUTH_PAGES = new Set(['login', 'change-password'])

// 全域守衛:管控登入、強制改密、首次登入引導至設定精靈
// 純教師帳號可進入的頁面(請假是教師自己要做的事)
// 國小導師調整課表(v1.9.0):不是國小導師的老師進去只會看到「還沒有開放」
// 巡堂(v1.9.22):被指定的巡堂人員可能是一般教師帳號;沒被指定的人進去只會看到沒有開放
const TEACHER_PAGES = new Set([
  'timetable-query', 'leaves', 'substitution-stats', 'my-homeroom',
  'patrol', 'patrol-records', 'patrol-records-print',
])

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.loaded) {
    await auth.fetchMe()
  }

  if (to.meta.public) {
    if (auth.isAuthenticated && to.name === 'login') {
      return { name: auth.mustChangePassword ? 'change-password' : 'dashboard' }
    }
    return true
  }

  if (!auth.isAuthenticated) {
    return { name: 'login' }
  }
  if (auth.mustChangePassword && to.name !== 'change-password') {
    return { name: 'change-password' }
  }

  // 純教師帳號:只開放課表查詢與請假登記(其餘頁面的後端 API 皆需教學組長以上權限)。
  // 改密碼頁必須排除:否則首次登入的教師會被「導去改密碼 → 不在教師可進清單 → 導回課表查詢
  // → 又要求改密碼」互踢,畫面卡在 /login 動不了(#10)。
  const canManage = auth.hasRole('admin') || auth.hasRole('scheduler') || auth.hasRole('director')
  if (
    !canManage && auth.hasRole('teacher')
    && !AUTH_PAGES.has(to.name as string) && !TEACHER_PAGES.has(to.name as string)
  ) {
    return { name: 'timetable-query' }
  }

  if (to.meta.adminOnly && !auth.hasRole('admin')) {
    return { name: 'dashboard' }
  }

  // 首次登入引導:教學組長/管理員在尚未完成初始設定時,自動進入精靈(精靈內可略過)
  const canSetup = auth.hasRole('scheduler') || auth.hasRole('admin')
  if (canSetup && to.name !== 'wizard' && !AUTH_PAGES.has(to.name as string)) {
    const wizard = useWizardStore()
    if (!wizard.loaded) await wizard.fetch()
    if (wizard.state && !wizard.state.completed) {
      return { name: 'wizard' }
    }
  }
  return true
})
