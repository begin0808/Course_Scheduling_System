import { flushPromises, mount } from '@vue/test-utils'
import { NMessageProvider } from 'naive-ui'
import { h } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import PeriodTableEditor from './PeriodTableEditor.vue'

// 模擬後端回傳一套 2x2 節次表(週三第2節為固定用途)
const fakeTable = {
  id: 1,
  name: '測試節次表',
  num_weekdays: 3,
  is_default: true,
  periods: [
    { id: 1, weekday: 1, period_no: 1, name: '第一節', start_time: '08:00:00', end_time: '08:40:00', type: 'regular' },
    { id: 2, weekday: 2, period_no: 1, name: '第一節', start_time: '08:00:00', end_time: '08:40:00', type: 'regular' },
    { id: 3, weekday: 3, period_no: 1, name: '第一節', start_time: '08:00:00', end_time: '08:40:00', type: 'regular' },
    { id: 4, weekday: 3, period_no: 2, name: '第二節', start_time: '08:50:00', end_time: '09:30:00', type: 'reserved' },
  ],
}

vi.stubGlobal('fetch', vi.fn(() =>
  Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(fakeTable) }),
))

function makeRouter() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/settings/period-tables/:id', name: 'period-table-editor', component: PeriodTableEditor }],
  })
  router.push('/settings/period-tables/1')
  return router
}

describe('PeriodTableEditor', () => {
  it('載入後渲染節次表名稱與週次表頭', async () => {
    const router = makeRouter()
    await router.isReady()
    // useMessage 需要 <n-message-provider> 祖先,故以 Host 包裹
    const Host = { render: () => h(NMessageProvider, () => h(PeriodTableEditor)) }
    const wrapper = mount(Host, { global: { plugins: [router] } })
    await flushPromises()

    expect(wrapper.text()).toContain('測試節次表')
    expect(wrapper.text()).toContain('週一')
    expect(wrapper.text()).toContain('週三')
    // 固定用途格位應顯示
    expect(wrapper.text()).toContain('固定用途')
  })
})

describe('PeriodTableEditor:不排課格子的名稱(v1.9.11)', () => {
  it('固定用途的格子有名稱欄,儲存時一起送出;一般課不送名稱', async () => {
    const labelled = {
      ...fakeTable,
      periods: fakeTable.periods.map((p) => (p.id === 4 ? { ...p, label: '教學研究' } : p)),
    }
    const calls: { method: string; body?: unknown }[] = []
    vi.stubGlobal('fetch', vi.fn((_url: string, init: RequestInit = {}) => {
      calls.push({ method: init.method ?? 'GET', body: init.body && JSON.parse(String(init.body)) })
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(labelled) })
    }))
    const router = makeRouter()
    await router.isReady()
    const Host = { render: () => h(NMessageProvider, () => h(PeriodTableEditor)) }
    const wrapper = mount(Host, { global: { plugins: [router] } })
    await flushPromises()

    const inputs = wrapper.findAll('[data-testid="pt-cell-label"] input')
    expect(inputs).toHaveLength(1)   // 只有固定用途那一格
    expect((inputs[0].element as HTMLInputElement).value).toBe('教學研究')
    await inputs[0].setValue('週會')

    await wrapper.findAll('button').find((b) => b.text() === '儲存')!.trigger('click')
    await flushPromises()
    const put = calls.find((c) => c.method === 'PUT')!
    const sent = put.body as { weekday: number; period_no: number; label: string }[]
    expect(sent.find((p) => p.weekday === 3 && p.period_no === 2)?.label).toBe('週會')
    expect(sent.find((p) => p.weekday === 1 && p.period_no === 1)?.label).toBe('')
  })
})
