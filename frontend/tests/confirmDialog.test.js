/** @vitest-environment jsdom */
// ConfirmDialog 回归：role/aria、ESC、遮罩、焦点陷阱、焦点归还、最上层优先。
// 挂载方式沿用 domSmoke.test.js（jsdom + Vue 原生 createApp，不引入 test-utils）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'

let hosts = []
let apps = []

function mountDialog(props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  return import('../src/components/ConfirmDialog.vue').then(({ default: ConfirmDialog }) => {
    const app = createApp(ConfirmDialog, {
      title: '删除任务',
      body: '文件与分析结果都会删除。',
      danger: true,
      confirmLabel: '删除',
      ...props
    })
    apps.push(app)
    app.mount(host)
    return { app, host }
  })
}

function keydown(key, target, extra = {}) {
  const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...extra })
  ;(target || document.activeElement || document.body).dispatchEvent(event)
  return event
}

beforeEach(() => {
  hosts = []
  apps = []
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
  document.body.querySelectorAll('button').forEach(b => b.remove())
  vi.restoreAllMocks()
})

describe('ConfirmDialog', () => {
  it('渲染标题与正文，role 为 alertdialog，aria-describedby 指向正文', async () => {
    const { host } = await mountDialog()
    await nextTick()
    const dialog = host.querySelector('[role="alertdialog"]')
    expect(dialog).toBeTruthy()
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(host.textContent).toContain('删除任务')
    expect(host.textContent).toContain('文件与分析结果都会删除。')
    const describedBy = dialog.getAttribute('aria-describedby')
    expect(describedBy).toBeTruthy()
    const body = host.querySelector('#' + describedBy)
    expect(body).toBeTruthy()
    expect(body.textContent).toContain('文件与分析结果都会删除。')
  })

  it('无正文时不设 aria-describedby', async () => {
    const { host } = await mountDialog({ body: '' })
    await nextTick()
    expect(host.querySelector('[role="alertdialog"]').hasAttribute('aria-describedby')).toBe(false)
  })

  it('挂载时聚焦取消按钮', async () => {
    await mountDialog()
    await nextTick()
    expect(document.activeElement?.textContent).toBe('取消')
  })

  it('ESC 取消，点确认按钮确认，点遮罩取消、点框内不取消', async () => {
    const onCancel = vi.fn()
    const onConfirm = vi.fn()
    const { host } = await mountDialog({ onCancel, onConfirm })
    await nextTick()

    keydown('Escape', window)
    expect(onCancel).toHaveBeenCalledTimes(1)

    const buttons = [...host.querySelectorAll('.cd-actions button')]
    buttons[1].click()
    expect(onConfirm).toHaveBeenCalledTimes(1)

    host.querySelector('.cd-overlay').dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(onCancel).toHaveBeenCalledTimes(2)

    host.querySelector('.cd-dialog').dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(onCancel).toHaveBeenCalledTimes(2)
  })

  it('Tab 在两个按钮间循环，不跑到背后页面', async () => {
    const { host } = await mountDialog()
    await nextTick()
    const [cancelBtn, confirmBtn] = [...host.querySelectorAll('.cd-actions button')]
    expect(document.activeElement).toBe(cancelBtn)

    confirmBtn.focus()
    keydown('Tab', confirmBtn)
    expect(document.activeElement).toBe(cancelBtn)

    cancelBtn.focus()
    keydown('Tab', cancelBtn, { shiftKey: true })
    expect(document.activeElement).toBe(confirmBtn)
  })

  it('关闭后焦点回到打开前的触发元素', async () => {
    const trigger = document.createElement('button')
    trigger.textContent = '触发按钮'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)

    const { app } = await mountDialog()
    await nextTick()
    expect(document.activeElement?.textContent).toBe('取消')
    app.unmount()
    await nextTick()
    expect(document.activeElement).toBe(trigger)
  })

  it('两个框同时存在时 ESC 只取消最上层', async () => {
    const onCancelFirst = vi.fn()
    const onCancelSecond = vi.fn()
    const first = await mountDialog({ onCancel: onCancelFirst })
    const second = await mountDialog({ onCancel: onCancelSecond })
    await nextTick()

    keydown('Escape', window)
    expect(onCancelSecond).toHaveBeenCalledTimes(1)
    expect(onCancelFirst).not.toHaveBeenCalled()

    second.app.unmount()
    await nextTick()
    keydown('Escape', window)
    expect(onCancelFirst).toHaveBeenCalledTimes(1)
    void first
  })
})
