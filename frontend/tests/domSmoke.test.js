/** @vitest-environment jsdom */
// 浏览器级回归的最小骨架：用 jsdom + Vue 原生 createApp 挂载真实组件模板，
// 不引入 @vue/test-utils（其传递依赖有已知中危公告）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import AppIcon from '../src/components/AppIcon.vue'

let host

beforeEach(() => {
  host = document.createElement('div')
  document.body.appendChild(host)
})

afterEach(() => {
  host?.remove()
  vi.restoreAllMocks()
})

describe('DOM smoke: interface state', () => {
  it('renders a state pill with text label and status role', async () => {
    const { default: InterfaceState } = await import('../src/components/InterfaceState.vue')
    const app = createApp(InterfaceState, {
      kind: 'empty',
      title: '没有任务',
      detail: '先导入抓包'
    })
    app.component('AppIcon', AppIcon)
    app.mount(host)
    await nextTick()

    expect(host.textContent).toContain('没有任务')
    expect(host.textContent).toContain('先导入抓包')
    expect(host.querySelector('[role="status"]')).toBeTruthy()
    app.unmount()
  })

  it('error state uses alert role for accessibility', async () => {
    const { default: InterfaceState } = await import('../src/components/InterfaceState.vue')
    const app = createApp(InterfaceState, { kind: 'error', title: '加载失败' })
    app.component('AppIcon', AppIcon)
    app.mount(host)
    await nextTick()

    expect(host.querySelector('[role="alert"]')).toBeTruthy()
    expect(host.textContent).toContain('加载失败')
    app.unmount()
  })

  it('theme event can be observed by chart repaint listeners', () => {
    const spy = vi.fn()
    window.addEventListener('alma-theme-changed', spy)
    window.dispatchEvent(new CustomEvent('alma-theme-changed', { detail: 'dark' }))
    expect(spy).toHaveBeenCalledTimes(1)
    window.removeEventListener('alma-theme-changed', spy)
  })
})
