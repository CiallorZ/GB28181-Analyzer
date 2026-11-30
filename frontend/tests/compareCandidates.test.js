/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import CompareCandidates from '../src/components/CompareCandidates.vue'
import { candidateKey, confirmedPairs, toggleSelected } from '../src/utils/pairing'

let app
let host

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
})

const item = {
  session_a: { id: 1, device_id: 'dev-a', call_ids: ['old'] },
  session_b: { id: 2, device_id: 'dev-b', call_ids: ['new'] },
  score: 70,
  confidence: 'high',
  time_delta: 0,
  evidence: [
    { key: 'ssrc', label: 'SSRC 一致', detail: '0a1b2c3d' },
    { key: 'time', label: '时间窗重叠', detail: 'A 0–10 / B 1–11' }
  ]
}

async function mount(props) {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(CompareCandidates, props)
  app.mount(host)
  await nextTick()
}

describe('CompareCandidates', () => {
  it('lists evidence and keeps candidates unselected by default', async () => {
    const toggle = vi.fn()
    await mount({ items: [item], selected: [], onToggle: toggle })
    expect(host.querySelector('.cand-row.high')).toBeTruthy()
    expect(host.textContent).toContain('SSRC 一致')
    expect(host.textContent).toContain('置信度 高')
    const checkbox = host.querySelector('input[type="checkbox"]')
    expect(checkbox.checked).toBe(false)
    checkbox.dispatchEvent(new Event('change'))
    expect(toggle).toHaveBeenCalledWith(candidateKey(item))
  })

  it('marks confirmed rows and explains nothing is auto-bound', async () => {
    await mount({ items: [item], selected: [candidateKey(item)] })
    expect(host.querySelector('.cand-row.chosen')).toBeTruthy()
    expect(host.querySelector('input').checked).toBe(true)
    expect(host.textContent).toContain('不会自动绑定')
  })

  it('shows an explicit reason when no candidates exist', async () => {
    await mount({ items: [], reason: '两侧没有重叠时间窗（±3 秒）', windowSeconds: 3 })
    expect(host.textContent).toContain('没有重叠时间窗')
  })
})

describe('pairing utilities', () => {
  it('builds confirmed pairs only from selected candidates', () => {
    const second = { ...item, session_a: { id: 3 }, session_b: { id: 4 }, confidence: 'low' }
    const selected = [candidateKey(item)]
    expect(confirmedPairs(selected, [item, second])).toEqual([
      { session_a_id: 1, session_b_id: 2, confidence: 'high' }
    ])
    expect(toggleSelected(selected, item)).toEqual([])
    expect(toggleSelected([], second)).toEqual(['3:4'])
  })
})