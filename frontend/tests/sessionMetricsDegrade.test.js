/** @vitest-environment jsdom */
// R4-F-03：session_metrics 超 12 条流报 422 时，自动取前 12 条降级展示，
// 而不是只留一个“重试”按钮（重试会原样再发同一请求、再次 422）。
/* global process */
import { describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { loadSessionMetrics } from '../src/utils/sessionMetrics'

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')
const err422 = () => {
  const e = new Error('该会话共 15 条媒体流，超过单次返回上限 12 条，请用 stream_id 参数按流筛选')
  e.status = 422
  return e
}
const streams = (n) => Array.from({ length: n }, (_, i) => ({ id: i + 1 }))

describe('loadSessionMetrics (R4-F-03)', () => {
  it('未超限时原样取数，不降级、不多发请求', async () => {
    const api = {
      sessionMetrics: vi.fn().mockResolvedValue({ items: [{ stream_id: 1 }] }),
      sessionMedia: vi.fn()
    }
    const r = await loadSessionMetrics(api, 7, streams(3))
    expect(r).toEqual({ items: [{ stream_id: 1 }], degraded: false, streamTotal: 1 })
    expect(api.sessionMetrics).toHaveBeenCalledTimes(1)
    expect(api.sessionMedia).not.toHaveBeenCalled()
  })

  it('422 时用已加载的流列表取前 12 条，标志降级并报总数', async () => {
    const api = {
      sessionMetrics: vi.fn()
        .mockRejectedValueOnce(err422())
        .mockResolvedValue({ items: [{ stream_id: 1 }] }),
      sessionMedia: vi.fn()
    }
    const r = await loadSessionMetrics(api, 7, streams(15))
    expect(r.degraded).toBe(true)
    expect(r.streamTotal).toBe(15)
    expect(api.sessionMetrics).toHaveBeenCalledTimes(2)
    // 第二次带 stream_id=1..12（可重复参数，后端按流筛选）。
    expect(api.sessionMetrics).toHaveBeenNthCalledWith(2, 7, {
      stream_id: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    })
    expect(api.sessionMedia).not.toHaveBeenCalled()
  })

  it('422 且流列表未加载时先拉媒体列表再降级', async () => {
    const api = {
      sessionMetrics: vi.fn()
        .mockRejectedValueOnce(err422())
        .mockResolvedValue({ items: [{ stream_id: 1 }] }),
      sessionMedia: vi.fn().mockResolvedValue({ items: streams(14) })
    }
    const r = await loadSessionMetrics(api, 7, [])
    expect(r.degraded).toBe(true)
    expect(r.streamTotal).toBe(14)
    expect(api.sessionMedia).toHaveBeenCalledWith(7)
    expect(api.sessionMetrics).toHaveBeenNthCalledWith(2, 7, {
      stream_id: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    })
  })

  it('非 422 错误原样抛出，不尝试降级', async () => {
    const boom = new Error('boom')
    boom.status = 500
    const api = {
      sessionMetrics: vi.fn().mockRejectedValue(boom),
      sessionMedia: vi.fn()
    }
    await expect(loadSessionMetrics(api, 7, streams(15))).rejects.toBe(boom)
    expect(api.sessionMetrics).toHaveBeenCalledTimes(1)
    expect(api.sessionMedia).not.toHaveBeenCalled()
  })

  it('422 但媒体列表为空时抛出原始 422，不静默吞错', async () => {
    const api = {
      sessionMetrics: vi.fn().mockRejectedValue(err422()),
      sessionMedia: vi.fn().mockResolvedValue({ items: [] })
    }
    await expect(loadSessionMetrics(api, 7, [])).rejects.toThrow('超过单次返回上限 12 条')
  })

  it('422 且降级重取也失败时抛出原始 422', async () => {
    const api = {
      sessionMetrics: vi.fn()
        .mockRejectedValueOnce(err422())
        .mockRejectedValue(new Error('second boom')),
      sessionMedia: vi.fn()
    }
    await expect(loadSessionMetrics(api, 7, streams(15))).rejects.toThrow('超过单次返回上限 12 条')
  })
})

describe('session_metrics degrade wiring (R4-F-03)', () => {
  it('client.js 的 sessionMetrics 接受 stream_id 参数（可重复参数写法）', () => {
    const client = src('src/api/client.js')
    expect(client).toContain('sessionMetrics: (id, params) => {')
    expect(client).toContain("query.append('stream_id', sid)")
  })

  it('SessionDetailView 指标面板走降级取数，降级时明示总数', () => {
    const view = src('src/views/SessionDetailView.vue')
    expect(view).toContain('loadSessionMetrics')
    expect(view).toContain('metricsDegraded')
    expect(view).toContain('仅展示前 12 条')
    expect(view).toContain('metrics: (id) => loadSessionMetrics(api, id, streams.value)')
  })
})
