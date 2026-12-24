import { flushPromises, mount } from '@vue/test-utils'
import { NMessageProvider, NSelect } from 'naive-ui'
import type { SelectGroupOption, SelectOption } from 'naive-ui'
import { describe, expect, it, vi } from 'vitest'
import { h } from 'vue'
import Substitutions from './Substitutions.vue'

// 訊息框不自動關閉:自動關閉的計時器會在測試環境拆掉後才觸發(window is not defined),
// 視機器快慢時有時無(CI 上遇過)
const NO_AUTO_CLOSE = { duration: 0 }

// 調課的前端只做兩件事:把後端算好的可對調節次列出來,點一下把「對調誰、哪一節、哪一天」送回去。
// 送錯任何一個欄位,後端都會驗到別的組合,所以這裡把送出的內容釘死。

const affected = {
  id: 11, date: '2026-10-07', weekday: 3, period_no: 2, period_name: '第一節',
  start_time: null, end_time: null, subject_name: '國文', class_names: '701', room_name: '',
  status: 'pending', is_past: false, handler_teacher_id: null, handler_name: null, sub_type: null,
  swap_date: null, swap_period_name: '', funding_source: '', counts_toward_hours: null,
  tri_teacher_name: '', tri_date: null, tri_period_name: '',
}
const leave = {
  id: 5, semester_id: 1, teacher_id: 1, teacher_name: '王師', leave_type: 'sick',
  leave_type_label: '病假', start_date: '2026-10-07', start_time: null, end_date: '2026-10-07',
  end_time: null, reason: '', status: 'registered', created_by_name: 'admin',
  created_at: '2026-10-01T08:00:00', affected_count: 1, pending_count: 1,
  affected_periods: [affected], homeroom_covers: [], cover_pending_count: 0,
}
const swapOptions = {
  affected_period_id: 11, date_from: '2026-10-05', date_to: '2026-10-18',
  partners: [
    {
      teacher_id: 2, teacher_name: '陳師', teaches_same_class: true, blocked_reason: '',
      options: [{
        entry_id: 77, date: '2026-10-08', weekday: 4, period_no: 3, period_name: '第二節',
        class_names: '701', subject_name: '數學', same_class: true, in_block: false,
      }, {
        entry_id: 78, date: '2026-10-14', weekday: 3, period_no: 3, period_name: '第二節',
        class_names: '702', subject_name: '自然', same_class: false, in_block: true,
      }],
      blocked: [{
        entry_id: 79, date: '2026-10-07', weekday: 3, period_no: 5, period_name: '第四節',
        class_names: '702', subject_name: '自然', same_class: false, in_block: false,
        blocked_reason: '王師這個時段請假,不能補課',
      }],
    },
    {
      teacher_id: 3, teacher_name: '林師', teaches_same_class: true,
      blocked_reason: '林師 2026-10-07 第一節 該時段有自己的課', options: [], blocked: [],
    },
  ],
}

const candidate = {
  teacher_id: 2, teacher_name: '陳師', same_subject: true, at_school_that_day: true,
  sub_periods_this_month: 0, reasons: ['同科'],
}

// extra:網址含這段字的請求改回指定的狀態碼與內容(測併班名單、載入失敗用)
type Reply = { status: number; body: unknown }
function stubFetch(
  leaveObj: unknown = leave, candidates: unknown[] = [], blocked: unknown[] = [],
  extra: Record<string, Reply> = {},
) {
  const calls: { url: string; method: string; body?: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => {
    calls.push({ url, method: init.method ?? 'GET', body: init.body && JSON.parse(String(init.body)) })
    const hit = Object.entries(extra).find(([k]) => url.includes(k))
    if (hit) {
      const { status, body } = hit[1]
      return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) })
    }
    let body: unknown = []
    if (url.includes('/swap-options')) body = swapOptions
    else if (url.includes('/recommendations')) {
      body = { affected_period_id: 11, candidates, blocked, no_candidate_hint: '無人可代' }
    } else if (url.includes('/substitution-funding-sources')) {
      body = ['公費代課', '自費代課', '課務自理', '不支鐘點']
    } else if (url.includes('/substitution-types')) body = { swap: '調課', substitute: '代課' }
    else if (url.includes('/semesters')) body = [{ id: 1, label: '115 學年度第 1 學期' }]
    else if (url.includes('/teachers')) body = []
    else if (url.includes('/leaves')) body = [leaveObj]
    else if (url.includes('/substitution')) body = { id: 1 }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) })
  }))
  return calls
}

async function openSwap() {
  const calls = stubFetch()
  const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
  await flushPromises()
  await wrapper.find('[data-testid="sub-handle"]').trigger('click')
  await flushPromises()
  await wrapper.find('[data-testid="sub-swap"]').trigger('click')
  await flushPromises()
  return { wrapper, calls }
}

// 代課單上要印「計費方式」,所以指派代課時一定要把它送出去;預設依假別(事假自費)
describe('調代課處理:代課的計費方式', () => {
  async function pick(leaveObj: unknown) {
    const calls = stubFetch(leaveObj, [candidate])
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="sub-pick"]').trigger('click')
    await flushPromises()
    return calls.find((c) => c.method === 'PUT')
  }

  it('病假預設公費代課', async () => {
    expect((await pick(leave))?.body).toEqual({
      type: 'substitute', handler_teacher_id: 2, counts_toward_hours: true,
      funding_source: '公費代課',
    })
  })

  it('事假預設自費代課', async () => {
    const personal = { ...leave, leave_type: 'personal', leave_type_label: '事假' }
    expect((await pick(personal))?.body).toMatchObject({ funding_source: '自費代課' })
  })
})

describe('調代課處理:調課', () => {
  it('列出可對調節次,來不了的老師說明原因', async () => {
    const { wrapper } = await openSwap()
    const partners = wrapper.findAll('[data-testid="sub-swap-partner"]')
    expect(partners).toHaveLength(2)
    expect(partners[0].text()).toContain('10/8(週四) 第二節')
    expect(partners[1].text()).toContain('無法對調')
    expect(partners[1].text()).toContain('該時段有自己的課')
  })

  it('先只列同班節次,其他班收起來,展開後才出現', async () => {
    const { wrapper } = await openSwap()
    const first = () => wrapper.findAll('[data-testid="sub-swap-partner"]')[0]
    expect(first().findAll('[data-testid="sub-swap-option"]')).toHaveLength(1)
    expect(first().text()).toContain('顯示其他班級的 1 個節次')

    await first().find('[data-testid="sub-swap-more"]').trigger('click')
    await flushPromises()
    const opts = first().findAll('[data-testid="sub-swap-option"]')
    expect(opts).toHaveLength(2)
    expect(opts[1].text()).toContain('連堂之一')
    expect(first().find('[data-testid="sub-swap-more"]').exists()).toBe(false)
  })

  it('跑班群組的課:先只列同一批班級的跑班,其他節次收起來並提醒(v1.9.10)', async () => {
    const grouped = {
      ...swapOptions,
      affected_group: true,
      partners: [{
        ...swapOptions.partners[0],
        options: swapOptions.partners[0].options.map((o, i) => ({ ...o, same_group: i === 1 })),
      }],
    }
    const calls = stubFetch(leave, [], [], { '/swap-options': { status: 200, body: grouped } })
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    await wrapper.find('[data-testid="sub-swap"]').trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.url.includes('/swap-options'))).toBe(true)
    expect(wrapper.find('[data-testid="sub-swap-group-note"]').exists()).toBe(true)
    const first = () => wrapper.findAll('[data-testid="sub-swap-partner"]')[0]
    let opts = first().findAll('[data-testid="sub-swap-option"]')
    expect(opts).toHaveLength(1)
    expect(opts[0].text()).toContain('702 自然')   // 同一批班級的跑班
    expect(first().text()).toContain('也列出其他 1 個節次(跟一般課互換')

    await first().find('[data-testid="sub-swap-more"]').trigger('click')
    await flushPromises()
    opts = first().findAll('[data-testid="sub-swap-option"]')
    expect(opts).toHaveLength(2)
  })

  it('一般課不顯示跑班提醒', async () => {
    const { wrapper } = await openSwap()
    expect(wrapper.find('[data-testid="sub-swap-group-note"]').exists()).toBe(false)
  })

  it('預設找兩週,放寬週數後重新查詢', async () => {
    const { wrapper, calls } = await openSwap()
    const swapCalls = () => calls.filter((c) => c.url.includes('/swap-options'))
    expect(swapCalls()[0].url).toContain('weeks=2')

    const Swap = wrapper.findComponent(Substitutions)
    await (Swap.vm as unknown as { onSwapWeeksChange: (p: unknown, w: number) => Promise<void> })
      .onSwapWeeksChange({ id: 11 }, 4)
    await flushPromises()
    expect(swapCalls().at(-1)?.url).toContain('weeks=4')
  })

  it('換不了的節次預設收起,展開才看得到原因(v1.4.12)', async () => {
    const { wrapper } = await openSwap()
    const partners = () => wrapper.findAll('[data-testid="sub-swap-partner"]')
    expect(partners()[0].text()).toContain('另有 1 節換不了(看原因)')
    expect(partners()[0].find('[data-testid="sub-swap-blocked"]').exists()).toBe(false)
    // 本身就來不了的老師不再列節次
    expect(partners()[1].find('[data-testid="sub-swap-blocked-toggle"]').exists()).toBe(false)

    await partners()[0].find('[data-testid="sub-swap-blocked-toggle"]').trigger('click')
    await flushPromises()
    const blocked = partners()[0].find('[data-testid="sub-swap-blocked"]')
    expect(blocked.text()).toContain('10/7(週三) 第四節')
    expect(blocked.text()).toContain('王師這個時段請假')
    // 換不了的不能點
    expect(partners()[0].findAll('[data-testid="sub-swap-option"]')).toHaveLength(1)
  })

  it('改從較早的週開始找,帶 start 參數重新查詢(v1.4.12)', async () => {
    const { wrapper, calls } = await openSwap()
    const swapCalls = () => calls.filter((c) => c.url.includes('/swap-options'))
    expect(swapCalls()[0].url).not.toContain('start=')

    const Swap = wrapper.findComponent(Substitutions)
    const vm = Swap.vm as unknown as {
      onSwapStartChange: (p: unknown, ts: number | null) => Promise<void>
    }
    await vm.onSwapStartChange({ id: 11 }, new Date(2026, 8, 14).getTime())
    await flushPromises()
    expect(swapCalls().at(-1)?.url).toContain('start=2026-09-14')

    await vm.onSwapStartChange({ id: 11 }, null)
    await flushPromises()
    expect(swapCalls().at(-1)?.url).not.toContain('start=')
  })

  it('點選節次送出調課:對調老師、那一節、補課日期', async () => {
    const { wrapper, calls } = await openSwap()
    await wrapper.find('[data-testid="sub-swap-option"]').trigger('click')
    await flushPromises()
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.url).toBe('/api/affected-periods/11/substitution')
    expect(put?.body).toEqual({
      type: 'swap', handler_teacher_id: 2, swap_entry_id: 77, swap_date: '2026-10-08',
      swap_period_no: 3,
    })
  })
})

// 代導(v1.4.0):導師請假,當天一節課都沒有,假單也要出現,讓組長安排代導
describe('調代課處理:代導', () => {
  const cover = (id: number, date: string, status = 'pending') => ({
    id, date, weekday: 3, class_name: '701', part_label: '全天', is_half_day: false,
    status, is_past: false, no_cover: false, handler_teacher_id: null, handler_name: null,
  })
  const homeroomLeave = {
    ...leave, affected_count: 0, pending_count: 0, affected_periods: [],
    homeroom_covers: [cover(21, '2026-10-07'), cover(22, '2026-10-08')], cover_pending_count: 2,
  }

  it('沒有課的導師假單也列出來,標示待代導天數', async () => {
    stubFetch(homeroomLeave)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-leave"]').text()).toContain('待代導 2 天')
    expect(wrapper.find('[data-testid="sub-leave"]').text()).not.toContain('待處理')
    expect(wrapper.findAll('[data-testid="sub-cover"]')).toHaveLength(2)
  })

  it('指派整段:送出代導老師與 whole_leave', async () => {
    const calls = stubFetch(homeroomLeave)
    const options = [{
      teacher_id: 2, teacher_name: '陳師', group: 'same_grade_homeroom',
      group_label: '同年級導師', note: '702 導師',
    }]
    const base = vi.mocked(fetch).getMockImplementation()!
    vi.mocked(fetch).mockImplementation((url, init) => {
      if (String(url).includes('/options')) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ options }) } as Response)
      }
      if (String(url).includes('/homeroom-covers/') && init?.method === 'PUT') {
        calls.push({ url: String(url), method: 'PUT', body: JSON.parse(String(init.body)) })
        return Promise.resolve({
          ok: true, status: 200, json: () => Promise.resolve({ assigned: 2, skipped: [] }),
        } as Response)
      }
      return base(url, init)
    })
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-cover-handle"]').trigger('click')
    await flushPromises()
    const Subs = wrapper.findComponent(Substitutions)
    ;(Subs.vm as unknown as { coverTeacher: number | null }).coverTeacher = 2
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-cover-assign-all"]').text()).toContain('指派整段(2 天)')
    await wrapper.find('[data-testid="sub-cover-assign-all"]').trigger('click')
    await flushPromises()
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.url).toBe('/api/homeroom-covers/21')
    expect(put?.body).toEqual({ handler_teacher_id: 2, whole_leave: true })
  })
})

// 補登(v1.4.2):臨時找人代課、事後才登記請假,節次已經過了
describe('調代課處理:補登已經過去的節次', () => {
  const pastLeave = { ...leave, affected_periods: [{ ...affected, is_past: true }] }

  it('標示待補登,按鈕寫補登;展開後說明不通知,也不能調課', async () => {
    stubFetch(pastLeave)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-status"]').text()).toBe('待補登')
    const btn = wrapper.find('[data-testid="sub-handle"]')
    expect(btn.text()).toBe('補登')
    await btn.trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-backfill-hint"]').text()).toContain('不會通知老師')
    expect(wrapper.find('[data-testid="sub-swap"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-merge"]').exists()).toBe(true)
  })

  // v1.4.10(組長回報):沒請假的調課可以補登,留紀錄查老師多常換課
  it('調課(未請假)補登:說明只留紀錄、不通知,直接列可對調節次', async () => {
    const pastSwapOnly = {
      ...pastLeave, leave_type: 'swap_only', leave_type_label: '調課(未請假)',
    }
    stubFetch(pastSwapOnly)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    const hint = wrapper.find('[data-testid="sub-backfill-swap-hint"]')
    expect(hint.text()).toContain('只留紀錄')
    expect(hint.text()).toContain('取消這筆調課')
    expect(wrapper.find('[data-testid="sub-backfill-hint"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-swap-panel"]').exists()).toBe(true)
  })

  it('還沒過的節次照舊:待處理、處理、可以調課', async () => {
    stubFetch(leave)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-status"]').text()).toBe('待處理')
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-backfill-hint"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-swap"]').exists()).toBe(true)
  })
})

// 修改計費方式(v1.4.4):假別登錯,計費方式跟著帶錯;已經上過的代課也要改得到
describe('調代課處理:修改計費方式', () => {
  const done = {
    ...affected, status: 'completed', is_past: true, sub_type: 'substitute',
    handler_teacher_id: 2, handler_name: '陳師', funding_source: '公費代課', counts_toward_hours: true,
  }
  const doneLeave = { ...leave, pending_count: 0, affected_periods: [done] }
  type Billing = { billingFunding: string; saveBilling: () => Promise<void> }

  // 這張假單已經結束、都處理完,預設收起來(v1.7.6);打開才看得到
  async function mountShown() {
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    const vm = wrapper.findComponent(Substitutions).vm as unknown as { hideDone: boolean }
    vm.hideDone = false
    await flushPromises()
    return wrapper
  }

  it('代課寫出計費方式;已經上過也有「改計費」,沒有撤回', async () => {
    stubFetch(doneLeave)
    const wrapper = await mountShown()
    expect(wrapper.find('[data-testid="sub-handler"]').text()).toBe('代課 → 陳師(公費代課)')
    expect(wrapper.find('[data-testid="sub-billing-one"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sub-undo"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-billing-open"]').text()).toContain('修改計費方式(1 節)')
  })

  it('改一節:送到這一節', async () => {
    const calls = stubFetch(doneLeave)
    const wrapper = await mountShown()
    await wrapper.find('[data-testid="sub-billing-one"]').trigger('click')
    const vm = wrapper.findComponent(Substitutions).vm as unknown as Billing
    expect(vm.billingFunding).toBe('公費代課')
    vm.billingFunding = '自費代課'
    await vm.saveBilling()
    await flushPromises()
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.url).toBe('/api/affected-periods/11/substitution/billing')
    expect(patch?.body).toEqual({ funding_source: '自費代課', counts_toward_hours: true })
  })

  it('整張假單一起改', async () => {
    const calls = stubFetch(doneLeave)
    const wrapper = await mountShown()
    await wrapper.find('[data-testid="sub-billing-open"]').trigger('click')
    const vm = wrapper.findComponent(Substitutions).vm as unknown as Billing
    vm.billingFunding = '日薪代課'
    await vm.saveBilling()
    await flushPromises()
    const patch = calls.find((c) => c.method === 'PATCH')
    expect(patch?.url).toBe('/api/leaves/5/substitutions/billing')
    expect(patch?.body).toMatchObject({ funding_source: '日薪代課' })
  })
})

// 新增調課(未請假,v1.4.5):老師沒請假,只是要和別人調課,只能選調課
describe('調代課處理:沒有請假的調課', () => {
  const swapOnly = {
    ...leave, leave_type: 'swap_only', leave_type_label: '調課(未請假)', pending_count: 2,
    affected_count: 2, affected_periods: [affected, { ...affected, id: 12, period_name: '第二節' }],
  }

  it('只能調課:直接列出可對調節次,沒有代課推薦、併班、自習,也不能整批指派', async () => {
    const calls = stubFetch(swapOnly)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-leave"]').text()).toContain('調課(未請假)')
    expect(wrapper.find('[data-testid="sub-batch-open"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-cancel-swap"]').exists()).toBe(true)
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.url.includes('/recommendations'))).toBe(false)
    expect(calls.some((c) => c.url.includes('/swap-options'))).toBe(true)
    expect(wrapper.find('[data-testid="sub-swaponly-hint"]').text()).toContain('只能選調課')
    expect(wrapper.find('[data-testid="sub-swap-panel"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sub-merge"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="sub-selfstudy"]').exists()).toBe(false)
  })

  it('一般假單照舊:有整批指派,沒有「取消這筆調課」', async () => {
    stubFetch({ ...swapOnly, leave_type: 'sick', leave_type_label: '病假' })
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-batch-open"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="sub-cancel-swap"]').exists()).toBe(false)
  })
})


// 老師多的學校,可代清單要捲很久(v1.7.4 組長回報):直接打名字找人
describe('調代課處理:打名字找代課老師', () => {
  const lin = {
    teacher_id: 3, teacher_name: '林師', same_subject: false, at_school_that_day: false,
    sub_periods_this_month: 1, reasons: ['非本科教師', '本月已代 1 節'],
  }
  const zhou = { teacher_id: 4, teacher_name: '周師', reason: '該時段有自己的課' }

  async function open() {
    const calls = stubFetch(leave, [candidate, lin], [zhou])
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    const select = wrapper.findAllComponents(NSelect)
      .find((c) => c.attributes('data-testid') === 'sub-find-teacher')!
    return { wrapper, calls, select }
  }

  it('不能代課的老師也列出來,但不能選,並寫出原因', async () => {
    const { select } = await open()
    const groups = select.props('options') as SelectGroupOption[]
    expect(groups.map((g) => g.label)).toEqual(['這一節可以代課', '這一節不能代課'])
    expect(groups[1].children).toEqual([
      { value: 4, name: '周師', disabled: true, label: '周師　該時段有自己的課' },
    ])
  })

  it('只比對姓名,不會被原因裡的字篩到', async () => {
    const { select } = await open()
    const filter = select.props('filter') as (p: string, o: SelectOption) => boolean
    const groups = select.props('options') as SelectGroupOption[]
    const all = groups.flatMap((g) => g.children as SelectOption[])
    expect(all.filter((o) => filter('林', o)).map((o) => o.value)).toEqual([3])
    expect(all.filter((o) => filter('本科', o))).toEqual([])
  })

  it('選了一位就只留他,指派送出他的 id', async () => {
    const { wrapper, calls, select } = await open()
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(2)
    select.vm.$emit('update:value', 3)
    await flushPromises()
    const rows = wrapper.findAll('[data-testid="sub-candidate"]')
    expect(rows).toHaveLength(1)
    expect(rows[0].text()).toContain('指派 林師')
    await wrapper.find('[data-testid="sub-pick"]').trigger('click')
    await flushPromises()
    expect(calls.find((c) => c.method === 'PUT')?.body).toMatchObject({
      type: 'substitute', handler_teacher_id: 3,
    })
  })

  it('清掉選擇,回到整份推薦清單', async () => {
    const { wrapper, select } = await open()
    select.vm.$emit('update:value', 3)
    await flushPromises()
    select.vm.$emit('update:value', null)
    await flushPromises()
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(2)
  })
})

// v1.7.6 組長回報:「找不到併班的老師」「調代課頁面有夠長,要一直往下拉」
describe('調代課處理:併班名單與頁面長度', () => {
  async function openPanel(extra: Record<string, Reply> = {}, candidates: unknown[] = [candidate]) {
    const calls = stubFetch(leave, candidates, [], extra)
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    return { wrapper, calls }
  }

  const option = (name: string, reason = '') => ({
    teacher_id: name.length, teacher_name: name, class_names: '702', subject_name: '國文',
    same_grade: true, same_subject: true, blocked_reason: reason,
  })

  it('處理方式排在代課名單上面', async () => {
    const { wrapper } = await openPanel()
    const html = wrapper.find('[data-testid="sub-panel"]').html()
    expect(html.indexOf('sub-actions')).toBeGreaterThan(-1)
    expect(html.indexOf('sub-actions')).toBeLessThan(html.indexOf('sub-candidate'))
  })

  it('按併班只看併班名單;按代課回到代課名單', async () => {
    const { wrapper } = await openPanel({ '/merge-options': { status: 200, body: { options: [option('陳師')] } } })
    await wrapper.find('[data-testid="sub-merge"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-merge-panel"]').exists()).toBe(true)
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(0)
    await wrapper.find('[data-testid="sub-substitute"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-merge-panel"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(1)
  })

  it('不能併過去的老師也列出來,按鈕不能按,寫出原因', async () => {
    const { wrapper } = await openPanel({ '/merge-options': { status: 200, body: {
      options: [option('陳師'), option('林老師', '當天也請假')] } } })
    await wrapper.find('[data-testid="sub-merge"]').trigger('click')
    await flushPromises()
    const picks = wrapper.findAll('[data-testid="sub-merge-pick"]')
    expect(picks).toHaveLength(2)
    expect(picks[0].attributes('disabled')).toBeUndefined()
    expect(picks[1].attributes('disabled')).toBeDefined()
    expect(wrapper.find('[data-testid="sub-merge-blocked"]').text()).toBe('當天也請假')
    expect(wrapper.find('[data-testid="sub-merge-empty"]').exists()).toBe(false)
  })

  it('全部都不能選:說明原因寫在名字後面,不是「沒有老師在上課」', async () => {
    const { wrapper } = await openPanel({ '/merge-options': { status: 200, body: {
      options: [option('林老師', '當天也請假')] } } })
    await wrapper.find('[data-testid="sub-merge"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-merge-empty"]').text()).toContain('都不能併班')
  })

  it('併班名單載入失敗:寫出錯誤,不是一片空白', async () => {
    const { wrapper } = await openPanel({ '/merge-options': { status: 500, body: null } })
    await wrapper.find('[data-testid="sub-merge"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="sub-load-error"]').text()).toContain('API 錯誤 500')
  })

  it('代課名單載入失敗也寫出錯誤', async () => {
    const { wrapper } = await openPanel({ '/recommendations': { status: 500, body: { detail: '壞了' } } })
    expect(wrapper.find('[data-testid="sub-load-error"]').text()).toContain('壞了')
  })

  it('代課名單先列 8 位,其他按「顯示全部」', async () => {
    const many = Array.from({ length: 11 }, (_, i) => ({ ...candidate, teacher_id: 100 + i, teacher_name: `師${i}` }))
    const { wrapper } = await openPanel({}, many)
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(8)
    const more = wrapper.find('[data-testid="sub-show-all"]')
    expect(more.text()).toContain('還有 3 位')
    await more.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-testid="sub-candidate"]')).toHaveLength(11)
    expect(wrapper.find('[data-testid="sub-show-all"]').exists()).toBe(false)
  })
})

describe('調代課處理:收起已結束、都處理完的假單', () => {
  const resolved = { ...affected, status: 'resolved', sub_type: 'substitute', handler_name: '陳師' }
  const past = { ...leave, id: 6, teacher_name: '過去師', pending_count: 0, affected_periods: [resolved] }

  function stubLeaves(list: unknown[]) {
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      let body: unknown = []
      if (url.includes('/semesters')) body = [{ id: 1, label: '115 學年度第 1 學期' }]
      else if (url.includes('/leaves')) body = list
      else if (url.includes('/recommendations')) {
        body = { affected_period_id: 11, candidates: [], blocked: [], no_candidate_hint: '' }
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) })
    }))
  }

  async function names() {
    const wrapper = mount({ render: () => h(NMessageProvider, NO_AUTO_CLOSE, () => h(Substitutions)) })
    await flushPromises()
    return { wrapper, shown: () => wrapper.findAll('[data-testid="sub-leave"]').map((c) => c.text()) }
  }

  it('已經過去、都處理完的收起來,開關寫出收了幾張;打開就看得到', async () => {
    stubLeaves([past, leave])  // leave:還有 1 節待處理
    const { wrapper, shown } = await names()
    expect(shown()).toHaveLength(1)
    expect(shown()[0]).toContain('王師')
    expect(wrapper.find('[data-testid="sub-hide-done"]').text()).toContain('1 張')
    const vm = wrapper.findComponent(Substitutions).vm as unknown as { hideDone: boolean }
    vm.hideDone = false
    await flushPromises()
    expect(shown()).toHaveLength(2)
  })

  it('還沒結束的假單,處理完也留著(還要列印代課單)', async () => {
    stubLeaves([{ ...past, end_date: '2999-12-31' }])
    const { wrapper, shown } = await names()
    expect(shown()).toHaveLength(1)
    expect(wrapper.find('[data-testid="sub-hide-done"]').exists()).toBe(false)
  })

  it('調課補課日還沒到,也留著', async () => {
    stubLeaves([{ ...past, affected_periods: [{ ...resolved, sub_type: 'swap', swap_date: '2999-01-05' }] }])
    const { shown } = await names()
    expect(shown()).toHaveLength(1)
  })

  it('這次處理過的假單,處理完最後一節不會當場消失', async () => {
    stubLeaves([leave])
    const { wrapper, shown } = await names()
    await wrapper.find('[data-testid="sub-handle"]').trigger('click')
    await flushPromises()
    stubLeaves([past])  // 重新載入時那一節已處理完
    const vm = wrapper.findComponent(Substitutions).vm as unknown as { reload: () => Promise<void> }
    await vm.reload()
    await flushPromises()
    expect(shown()).toHaveLength(0)  // id 不同:past 是另一張
    stubLeaves([{ ...past, id: leave.id }])
    await vm.reload()
    await flushPromises()
    expect(shown()).toHaveLength(1)
  })

  it('還有待代導的也留著', async () => {
    stubLeaves([{ ...past, cover_pending_count: 1 }])
    const { shown } = await names()
    expect(shown()).toHaveLength(1)
  })
})
