/** @vitest-environment jsdom */
// R3-P2-16：报文列表单次拉 50,000 行——弱网/低配机上首屏等待长且无提示。
// 本轮先加明确的加载提示（分段预取改动面大，见差距清单后续方案）。
// 挂载实测：api.packets 挂起时提示可见，返回后提示消失、行渲染出来；
// 嵌入视图（pageSize 8）不显示 50,000 行提示。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../src/api/client'

vi.mock('../src/api/client', () => ({
  api: { packets: vi.fn(), packet: vi.fn(), task: vi.fn() }
}))

let hosts = []
let apps = []

const flush = async (times = 10) => {
  for (let i = 0; i < times; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

// 条件等待：比固定 flush 次数稳，避免 promise 链 + Vue 重渲染的时序抖动。
const waitFor = async (cond, times = 30) => {
  for (let i = 0; i < times; i++) {
    await flush(1)
    if (cond()) return true
  }
  return cond()
}

async function mountPackets({ embedded = false, packetsImpl } = {}) {
  api.packets.mockImplementation(packetsImpl)
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: PacketsView } = await import('../src/views/PacketsView.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/packets', name: 'packets', component: PacketsView }
    ]
  })
  await router.push({ path: '/packets', query: { task: '7' } })
  await router.isReady()
  const app = createApp(PacketsView, { embedded })
  app.use(router)
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  app.component('PaneDivider', { template: '<div />' })
  app.component('PageNav', { props: ['title', 'sub', 'crumbs'], template: '<div />' })
  apps.push(app)
  app.mount(host)
  await flush()
  return host
}

const rows = [
  { id: 1, packet_number: 1, timestamp: 0.1, protocol: 'SIP', source_ip: '10.0.0.1', source_port: 5060, destination_ip: '10.0.0.2', destination_port: 5060, length: 100, summary: 'INVITE' }
]

beforeEach(() => {
  hosts = []
  apps = []
  localStorage.setItem('currentTaskId', '7')
  setActivePinia(createPinia())
  api.task.mockResolvedValue({ id: 7, status: 'completed', summary: {} })
})

afterEach(() => {
  apps.forEach((app) => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach((host) => host.remove())
  localStorage.removeItem('currentTaskId')
  vi.clearAllMocks()
})

describe('PacketsView 50k load hint (R3-P2-16)', () => {
  it('加载 50,000 行窗口时显示明确提示，返回后提示消失', async () => {
    let resolvePackets
    const pending = new Promise((resolve) => { resolvePackets = resolve })
    const host = await mountPackets({ packetsImpl: () => pending })
    // 挂载即触发 load（immediate watcher），请求挂起时提示可见。
    expect(host.textContent).toContain('读取中…')
    expect(host.textContent).toContain('单次最多读取 50,000 行，大任务可能需要几秒。')
    expect(api.packets).toHaveBeenCalledWith(
      7, expect.objectContaining({ page: 1, page_size: 50000 }))
    resolvePackets({ items: rows, total: 1 })
    expect(await waitFor(() => !host.querySelector('.loading-state'))).toBe(true)
    expect(host.textContent).not.toContain('单次最多读取 50,000 行')
    expect(host.querySelectorAll('tbody tr')).toHaveLength(1)
  })

  it('嵌入视图不显示 50,000 行提示（只取 8 行）', async () => {
    const host = await mountPackets({
      embedded: true,
      packetsImpl: () => new Promise(() => {})
    })
    // 嵌入视图挂载时不自动加载（immediate watcher 只在非嵌入时生效），
    // 由嵌入筛选表单提交触发 load。
    expect(host.querySelector('.loading-state')).toBeNull()
    host.querySelector('.packet-filters button').click()
    await flush()
    expect(host.textContent).toContain('读取中…')
    expect(host.textContent).not.toContain('单次最多读取 50,000 行')
    expect(api.packets).toHaveBeenCalledWith(
      7, expect.objectContaining({ page: 1, page_size: 8 }))
  })
})
