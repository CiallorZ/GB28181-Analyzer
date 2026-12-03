import { describe, expect, it } from 'vitest'
import { PLAYBACK_PHASES, PLAYBACK_SOURCE, phaseDirectionLabel } from '../src/utils/playbackPhases'

// GB/T 28181-2016 §9.2.2.1 客户端主动发起的实时视音频点播，端到端简化时序。
describe('playback phases follow GB/T 28181-2016 §9.2.2.1', () => {
  it('names the governing clause', () => {
    expect(PLAYBACK_SOURCE).toContain('GB/T 28181-2016 §9.2.2.1')
  })

  it('runs INVITE → 200 OK → ACK → media → BYE → 200 OK in order', () => {
    const labels = PLAYBACK_PHASES.map(p => p.label)
    expect(labels).toEqual([
      'INVITE', '100 Trying', '180 Ringing', '200 OK',
      'ACK', 'RTP / PS', 'BYE', '200 OK'
    ])
    // 媒体只在 ACK 之后、BYE 之前出现。
    expect(labels.indexOf('RTP / PS')).toBeGreaterThan(labels.indexOf('ACK'))
    expect(labels.indexOf('RTP / PS')).toBeLessThan(labels.indexOf('BYE'))
  })

  it('directions alternate between platform and device', () => {
    expect(PLAYBACK_PHASES.map(phaseDirectionLabel)).toEqual([
      '平台 → 设备', '设备 → 平台', '设备 → 平台', '设备 → 平台',
      '平台 → 设备', '设备 → 平台', '平台 → 设备', '设备 → 平台'
    ])
  })

  it('carries the SDP offer/answer fields on INVITE and 200 OK', () => {
    const [invite, , , ok] = PLAYBACK_PHASES
    expect(invite.fields).toContain('s=Play')
    expect(invite.fields).toContain('c=')
    expect(invite.fields).toContain('y=SSRC')
    expect(ok.fields).toContain('SDP Answer')
    expect(ok.fields).toContain('y=SSRC')
  })

  it('marks 180 Ringing optional and nothing else', () => {
    expect(PLAYBACK_PHASES.filter(p => p.optional).map(p => p.label)).toEqual(['180 Ringing'])
  })

  it('gives every step a session state and a key-fields note', () => {
    for (const phase of PLAYBACK_PHASES) {
      expect(phase.state.length).toBeGreaterThan(0)
      expect(phase.fields.length).toBeGreaterThan(0)
      expect(phase.detail.length).toBeGreaterThan(0)
    }
    const states = PLAYBACK_PHASES.map(p => p.state)
    expect(new Set(states).size).toBe(states.length)
  })

  it('ends terminated and never re-opens the session', () => {
    expect(PLAYBACK_PHASES.at(-1).state).toBe('会话已终止')
    expect(PLAYBACK_PHASES.at(-1).label).toBe('200 OK')
  })
})
