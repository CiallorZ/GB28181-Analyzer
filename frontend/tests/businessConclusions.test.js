/** @vitest-environment jsdom */
// 业务结论（v1.9.2，results-first）：
// - BusinessConclusions 组件按 verdict.business_conclusions 直呈结论列表；
// - InsightView 把业务结论放进首屏第一视觉单元（.ins-verdict-unit），
//   位置在 verdict hero 之后、5 阶段速览之前；
// - PrecisionWorkspace 可正常加载（模板编译回归）。
// 挂载方式沿用 verdictConvergence.test.js（jsdom + Vue 原生 createApp）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'

vi.mock('../src/api/client', () => ({
  api: {
    task: vi.fn(async (id) => ({
      id, status: 'completed', progress: 100, revision: 1,
      completed_at: '2026-12-07T00:00:00Z',
      file: { filename: 'cap_test.pcap', file_size: 1024, packet_count: 4 }
    })),
    overview: vi.fn(async () => ({
      summary: {
        packet_count: 4,
        session_count: 0,
        signal_success: 0,
        diagnostics: { critical: 0, warning: 0, info: 2, unknown: 0 },
        verdict: {
          status: 'healthy',
          headline: '本次抓包未发现可确认的问题',
          confidence: 'confirmed',
          lead_rule_ids: [],
          actions: [],
          business_conclusions: [
            {
              title: '目录查询正常完成（2/2）',
              summary: '目录查询：向设备 64010000041310000345 查询目录，返回 3 个设备/通道：大堂通道、车库通道、电梯通道（共 3 个）',
              kind: 'Catalog'
            },
            {
              title: '录像检索正常完成（2/2）',
              summary: '录像查询：查询设备 64010000041310000345 在 2010-11-11T19:46:17 至 2010-11-12T19:46:17 的录像，返回 2 条：上午录像、下午录像（共 2 条）',
              kind: 'RecordInfo'
            }
          ],
          stages: []
        }
      },
      method_distribution: {},
      code_distribution: {},
      severity_distribution: {},
      signal_distribution: {},
      media_distribution: {},
      session_types: {}
    })),
    natTopology: vi.fn(async () => { throw new Error('no topo') })
  }
}))

vi.mock('../src/utils/taskCache', async (importOriginal) => {
  const actual = await importOriginal()
  return { ...actual, cachedLoad: (key, loader) => loader() }
})

let hosts = []
let apps = []

const STUB_ROUTES = ['workbench', 'sip', 'media', 'diagnostics', 'insight', 'packets', 'tasks', 'task']

function mount(component, props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const app = createApp(component, props)
  app.use(createPinia())
  // AppIcon 在 main.js 全局注册，测试里用空壳代替。
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'home', component: { template: '<div />' } },
      ...STUB_ROUTES.map((name) => ({
        path: `/${name}/:id?`, name, component: { template: '<div />' }
      }))
    ]
  })
  app.use(router)
  apps.push(app)
  app.mount(host)
  return { app, host, router }
}

async function flush() {
  for (let i = 0; i < 8; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

beforeEach(() => {
  hosts = []
  apps = []
  setActivePinia(createPinia())
  try { localStorage.clear() } catch { /* 忽略 */ }
})

afterEach(() => {
  apps.forEach((app) => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach((host) => host.remove())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const SAMPLE = [
  {
    title: '目录查询正常完成（2/2）',
    summary: '目录查询：向设备 64010000041310000345 查询目录，返回 3 个设备/通道：大堂通道、车库通道、电梯通道（共 3 个）',
    kind: 'Catalog'
  },
  {
    title: '录像检索正常完成（2/2）',
    summary: '录像查询：查询设备 64010000041310000345 在 2010-11-11T19:46:17 至 2010-11-12T19:46:17 的录像，返回 2 条：上午录像、下午录像（共 2 条）',
    kind: 'RecordInfo'
  }
]

describe('BusinessConclusions 组件', () => {
  it('按顺序呈现标题与结论，空列表不渲染', async () => {
    const { default: BusinessConclusions } = await import('../src/components/BusinessConclusions.vue')
    const { host } = mount(BusinessConclusions, { conclusions: SAMPLE })
    await flush()
    const section = host.querySelector('.biz-conclusions')
    expect(section).not.toBeNull()
    expect(section.querySelector('.biz-title').textContent).toContain('业务结论')
    const titles = [...section.querySelectorAll('.biz-item-title')].map((el) => el.textContent)
    expect(titles).toEqual(['目录查询正常完成（2/2）', '录像检索正常完成（2/2）'])
    const summaries = [...section.querySelectorAll('.biz-item-summary')].map((el) => el.textContent)
    expect(summaries[0]).toContain('返回 3 个设备/通道')
    expect(summaries[1]).toContain('返回 2 条')
  })

  it('无 summary 的条目被过滤，全部为空时不渲染', async () => {
    const { default: BusinessConclusions } = await import('../src/components/BusinessConclusions.vue')
    const { host } = mount(BusinessConclusions, {
      conclusions: [{ title: '心跳保活正常完成（3/3）', summary: '   ', kind: 'Keepalive' }]
    })
    await flush()
    expect(host.querySelector('.biz-conclusions')).toBeNull()
    expect(host.textContent.trim()).toBe('')
  })
})

describe('InsightView 首屏业务结论', () => {
  it('业务结论在首屏第一单元内，位于 verdict hero 之后、阶段速览之前', async () => {
    const { useTaskStore } = await import('../src/stores/task')
    const store = useTaskStore()
    store.setCurrent(7)
    const { default: InsightView } = await import('../src/views/InsightView.vue')
    const { host } = mount(InsightView)
    await flush()
    const unit = host.querySelector('.ins-verdict-unit')
    expect(unit).not.toBeNull()
    const biz = unit.querySelector('.biz-conclusions')
    expect(biz).not.toBeNull()
    expect(biz.textContent).toContain('大堂通道')
    expect(biz.textContent).toContain('上午录像')
    const strip = unit.querySelector('.ins-stage-strip')
    expect(strip).not.toBeNull()
    // DOM 顺序：业务结论在 5 阶段速览之前。
    const order = [...unit.querySelectorAll('.biz-conclusions, .ins-stage-strip')]
    expect(order[0]).toBe(biz)
    expect(order[1]).toBe(strip)
    // verdict hero 仍在最前。
    expect(unit.querySelector('.ins-hero')).not.toBeNull()
    const hero = unit.querySelector('.ins-hero')
    expect(hero.compareDocumentPosition(biz) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

describe('PrecisionWorkspace 模板回归', () => {
  it('可加载（含业务结论插槽）', async () => {
    const mod = await import('../src/components/PrecisionWorkspace.vue')
    expect(mod.default).toBeTruthy()
    expect(typeof mod.default).toBe('object')
  })
})
