/** @vitest-environment jsdom */
// AiFocusButton：API 保持原样（focus 必填、label 可选、点击走 store.openAiPanel），
// 只验证外观层面的默认文案与无 Key 仍可点。
// 挂载方式沿用 confirmDialog.test.js（jsdom + Vue 原生 createApp，不引入 test-utils）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useTaskStore } from '../src/stores/task'
import AiFocusButton from '../src/components/AiFocusButton.vue'

vi.mock('../src/api/client', () => ({
  api: { activeTasks: vi.fn() }
}))

let hosts = []
let apps = []

function mountButton(props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const pinia = createPinia()
  const app = createApp(AiFocusButton, { focus: 'sip', ...props })
  app.use(pinia)
  apps.push(app)
  app.mount(host)
  return { app, host, store: useTaskStore(pinia) }
}

beforeEach(() => {
  hosts = []
  apps = []
  setActivePinia(createPinia())
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
  vi.restoreAllMocks()
})

describe('AiFocusButton', () => {
  it('不传 label 时默认文案为“用 AI 复核本页结论”', async () => {
    const { host, store } = mountButton()
    store.task = { status: 'completed' }
    await nextTick()
    const button = host.querySelector('button')
    expect(button).toBeTruthy()
    expect(button.textContent).toContain('用 AI 复核本页结论')
    expect(button.textContent).toContain('请专家看一眼')
  })

  it('显式传 label 时仍显示传入的文案（调用约定不变）', async () => {
    const { host, store } = mountButton({ label: 'DeepSeek · 核对信令' })
    store.task = { status: 'completed' }
    await nextTick()
    expect(host.querySelector('button').textContent).toContain('DeepSeek · 核对信令')
  })

  it('点击打开面板并带上 focus 视角', async () => {
    const { host, store } = mountButton({ focus: 'media' })
    store.task = { status: 'completed' }
    await nextTick()
    host.querySelector('button').click()
    expect(store.aiPanelOpen).toBe(true)
    expect(store.aiFocus).toBe('media')
  })

  it('任务未完成时不渲染（与改动前一致）', async () => {
    const { host, store } = mountButton()
    store.task = { status: 'analyzing' }
    await nextTick()
    expect(host.querySelector('button')).toBeNull()
  })
})
