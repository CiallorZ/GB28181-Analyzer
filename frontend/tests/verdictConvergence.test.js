/** @vitest-environment jsdom */
// 结论面收敛（F1）与上传/证据视觉重做的回归：只覆盖本次改动的文件，
// 挂载方式沿用 domSmoke.test.js（jsdom + Vue 原生 createApp，不引入 test-utils）。
// InsightView / PrecisionWorkspace / WorkbenchView 挂载需路由 + 真实任务数据，
// 不在本文件硬搭，改由集成时在有后端联调的环境核对。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('../src/api/client', () => ({
  api: { tasks: vi.fn(async () => ({ total: 0, items: [] })) }
}))

let hosts = []
let apps = []

function mount(component, props = {}) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const app = createApp(component, props)
  apps.push(app)
  app.mount(host)
  return { app, host }
}

async function flush() {
  for (let i = 0; i < 5; i++) {
    await nextTick()
    await new Promise(resolve => setTimeout(resolve, 0))
  }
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
  vi.unstubAllGlobals()
})

describe('CaptureEvidence：RTCP 跳过提示与错误原文', () => {
  async function openRtcp(fetchImpl) {
    vi.stubGlobal('fetch', fetchImpl)
    const { default: CaptureEvidence } = await import('../src/components/CaptureEvidence.vue')
    const { host } = mount(CaptureEvidence, { taskId: 7, streams: [] })
    await flush()
    const buttons = [...host.querySelectorAll('.options .btn')]
    const rtcpButton = buttons.find(b => b.textContent.includes('RTCP'))
    rtcpButton.click()
    await flush()
    return host
  }

  it('跳过行数用 warning 徽章展示，丢包率同样用徽章分级', async () => {
    const host = await openRtcp(async () => ({
      ok: true,
      json: async () => ({
        reports: [
          { frame: 10, ssrc: '0x1', loss: 0, lost: 0, jitter: 12, delay: 3 },
          { frame: 11, ssrc: '0x1', loss: 5, lost: 9, jitter: 40, delay: null }
        ],
        skipped: 3
      })
    }))
    const skipped = host.querySelector('.filters .badge.warning')
    expect(skipped).toBeTruthy()
    expect(skipped.textContent).toContain('已跳过 3 行异常数据')
    expect(host.textContent).toContain('5%')
    expect(host.querySelectorAll('tbody .badge.warning').length).toBe(1)
    expect(host.querySelectorAll('tbody .badge.ok').length).toBe(1)
  })

  it('失败时展示服务端 error 原文，不丢成通用文案', async () => {
    vi.stubGlobal('fetch', async () => ({
      ok: false,
      json: async () => ({ error: '拓扑服务不可用' })
    }))
    const { default: CaptureEvidence } = await import('../src/components/CaptureEvidence.vue')
    const { host } = mount(CaptureEvidence, { taskId: 7, streams: [] })
    await flush()
    const topologyButton = [...host.querySelectorAll('.options .btn')]
      .find(b => b.textContent.includes('设备拓扑'))
    topologyButton.click()
    await flush()
    expect(host.textContent).toContain('拓扑服务不可用')
  })
})

describe('AiSummarySection：研判依据数字与会诊入口', () => {
  it('按任务汇总渲染报文 / 会话 / 成功率 / 诊断数，点击开始会诊', async () => {
    const { useTaskStore } = await import('../src/stores/task')
    const store = useTaskStore()
    store.task = {
      summary: {
        packet_count: 1234, session_count: 5, signal_success_rate: 80,
        diagnostics: { critical: 1, warning: 2, info: 3 }
      }
    }
    const { default: AiSummarySection } = await import('../src/components/AiSummarySection.vue')
    const { host } = mount(AiSummarySection)
    await nextTick()
    expect(host.textContent).toContain('1,234')
    expect(host.textContent).toContain('80%')
    // 诊断 = 严重 1 + 警告 2 + 提示 3
    expect(host.querySelector('.ae-facts').textContent).toContain('6')
    host.querySelector('.ae-action').click()
    await nextTick()
    expect(store.aiPanelOpen).toBe(true)
  })
})

describe('CaptureFlow：阶段卡片渲染与导航事件', () => {
  it('渲染 4 个阶段，点击后发出 navigate 并带 stage key', async () => {
    const { useTaskStore } = await import('../src/stores/task')
    useTaskStore().setCurrent(7)
    const { default: CaptureFlow } = await import('../src/components/CaptureFlow.vue')
    const emitted = []
    const stages = [
      { key: 'signal', icon: 'signal', label: '信令会话', value: '2 个会话', detail: 'SIP / SDP', available: true },
      { key: 'media', icon: 'wave', label: '媒体传输', value: '1 条流', detail: '已关联 1', available: true },
      { key: 'video', icon: 'monitor', label: '视频重建', value: '1 条可预览', detail: 'MP4', available: true },
      { key: 'diag', icon: 'file', label: '诊断事件', value: '3 条事件', detail: '0 严重', available: true }
    ]
    const host = document.createElement('div')
    document.body.appendChild(host)
    hosts.push(host)
    const app = createApp({
      render() {
        return h(CaptureFlow, {
          stages, filename: 'demo.pcap', hasSessions: true,
          onNavigate: key => emitted.push(key)
        })
      }
    })
    apps.push(app)
    app.mount(host)
    await nextTick()
    expect(host.textContent).toContain('信令会话')
    expect(host.textContent).toContain('诊断事件')
    host.querySelectorAll('.flow-stages button')[3].click()
    await nextTick()
    expect(emitted).toEqual(['diag'])
  })
})

describe('CaptureIntake：无任务空状态', () => {
  it('历史为空时出现插画空状态，导入与示例抓包一步可达', async () => {
    const { default: CaptureIntake } = await import('../src/components/CaptureIntake.vue')
    const { host } = mount(CaptureIntake, { busy: false, progress: 0, hashProgress: null, error: '' })
    await flush()
    expect(host.textContent).toContain('还没有抓包进来')
    expect(host.querySelector('.intake-empty-art svg')).toBeTruthy()
    const actions = [...host.querySelectorAll('.intake-empty-actions .btn')]
    expect(actions.map(b => b.textContent)).toEqual(
      expect.arrayContaining(['导入抓包', '导入示例抓包'])
    )
  })

  it('哈希阶段显示校验和进度卡片而非裸 progress', async () => {
    const { default: CaptureIntake } = await import('../src/components/CaptureIntake.vue')
    const { host } = mount(CaptureIntake, { busy: true, progress: 0, hashProgress: 42, error: '' })
    await flush()
    expect(host.textContent).toContain('正在计算文件校验和')
    expect(host.textContent).toContain('42%')
    expect(host.querySelector('[role="progressbar"]').getAttribute('aria-valuenow')).toBe('42')
  })
})
