import { describe, expect, it } from 'vitest'
import { dialogStateForMessage, inviteLatency } from '../src/utils/sipPhases'

describe('INVITE response latency', () => {
  it('does not use a BYE response when the INVITE response is missing', () => {
    expect(inviteLatency([{ label: 'INVITE', t: 0 }, { label: '200 OK', t: 5 }])).toBeNull()
  })
  it('uses the INVITE response and rejects missing or reversed timestamps', () => {
    expect(inviteLatency([{ label: 'INVITE', t: 0 }, { inviteResponse: true, t: 0.1234 }])).toBe(0.123)
    expect(inviteLatency([{ label: 'INVITE', t: 2 }, { inviteResponse: true, t: 1 }])).toBeNull()
    expect(inviteLatency([{ label: 'INVITE', t: null }, { inviteResponse: true, t: 1 }])).toBeNull()
  })
})

describe('dialog state for one replayed message', () => {
  it('walks the on-demand dialog: INVITE → 1xx → 200 OK → ACK → BYE → 200 OK', () => {
    expect(dialogStateForMessage({ is_request: true, method: 'INVITE' })).toBe('呼叫建立中')
    expect(dialogStateForMessage({ is_request: false, status_code: 100 })).toBe('临时响应 · 处理中')
    expect(dialogStateForMessage({ is_request: false, status_code: 180 })).toBe('临时响应 · 振铃中')
    expect(dialogStateForMessage({ is_request: false, status_code: 200, cseq: '1 INVITE' })).toBe('已应答 · 待 ACK 确认')
    expect(dialogStateForMessage({ is_request: true, method: 'ACK' })).toBe('会话已建立')
    expect(dialogStateForMessage({ is_request: true, method: 'BYE' })).toBe('会话终止中')
    expect(dialogStateForMessage({ is_request: false, status_code: 200, cseq: '2 BYE' })).toBe('会话已终止')
  })

  it('tells a 200 OK to INVITE apart from a 200 OK to BYE', () => {
    expect(dialogStateForMessage({ is_request: false, status_code: 200, cseq: '1 INVITE' }))
      .not.toBe(dialogStateForMessage({ is_request: false, status_code: 200, cseq: '2 BYE' }))
  })

  it('marks failures and unknown messages without guessing', () => {
    expect(dialogStateForMessage({ is_request: false, status_code: 486 })).toBe('呼叫失败')
    expect(dialogStateForMessage({ is_request: true, method: 'CANCEL' })).toBe('呼叫已取消')
    expect(dialogStateForMessage(null)).toBe('信令进行中')
    expect(dialogStateForMessage({})).toBe('信令进行中')
  })
})
