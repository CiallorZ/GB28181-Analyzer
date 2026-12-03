// client.js：getMaxUploadMb 缓存与过期、translateValidationDetail 中文翻译。
// axios 用 vi.mock 挡掉（只关心 client.js 自身的取数与翻译逻辑），
// 每个用例重新 import 模块，避免 getMaxUploadMb 的模块级缓存互相干扰。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mockGet = vi.hoisted(() => vi.fn())
const mockUse = vi.hoisted(() => vi.fn())
vi.mock('axios', () => ({
  default: {
    create: () => ({ get: mockGet, interceptors: { response: { use: mockUse } } })
  }
}))

const flush = async (times = 10) => { for (let i = 0; i < times; i++) await Promise.resolve() }

beforeEach(() => {
  vi.resetModules()
  vi.useFakeTimers()
  mockGet.mockReset()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('getMaxUploadMb', () => {
  it('优先取 /health 下发的 max_upload_mb，TTL 内不再重复请求', async () => {
    mockGet.mockResolvedValue({ data: { max_upload_mb: 512 } })
    const { getMaxUploadMb } = await import('../src/api/client.js')
    expect(await getMaxUploadMb()).toBe(512)
    expect(await getMaxUploadMb()).toBe(512)
    expect(mockGet).toHaveBeenCalledTimes(1)
    expect(mockGet).toHaveBeenCalledWith('/health')
  })

  it('health 缺字段时回退到 /tasks/storage/usage（含 policy 形态）', async () => {
    mockGet.mockImplementation(url => url === '/health'
      ? Promise.resolve({ data: {} })
      : Promise.resolve({ data: { policy: { max_upload_mb: 256 } } }))
    const { getMaxUploadMb } = await import('../src/api/client.js')
    expect(await getMaxUploadMb()).toBe(256)
    expect(mockGet).toHaveBeenCalledWith('/health')
    expect(mockGet).toHaveBeenCalledWith('/tasks/storage/usage')
  })

  it('两路都失败时默认 2048 MB', async () => {
    mockGet.mockRejectedValue(new Error('boom'))
    const { getMaxUploadMb } = await import('../src/api/client.js')
    expect(await getMaxUploadMb()).toBe(2048)
    expect(mockGet).toHaveBeenCalledTimes(2)
  })

  it('缓存 5 分钟后过期，重新请求取新值', async () => {
    mockGet
      .mockResolvedValueOnce({ data: { max_upload_mb: 512 } })
      .mockResolvedValue({ data: { max_upload_mb: 768 } })
    const { getMaxUploadMb } = await import('../src/api/client.js')
    expect(await getMaxUploadMb()).toBe(512)
    await flush()
    vi.advanceTimersByTime(4 * 60 * 1000 + 59 * 1000)
    expect(await getMaxUploadMb()).toBe(512)
    expect(mockGet).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(2000)
    expect(await getMaxUploadMb()).toBe(768)
    expect(mockGet).toHaveBeenCalledTimes(2)
  })
})

describe('error interceptor (R4-F-06)', () => {
  // 拦截器在模块 import 时注册；取最后一次注册的 rejection handler。
  const rejectionHandler = async () => {
    await import('../src/api/client.js')
    const calls = mockUse.mock.calls
    expect(calls.length).toBeGreaterThan(0)
    return calls[calls.length - 1][1]
  }

  it.each([
    [500, 'Internal Server Error', '服务内部错误，请稍后重试'],
    [507, 'Insufficient Storage', '存储空间不足，请释放空间后重试'],
    [404, 'Not Found', '请求的资源不存在'],
    [422, 'Unprocessable Entity', '请求参数有误，请检查后重试']
  ])('纯文本错误体（%s）按状态码给中文兜底，不出现英文 axios 文案', async (status, body, expected) => {
    const handler = await rejectionHandler()
    const err = { response: { status, data: body }, message: `Request failed with status code ${status}` }
    await expect(handler(err)).rejects.toThrow(expected)
  })

  it('R3-P1-01 统一错误体 {error, status, code} 原样取 error', async () => {
    const handler = await rejectionHandler()
    const err = { response: { status: 500, data: { error: '服务内部错误，请稍后重试', status: 500, code: 'internal_error' } }, message: 'Request failed with status code 500' }
    await expect(handler(err)).rejects.toThrow('服务内部错误，请稍后重试')
  })

  it('422 的 {"detail": 字符串} 原样返回（session_metrics 超限提示）', async () => {
    const handler = await rejectionHandler()
    const err = { response: { status: 422, data: { detail: '该会话共 15 条媒体流，超过单次返回上限 12 条，请用 stream_id 参数按流筛选' } }, message: 'Request failed with status code 422' }
    await expect(handler(err)).rejects.toThrow('该会话共 15 条媒体流，超过单次返回上限 12 条，请用 stream_id 参数按流筛选')
  })

  it('507 的 {"detail": 字符串} 原样返回（磁盘满断点续传口径）', async () => {
    const handler = await rejectionHandler()
    const err = { response: { status: 507, data: { detail: '剩余空间不足以保存分片，释放空间后可重试' } }, message: 'Request failed with status code 507' }
    await expect(handler(err)).rejects.toThrow('剩余空间不足以保存分片，释放空间后可重试')
  })

  it('404 的 {error: 任务不存在} 原样取 error', async () => {
    const handler = await rejectionHandler()
    const err = { response: { status: 404, data: { error: '任务不存在', status: 404, code: 'http_error' } }, message: 'Request failed with status code 404' }
    await expect(handler(err)).rejects.toThrow('任务不存在')
  })

  it('短中文纯文本错误体直接展示', async () => {
    const handler = await rejectionHandler()
    const err = { response: { status: 503, data: '服务暂不可用' }, message: 'Request failed with status code 503' }
    await expect(handler(err)).rejects.toThrow('服务暂不可用')
  })
})
describe('translateValidationDetail', () => {
  it('字符串原样返回', async () => {
    const { translateValidationDetail } = await import('../src/api/client.js')
    expect(translateValidationDetail('端口必须是数字')).toBe('端口必须是数字')
  })

  it('必填与数字类型翻成中文单行（带字段名）', async () => {
    const { translateValidationDetail } = await import('../src/api/client.js')
    expect(translateValidationDetail([
      { loc: ['body', 'port'], msg: 'Field required', type: 'missing' }
    ])).toBe('端口为必填项')
    expect(translateValidationDetail([
      { loc: ['query', 'page'], msg: 'Input should be a valid integer', type: 'int_parsing' }
    ])).toBe('页码必须是数字')
    expect(translateValidationDetail([
      { loc: ['body', 'format'], msg: 'Input should be a valid enum', type: 'literal_error' }
    ])).toBe('格式取值不在允许范围内')
  })

  it('多项只展示前三项并注明总数', async () => {
    const { translateValidationDetail } = await import('../src/api/client.js')
    const issues = Array.from({ length: 5 }, (_, i) => (
      { loc: ['body', 'port'], msg: 'Field required', type: 'missing', ctx: {}, i }
    ))
    expect(translateValidationDetail(issues)).toBe(
      '端口为必填项；端口为必填项；端口为必填项；等共 5 项有误')
  })

  it('未知类型不展示英文 JSON，只给通用中文句', async () => {
    const { translateValidationDetail } = await import('../src/api/client.js')
    expect(translateValidationDetail([
      { loc: ['body', 'weird'], msg: 'something odd happened', type: 'weird_type' }
    ])).toBe('weird填写有误，请检查后重试')
    expect(translateValidationDetail([])).toBe('请求参数有误，请检查后重试')
    expect(translateValidationDetail(null)).toBe('请求参数有误，请检查后重试')
    expect(translateValidationDetail(
      { loc: ['body', 'port'], msg: 'Field required', type: 'missing' }
    )).toBe('端口为必填项')
  })
})
