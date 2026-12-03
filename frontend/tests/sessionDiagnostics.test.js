// R5-F-01：sessionDiagnostics 是一元签名时，调用方传的 { page_size: 200 }
// 被静默丢弃，实际只取后端默认 50 条。改为 (id, params) 后，参数必须真的
// 发到请求上（axios mock 挡掉网络，只断言 client.js 自身的取数逻辑）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mockGet = vi.hoisted(() => vi.fn())
const mockUse = vi.hoisted(() => vi.fn())
vi.mock('axios', () => ({
  default: {
    create: () => ({ get: mockGet, interceptors: { response: { use: mockUse } } })
  }
}))

beforeEach(() => {
  vi.resetModules()
  mockGet.mockReset()
  mockGet.mockResolvedValue({ data: { items: [] } })
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('sessionDiagnostics (R5-F-01)', () => {
  it('page_size: 200 真的发到请求上，不再静默丢弃', async () => {
    const { api } = await import('../src/api/client.js')
    await api.sessionDiagnostics(7, { page_size: 200 })
    expect(mockGet).toHaveBeenCalledTimes(1)
    expect(mockGet).toHaveBeenCalledWith('/sessions/7/diagnostics', { params: { page_size: 200 } })
  })

  it('不传 params 时仍能取数（与 sessionSip/sessionTimeline 同口径）', async () => {
    const { api } = await import('../src/api/client.js')
    await api.sessionDiagnostics(7)
    expect(mockGet).toHaveBeenCalledWith('/sessions/7/diagnostics', { params: undefined })
  })
})
