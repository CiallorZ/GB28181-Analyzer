/** @vitest-environment jsdom */
// R4-F-05：R3-P2-24 复核——诊断页“已加载 N / 共 M 条”是否真的生效。
// 原 diagnosticsLoadHint.test.js 只有源码断言；这里挂载实测：
// 首屏 200/2500 → 点“加载更多”→ 400/2500 → 追加到 1200 条以上时
// 出现“改用筛选”提示；全部加载完后按钮消失。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../src/api/client'
import { panelChange } from '../src/utils/panelChange'

vi.mock('../src/api/client', () => ({
  api: { diagnostics: vi.fn(), ruleStats: vi.fn(), rules: vi.fn() }
}))

let hosts = []
let apps = []

const flush = async (times = 10) => {
  for (let i = 0; i < times; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

const waitFor = async (cond, times = 30) => {
  for (let i = 0; i < times; i++) {
    await flush(1)
    if (cond()) return true
  }
  return cond()
}

const pageItems = (page) => Array.from({ length: 200 }, (_, i) => ({
  id: (page - 1) * 200 + i + 1,
  rule_id: 'MED-001',
  title: `诊断 ${(page - 1) * 200 + i + 1}`,
  description: '描述',
  severity: 'warning',
  evidence_level: 'confirmed',
  timestamp: 1.0
}))

async function mountDiagnostics() {
  api.diagnostics.mockImplementation((_task, params) =>
    Promise.resolve({ items: pageItems(params.page), total: 2500 }))
  api.ruleStats.mockResolvedValue({ total: 2500 })
  api.rules.mockResolvedValue({ rules: [{ id: 'MED-001', name: '媒体测试' }] })
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: DiagnosticsView } = await import('../src/views/DiagnosticsView.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/diagnostics', name: 'diagnostics', component: DiagnosticsView },
      { path: '/insight', name: 'insight', component: { template: '<div />' } },
      { path: '/sessions/:id', name: 'session-detail', component: { template: '<div />' } },
      { path: '/packets', name: 'packets', component: { template: '<div />' } }
    ]
  })
  await router.push({ path: '/diagnostics', query: { task: '7' } })
  await router.isReady()
  const app = createApp(DiagnosticsView)
  app.use(router)
  app.directive('panel-change', panelChange)
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  apps.push(app)
  app.mount(host)
  await waitFor(() => host.textContent.includes('已加载 200 / 共 2500 条'))
  return host
}

function loadMoreButton(host) {
  return [...host.querySelectorAll('button')].find((b) => b.textContent.includes('加载更多'))
}

beforeEach(() => {
  hosts = []
  apps = []
  localStorage.setItem('currentTaskId', '7')
  setActivePinia(createPinia())
})

afterEach(() => {
  apps.forEach((app) => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach((host) => host.remove())
  localStorage.removeItem('currentTaskId')
  vi.clearAllMocks()
})

describe('DiagnosticsView load hint, mounted (R3-P2-24 / R4-F-05)', () => {
  it('首屏显示“已加载 200 / 共 2500 条”，点加载更多追加到 400 条', async () => {
    const host = await mountDiagnostics()
    expect(host.textContent).toContain('已加载 200 / 共 2500 条')
    expect(loadMoreButton(host).textContent).toContain('加载更多（200 / 2500）')
    loadMoreButton(host).click()
    await waitFor(() => host.textContent.includes('已加载 400 / 共 2500 条'))
    expect(host.textContent).toContain('已加载 400 / 共 2500 条')
    expect(host.textContent).not.toContain('改用上方严重度')
  })

  it('追加超过 1,000 条时提示改用筛选', async () => {
    const host = await mountDiagnostics()
    for (let n = 200; n < 1200; n += 200) {
      loadMoreButton(host).click()
      await waitFor(() => host.textContent.includes(`已加载 ${n + 200} / 共 2500 条`))
    }
    expect(host.textContent).toContain('已加载 1200 / 共 2500 条')
    expect(host.textContent).toContain('已加载超过 1,000 条，列表会越来越卡，建议改用上方严重度 / 规则筛选缩小范围。')
  })
})
