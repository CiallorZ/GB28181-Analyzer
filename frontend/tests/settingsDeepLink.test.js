/** @vitest-environment jsdom */
// F-06：设置页 ?tab= 深链——挂载时按 route.query.tab 置 activeTab，非法值忽略。
/* global process */
// 挂载方式沿用 confirmDialog.test.js（jsdom + Vue 原生 createApp，不引入 test-utils）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { api } from '../src/api/client'
import { panelChange } from '../src/utils/panelChange'

vi.mock('../src/api/client', () => ({
  api: {
    health: vi.fn(),
    tools: vi.fn(),
    storageUsage: vi.fn(),
    storageAudit: vi.fn(),
    rules: vi.fn()
  }
}))

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')
let hosts = []
let apps = []

const flush = async () => {
  for (let i = 0; i < 10; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

async function mountSettings(query) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: SettingsView } = await import('../src/views/SettingsView.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/settings', component: SettingsView }
    ]
  })
  await router.push({ path: '/settings', query })
  await router.isReady()
  const app = createApp(SettingsView)
  app.use(router)
  app.directive('panel-change', panelChange)
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  app.provide('workspaceAppearance', { appearance: ref('light'), chooseAppearance: vi.fn() })
  apps.push(app)
  app.mount(host)
  await flush()
  return host
}

function activeTabKey(host) {
  const btn = host.querySelector('.settings-tab.on')
  return btn ? btn.id.replace('settings-tab-', '') : null
}

beforeEach(() => {
  hosts = []
  apps = []
  api.health.mockResolvedValue({ dependencies: {} })
  api.tools.mockResolvedValue({ tools: {} })
  api.storageUsage.mockResolvedValue({ policy: null })
  api.storageAudit.mockResolvedValue([])
  api.rules.mockResolvedValue({ rules: [] })
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
  vi.clearAllMocks()
})

describe('settings ?tab= deep link (F-06)', () => {
  it('?tab=dependencies 落到「运行依赖」分区', async () => {
    const host = await mountSettings({ tab: 'dependencies' })
    expect(activeTabKey(host)).toBe('dependencies')
    expect(host.querySelector('#settings-panel-dependencies')).not.toBeNull()
  })

  it.each(['storage', 'rules', 'interface'])('?tab=%s 落到对应分区', async (tab) => {
    const host = await mountSettings({ tab })
    expect(activeTabKey(host)).toBe(tab)
  })

  it('非法 tab 值忽略，保持默认 interface 分区', async () => {
    const host = await mountSettings({ tab: 'nope' })
    expect(activeTabKey(host)).toBe('interface')
  })

  it('无 tab 参数时保持默认 interface 分区', async () => {
    const host = await mountSettings({})
    expect(activeTabKey(host)).toBe('interface')
  })

  it('三处依赖横幅都链到 /settings?tab=dependencies', () => {
    expect(src('src/components/CaptureIntake.vue'))
      .toContain('to="/settings?tab=dependencies"')
    expect(src('src/views/MediaView.vue'))
      .toContain('to="/settings?tab=dependencies"')
    expect(src('src/views/WorkbenchView.vue'))
      .toContain('to="/settings?tab=dependencies"')
    for (const file of [
      'src/components/CaptureIntake.vue', 'src/views/MediaView.vue', 'src/views/WorkbenchView.vue'
    ]) {
      expect(src(file)).not.toMatch(/to="\\/settings"/)
    }
  })
})

async function mountSettingsWithRouter(query) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: SettingsView } = await import('../src/views/SettingsView.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/settings', component: SettingsView }
    ]
  })
  await router.push({ path: '/settings', query })
  await router.isReady()
  const app = createApp(SettingsView)
  app.use(router)
  app.directive('panel-change', panelChange)
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  app.provide('workspaceAppearance', { appearance: ref('light'), chooseAppearance: vi.fn() })
  apps.push(app)
  app.mount(host)
  await flush()
  return { host, router }
}

describe('settings ?tab= same-route navigation (R4-F-02)', () => {
  it('已在设置页时再跳 /settings?tab=dependencies 也切换分区', async () => {
    const { host, router } = await mountSettingsWithRouter({})
    expect(activeTabKey(host)).toBe('interface')
    // 同路由导航：组件不重挂载，onMounted 不再跑，靠 query watcher 切换。
    await router.push({ path: '/settings', query: { tab: 'dependencies' } })
    await flush()
    expect(activeTabKey(host)).toBe('dependencies')
    expect(host.querySelector('#settings-panel-dependencies')).not.toBeNull()
  })

  it('同路由跳非法 tab 值时保持当前分区不动', async () => {
    const { host, router } = await mountSettingsWithRouter({ tab: 'storage' })
    expect(activeTabKey(host)).toBe('storage')
    await router.push({ path: '/settings', query: { tab: 'nope' } })
    await flush()
    expect(activeTabKey(host)).toBe('storage')
  })

  it('同路由跳裸 /settings（tab 缺失）时显式回到默认 interface 分区 (R5-F-05)', async () => {
    const { host, router } = await mountSettingsWithRouter({ tab: 'dependencies' })
    expect(activeTabKey(host)).toBe('dependencies')
    await router.push({ path: '/settings' })
    await flush()
    expect(activeTabKey(host)).toBe('interface')
    expect(host.querySelector('#settings-panel-interface')).not.toBeNull()
  })
})

describe('settings KEEP_TASKS=0 notice (D-06)', () => {
  it('keep_tasks 为 0 时存储分区显示“本次不删、下次仍会删”醒目提示', async () => {
    api.storageUsage.mockResolvedValue({
      policy: { keep_tasks: 0, keep_days: 7, disk_budget_mb: 2048 }
    })
    const host = await mountSettings({ tab: 'storage' })
    expect(host.textContent).toContain('刚完成的任务本次不删，下次自动清理触发时仍会删')
  })

  it('keep_tasks 不为 0 时不显示该提示', async () => {
    api.storageUsage.mockResolvedValue({
      policy: { keep_tasks: 5, keep_days: 7, disk_budget_mb: 2048 }
    })
    const host = await mountSettings({ tab: 'storage' })
    expect(host.textContent).not.toContain('刚完成的任务本次不删')
  })
})
