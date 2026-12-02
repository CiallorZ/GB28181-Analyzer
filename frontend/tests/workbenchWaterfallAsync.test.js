/** @vitest-environment jsdom */
/* global process */
// R4-F-01：结果瀑布区异步化——编码 / 诊断 / 报文三块正文拆为异步子组件
// （WorkbenchCodecBody / WorkbenchDiagBody / WorkbenchPacketBody），
// 外壳仍留 WorkbenchView；ShortcutsHelp 同批改异步。
// 挂载方式沿用 settingsDeepLink.test.js（jsdom + Vue 原生 createApp）。
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import WorkbenchCodecBody from '../src/components/WorkbenchCodecBody.vue'
import WorkbenchDiagBody from '../src/components/WorkbenchDiagBody.vue'
import WorkbenchPacketBody from '../src/components/WorkbenchPacketBody.vue'

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')
let hosts = []
let apps = []

const flush = async () => {
  for (let i = 0; i < 10; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

function mount(Component, props) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const app = createApp(Component, props)
  apps.push(app)
  app.mount(host)
  return host
}

afterEach(() => {
  apps.forEach((app) => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach((host) => host.remove())
  hosts = []
  apps = []
})

const codecList = [
  { id: 1, ssrc: 1234, codec: 'H264', width: 1920, height: 1080,
    frameCount: 120, keyframeCount: 4,
    ps: { video: { profile: 'High', level: 40, bit_depth: 8, has_sps: true, has_pps: true }, pack_count: 60 } },
  { id: 2, ssrc: 5678, codec: null, width: null, height: null,
    frameCount: null, keyframeCount: null, ps: null }
]
const codecSummary = { codecs: ['H264'], resolution: '1920×1080', totalFrames: 120, totalKeyframes: 4 }

describe('WorkbenchCodecBody (R4-F-01)', () => {
  it('渲染编码 KPI 与编码表（未识别行显示“未识别”）', async () => {
    const host = mount(WorkbenchCodecBody, { codecList, codecSummary })
    await flush()
    expect(host.textContent).toContain('H264')
    expect(host.textContent).toContain('1920×1080')
    expect(host.textContent).toContain('120')
    expect(host.querySelectorAll('tbody tr')).toHaveLength(2)
    expect(host.textContent).toContain('未识别')
  })

  it('空列表显示无数据空态，不渲染表格', async () => {
    const host = mount(WorkbenchCodecBody, {
      codecList: [],
      codecSummary: { codecs: [], resolution: null, totalFrames: null, totalKeyframes: null }
    })
    await flush()
    expect(host.textContent).toContain('没有可解析的视频 ES 数据')
    expect(host.querySelector('table')).toBeNull()
  })
})

const diagnostics = Array.from({ length: 10 }, (_, i) => ({
  id: i + 1, rule_id: 'MED-001', title: `诊断 ${i + 1}`,
  description: `描述 ${i + 1}`, severity: i === 0 ? 'critical' : 'warning',
  evidence_level: 'confirmed', device_id: '34020000001320000001',
  timestamp: 1.5, session_id: 7
}))

describe('WorkbenchDiagBody (R4-F-01)', () => {
  it('只取前 8 条，严重度与证据等级有中文标签', async () => {
    const host = mount(WorkbenchDiagBody, { diagnostics })
    await flush()
    expect(host.querySelectorAll('.diag-item')).toHaveLength(8)
    expect(host.textContent).toContain('严重')
    expect(host.textContent).toContain('已确认')
    expect(host.textContent).not.toContain('诊断 10')
  })

  it('点“会话 #N →”发出 go-session 事件', async () => {
    const onGoSession = vi.fn()
    const host = mount(WorkbenchDiagBody, { diagnostics, 'onGo-session': onGoSession })
    await flush()
    host.querySelector('.di-link').dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await flush()
    expect(onGoSession).toHaveBeenCalledWith(7)
  })

  it('空列表显示“未发现异常”', async () => {
    const host = mount(WorkbenchDiagBody, { diagnostics: [] })
    await flush()
    expect(host.textContent).toContain('未发现异常')
  })
})

const packets = [
  { id: 1, packet_number: 11, timestamp: 0.123, protocol: 'SIP',
    source_ip: '192.168.1.2', source_port: 5060, destination_ip: '192.168.1.3', destination_port: 5060, length: 512 },
  { id: 2, packet_number: 12, timestamp: 0.456, protocol: 'RTP',
    source_ip: '192.168.1.2', source_port: 5000, destination_ip: '192.168.1.3', destination_port: 5000, length: 1200 }
]

describe('WorkbenchPacketBody (R4-F-01)', () => {
  it('渲染报文行，点击行发出 go-packet（帧号）', async () => {
    const onGoPacket = vi.fn()
    const host = mount(WorkbenchPacketBody, { packets, 'onGo-packet': onGoPacket })
    await flush()
    expect(host.querySelectorAll('tbody tr')).toHaveLength(2)
    expect(host.textContent).toContain('192.168.1.2:5060')
    host.querySelector('tbody tr').dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await flush()
    expect(onGoPacket).toHaveBeenCalledWith(11)
  })

  it('空列表显示“暂无报文”', async () => {
    const host = mount(WorkbenchPacketBody, { packets: [] })
    await flush()
    expect(host.textContent).toContain('暂无报文')
  })
})

describe('waterfall async wiring (R4-F-01)', () => {
  it('WorkbenchView 三块正文走 asyncView（加载中 / 失败态 / 10 秒超时）', () => {
    const wb = src('src/views/WorkbenchView.vue')
    for (const name of ['WorkbenchCodecBody', 'WorkbenchDiagBody', 'WorkbenchPacketBody']) {
      expect(wb).toContain(`const ${name} = asyncView(`)
    }
    expect(wb).toContain('<WorkbenchCodecBody :codec-list="codecList" :codec-summary="codecSummary" />')
    expect(wb).toContain('<WorkbenchDiagBody :diagnostics="diagnostics" @go-session="goSession" />')
    expect(wb).toContain('<WorkbenchPacketBody :packets="packets" @go-packet="goPacket" />')
    // 外壳仍在父组件：滚动监听与章节跳转的目标 id 同步存在。
    for (const id of ['sec-codec', 'sec-diag', 'sec-packet']) {
      expect(wb).toContain(`id="${id}"`)
    }
  })

  it('App.vue 的 ShortcutsHelp 改异步（有失败态与超时，无静态 import）', () => {
    const app = src('src/App.vue')
    expect(app).toContain("loader: () => import('./components/ShortcutsHelp.vue')")
    expect(app).not.toMatch(/^import ShortcutsHelp from/m)
    expect(app).toContain('const ShortcutsHelp = defineAsyncComponent(')
  })
})
