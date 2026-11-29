/** @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, nextTick } from 'vue'
import NatTopology from '../src/components/NatTopology.vue'

let app
let host

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
})

async function mount(sessions) {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(NatTopology, { sessions })
  app.mount(host)
  await nextTick()
}

const mismatch = {
  session_id: 7,
  device_id: '34020000001310000001',
  confidence: 'confirmed',
  summary: 'SDP 声明与实际 RTP 的 IP 不一致',
  declared: { ip: '192.168.1.10', port: 9000, transport: 'RTP/AVP', ssrc: '0A1B' },
  actual: { src_ip: '192.168.1.10', src_port: 5000, dst_ip: '10.12.0.18', dst_port: 9000, ssrc: 0x0A1B },
  nat: { public_ip: '10.12.0.18', public_port: 9000, inferred: true, basis: '私网到公网' },
  mismatches: [{ kind: 'ip', declared: '192.168.1.10', actual: '10.12.0.18', message: 'SDP 声明 192.168.1.10，实际 10.12.0.18' }],
  nodes: [
    { id: 'device:7', kind: 'device', label: '设备', address: '192.168.1.10:5000', tone: 'neutral' },
    { id: 'nat:7', kind: 'nat', label: 'NAT 出口', address: '10.12.0.18:9000', tone: 'warning' },
    { id: 'platform:7', kind: 'platform', label: 'SIP 平台', address: '10.12.0.18', tone: 'neutral' },
    { id: 'media:7', kind: 'media', label: '媒体接收端', address: '10.12.0.18:9000', tone: 'error' }
  ],
  edges: [
    { id: 'actual:7', source: 'device:7', target: 'media:7', kind: 'actual', label: 'RTP 实际', mismatch: true, detail: '抓包实际流向 10.12.0.18:9000' },
    { id: 'declared:7', source: 'device:7', target: 'media:7', kind: 'declared', label: 'SDP 声明', mismatch: true, detail: 'SDP 声明 192.168.1.10:9000' }
  ]
}

describe('NatTopology', () => {
  it('renders declared vs actual paths and mismatch markers', async () => {
    await mount([mismatch])
    expect(host.querySelector('.topo-card.error')).toBeTruthy()
    expect(host.textContent).toContain('SDP 声明')
    expect(host.textContent).toContain('NAT 后实际')
    expect(host.textContent).toContain('NAT 出口')
    expect(host.querySelectorAll('.topo-mismatches li').length).toBe(1)
    expect(host.textContent).toContain('IP 不一致')
    expect(host.querySelector('.topo-svg').getAttribute('aria-label')).toContain('拓扑')
  })

  it('supports keyboard/click detail and a text alternative', async () => {
    await mount([mismatch])
    const node = host.querySelector('.topo-node')
    expect(node.getAttribute('role')).toBe('button')
    node.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await nextTick()
    expect(host.querySelector('.topo-detail').textContent).toContain('NAT 出口')
    expect(host.querySelector('details.topo-text')).toBeTruthy()
  })

  it('uses warning/neutral styles for missing evidence, not alert red', async () => {
    const missing = {
      ...mismatch,
      confidence: 'insufficient',
      summary: '没有可用于拓扑核对的 SDP 或 RTP 数据',
      declared: null,
      actual: null,
      nat: null,
      mismatches: [
        { kind: 'sdp_missing', declared: null, actual: null, message: '未发现 SDP 媒体行' },
        { kind: 'media_missing', declared: null, actual: null, message: '未捕获 RTP' }
      ]
    }
    await mount([missing])
    expect(host.querySelector('.topo-card.error')).toBeNull()
    const items = [...host.querySelectorAll('.topo-mismatches li')]
    expect(items.map(item => item.className)).toEqual(['sdp_missing', 'media_missing'])
    // 控制线、节点等所有声明为 button 的元素都可聚焦。
    const buttons = [...host.querySelectorAll('[role="button"]')]
    expect(buttons.length).toBeGreaterThanOrEqual(4)
    expect(buttons.every(button => button.getAttribute('tabindex') === '0')).toBe(true)
  })

  it('shows a clear empty state without sessions', async () => {
    await mount([])
    expect(host.textContent).toContain('没有可用于拓扑核对的会话')
    expect(host.querySelector('.topo-svg')).toBeNull()
  })
})