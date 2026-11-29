/** @vitest-environment jsdom */
// AiConsultStatusChip：五种会诊状态的文案与 data-status 映射。
// 挂载方式沿用 confirmDialog.test.js（jsdom + Vue 原生 createApp，不引入 test-utils）。
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createApp, nextTick } from 'vue'
import AiConsultStatusChip from '../src/components/AiConsultStatusChip.vue'

let hosts = []
let apps = []

function mountChip(props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const app = createApp(AiConsultStatusChip, props)
  apps.push(app)
  app.mount(host)
  return { app, host }
}

beforeEach(() => {
  hosts = []
  apps = []
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
})

describe('AiConsultStatusChip', () => {
  it.each([
    ['idle', '未会诊'],
    ['running', '会诊中'],
    ['done', '已完成'],
    ['failed', '失败可重试'],
    ['no-key', '未配置密钥，规则诊断可用']
  ])('状态 %s 显示文案“%s”', async (status, label) => {
    const { host } = mountChip({ status })
    await nextTick()
    const chip = host.querySelector('[role="status"]')
    expect(chip).toBeTruthy()
    expect(chip.getAttribute('data-status')).toBe(status)
    expect(chip.textContent).toContain(label)
  })

  it('默认状态为未会诊', async () => {
    const { host } = mountChip()
    await nextTick()
    expect(host.querySelector('[role="status"]').textContent).toContain('未会诊')
  })

  it('label 可覆盖默认文案', async () => {
    const { host } = mountChip({ status: 'done', label: '已出报告' })
    await nextTick()
    expect(host.querySelector('[role="status"]').textContent).toContain('已出报告')
  })
})
