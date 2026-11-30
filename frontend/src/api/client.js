import axios from 'axios'

const client = axios.create({
  baseURL: '/api/v1',
  timeout: 120000
})

// 后端统一错误体为 {error, status, code}；参数校验错误（RequestValidationError）
// 的 detail 是 Pydantic 原始结构，直接展示会是一串英文 JSON，这里翻译成中文单行。
const FIELD_LABELS = {
  port: '端口',
  source_port: '源端口',
  destination_port: '目的端口',
  size: '文件大小',
  file_size: '文件大小',
  filename: '文件名',
  file: '文件',
  name: '名称',
  task_id: '任务',
  session_id: '会话',
  stream_id: '媒体流',
  page: '页码',
  page_size: '每页条数',
  status: '状态',
  format: '格式',
  start_time: '开始时间',
  end_time: '结束时间',
  limit: '数量上限',
  offset: '偏移量',
  number: '报文序号',
  call_id: '呼叫 ID',
  password: '密码',
  username: '用户名',
  url: '地址',
  path: '路径',
  timeout: '超时时间',
  duration: '时长',
  count: '数量',
  keep: '保留数量',
  keyword: '关键词',
  severity: '严重程度',
  rule_id: '规则',
  protocol: '协议'
}

function fieldLabel(loc) {
  if (!Array.isArray(loc) || !loc.length) return ''
  // loc 形如 ['body', 'port'] 或 ['query', 'items', 0, 'port']；取最后一个
  // 非数字段名，数字只是列表下标，不作字段名。
  for (let i = loc.length - 1; i >= 0; i--) {
    const part = loc[i]
    if (typeof part === 'string' && part !== 'body' && part !== 'query' && part !== 'path') {
      return FIELD_LABELS[part] || part
    }
  }
  return ''
}

function translateValidationIssue(issue) {
  const label = fieldLabel(issue.loc)
  const msg = typeof issue.msg === 'string' ? issue.msg : ''
  const type = typeof issue.type === 'string' ? issue.type : ''
  const ctx = issue.ctx || {}
  // label 非空时以“端口必须是数字”形式拼接，否则只给通用句。
  const say = (text) => (label ? label + text : text)
  if (type === 'missing' || /field required/i.test(msg)) return say('为必填项')
  if (type === 'int_parsing' || type === 'int_type' || type === 'int_from_float' ||
      type === 'float_parsing' || type === 'float_type' || /valid (integer|number)/i.test(msg)) {
    return say('必须是数字')
  }
  if (type === 'string_type' || /valid string/i.test(msg)) return say('必须是文本')
  if (type === 'bool_type') return say('只能是是或否')
  if (type === 'greater_than') return say(`必须大于 ${ctx.gt ?? ''}`.trimEnd())
  if (type === 'greater_than_equal') return say(`必须大于或等于 ${ctx.ge ?? ''}`.trimEnd())
  if (type === 'less_than') return say(`必须小于 ${ctx.lt ?? ''}`.trimEnd())
  if (type === 'less_than_equal') return say(`必须小于或等于 ${ctx.le ?? ''}`.trimEnd())
  if (type === 'literal_error' || type === 'enum' || /not a valid enumeration/i.test(msg) ||
      /input should be/i.test(msg)) return say('取值不在允许范围内')
  if (type === 'string_too_long' || type === 'too_long') return say('过长')
  if (type === 'string_too_short' || type === 'too_short') return say('过短')
  if (type === 'url_parsing' || type === 'url_type') return say('不是有效的地址')
  if (type === 'value_error' && /too (big|large)/i.test(msg)) return say('超出上限')
  if (type === 'value_error' && /too (small|short)/i.test(msg)) return say('过小')
  if (/not a valid/i.test(msg) || /invalid/i.test(msg)) return say('格式不正确')
  // 未知字段/未知错误类型：只给通用中文句，绝不原样展示英文 JSON。
  return label ? `${label}填写有误，请检查后重试` : '请求参数有误，请检查后重试'
}

export function translateValidationDetail(detail) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const issues = detail.filter(i => i && typeof i === 'object')
    if (!issues.length) return '请求参数有误，请检查后重试'
    const shown = issues.slice(0, 3).map(translateValidationIssue)
    if (issues.length > 3) shown.push(`等共 ${issues.length} 项有误`)
    return shown.join('；')
  }
  if (detail && typeof detail === 'object') return translateValidationIssue(detail)
  return '请求参数有误，请检查后重试'
}

function pickErrorMessage(data) {
  if (!data) return ''
  if (typeof data.error === 'string' && data.error) return data.error
  if (data.error && typeof data.error === 'object' &&
      typeof data.error.message === 'string' && data.error.message) {
    return data.error.message
  }
  if (data.detail != null) return translateValidationDetail(data.detail)
  if (typeof data.message === 'string' && data.message) return data.message
  return ''
}

client.interceptors.response.use(
  r => r,
  err => {
    const msg = pickErrorMessage(err.response?.data)
      || (err.code === 'ERR_NETWORK' ? '网络连接失败，请检查服务是否启动' : '')
      || (err.code === 'ECONNABORTED' || /timeout of \d+ms exceeded/i.test(err.message || '')
        ? '请求超时，请稍后重试' : '')
      || err.message
      || '请求失败'
    return Promise.reject(new Error(typeof msg === 'string' ? msg : '请求失败'))
  }
)

// 上传上限由后端下发（/health 或 /storage/usage 的 max_upload_mb），后端未
// 下发该字段时默认 2048 MB（与后端 MAX_UPLOAD_MB 默认值一致）。结果缓存 5 分钟，
// 避免每次上传都多打请求；后端改 MAX_UPLOAD_MB 并重启后，已打开的页面最多 5 分钟
// 就会重新请求，不会一直沿用旧值。
const DEFAULT_MAX_UPLOAD_MB = 2048
const MAX_UPLOAD_MB_TTL_MS = 5 * 60 * 1000

function readMaxUploadMb(data) {
  if (!data || typeof data !== 'object') return null
  const candidates = [
    data.max_upload_mb,
    data.maxUploadMb,
    data.policy?.max_upload_mb,
    data.limits?.max_upload_mb,
    data.upload?.max_upload_mb
  ]
  for (const value of candidates) {
    const n = Number(value)
    if (Number.isFinite(n) && n > 0) return n
  }
  return null
}

let maxUploadMbPromise = null
let maxUploadMbCachedAt = 0
export function getMaxUploadMb() {
  const now = Date.now()
  if (!maxUploadMbPromise || now - maxUploadMbCachedAt >= MAX_UPLOAD_MB_TTL_MS) {
    maxUploadMbCachedAt = now
    maxUploadMbPromise = (async () => {
      try {
        const health = await client.get('/health').then(r => r.data)
        const fromHealth = readMaxUploadMb(health)
        if (fromHealth != null) return fromHealth
      } catch { /* 字段缺失或请求失败时改试 storage/usage */ }
      try {
        const usage = await client.get('/tasks/storage/usage').then(r => r.data)
        return readMaxUploadMb(usage) ?? DEFAULT_MAX_UPLOAD_MB
      } catch {
        return DEFAULT_MAX_UPLOAD_MB
      }
    })()
  }
  return maxUploadMbPromise
}

async function resumableUpload(file, progress, onHashProgress) {
  const chunk = 8 * 1024 * 1024
  const hashes = []
  const totalChunks = Math.max(1, Math.ceil(file.size / chunk))
  for (let offset = 0; offset < file.size; offset += chunk) {
    const bytes = await file.slice(offset, offset + chunk).arrayBuffer()
    const hash = await crypto.subtle.digest('SHA-256', bytes)
    hashes.push(Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join(''))
    // 哈希阶段独立进度（0-100），供视图层显示单独的哈希进度条。
    onHashProgress?.(Math.round(hashes.length / totalChunks * 100))
  }
  const { data } = await client.post('/intake/resume', { name: file.name, size: file.size, hashes })
  const received = new Set(data.received)
  for (let i = 0; i < hashes.length; i++) {
    if (!received.has(i)) {
      const fd = new FormData()
      fd.append('file', file.slice(i * chunk, (i + 1) * chunk))
      await client.put(`/intake/resume/${data.key}/${i}`, fd)
    }
    progress?.(Math.round((i + 1) * 99 / hashes.length))
  }
  return (await client.post(`/intake/resume/${data.key}/finish`, {}, {timeout:0})).data
}

export const api = {
  health: () => client.get('/health').then(r => r.data),
  rules: () => client.get('/rules').then(r => r.data),
  tools: () => client.get('/settings/tools').then(r => r.data),
  saveTools: (body) => client.put('/settings/tools', body).then(r => r.data),
  resetTools: () => client.delete('/settings/tools').then(r => r.data),
  installTools: () => client.post('/settings/tools/install', {}, { timeout: 0 }).then(r => r.data),
  pickTool: () => client.post('/settings/tools/pick', {}, { timeout: 0 }).then(r => r.data.path),
  probeTool: (body) => client.post('/settings/tools/probe', body).then(r => r.data),
  activeTasks: () => client.get('/tasks/active-count').then(r => r.data),
  getMaxUploadMb: () => getMaxUploadMb(),

  // 上传前先按后端下发的上限校验大小，再算 SHA-256，避免大文件白算哈希
  // 后被拒。options.onHashProgress 为 >32 MiB 分片上传的哈希阶段回调（0-100），
  // onProgress 仍为上传阶段回调。
  upload: async (file, onProgress, options = {}) => {
    const maxMb = await getMaxUploadMb()
    if (file.size > maxMb * 1024 * 1024) throw Error(`抓包超过 ${maxMb} MB 上限`)
    if (file.size > 32 * 1024**2 && window.crypto?.subtle) {
      return resumableUpload(file, onProgress, options?.onHashProgress)
    }
    const fd = new FormData()
    fd.append('file', file)
    return client.post('/tasks/upload', fd, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: e => {
        if (onProgress && e.total) onProgress(Math.round(e.loaded / e.total * 100))
      }
    }).then(r => r.data)
  },

  tasks: (params) => client.get('/tasks', { params }).then(r => r.data),
  task: (id) => client.get(`/tasks/${id}`).then(r => r.data),
  analyze: (id) => client.post(`/tasks/${id}/analyze`).then(r => r.data),
  cancel: (id) => client.post(`/tasks/${id}/cancel`).then(r => r.data),
  deleteTask: (id) => client.delete(`/tasks/${id}`),
  storageUsage: () => client.get('/tasks/storage/usage').then(r => r.data),
  storageAudit: () => client.get('/tasks/storage/audit').then(r => r.data),
  storagePurge: (keep) => client.post('/tasks/storage/purge',
    null, { params: keep != null ? { keep } : {} }).then(r => r.data),
  storagePurgeAll: () => client.delete('/tasks/storage/all').then(r => r.data),
  overview: (id) => client.get(`/tasks/${id}/overview`).then(r => r.data),

  sessions: (taskId, params) => client.get(`/tasks/${taskId}/sessions`, { params }).then(r => r.data),
  session: (id) => client.get(`/sessions/${id}`).then(r => r.data),
  sessionSource: id => client.get(`/sessions/${id}/source`).then(r => r.data),
  sessionSip: (id) => client.get(`/sessions/${id}/sip`).then(r => r.data),
  sessionTimeline: (id) => client.get(`/sessions/${id}/timeline`).then(r => r.data),
  sessionMedia: (id) => client.get(`/sessions/${id}/media`).then(r => r.data),
  sessionMetrics: (id) => client.get(`/sessions/${id}/metrics`).then(r => r.data),
  sessionDiagnostics: (id) => client.get(`/sessions/${id}/diagnostics`).then(r => r.data),

  diagnostics: (taskId, params) => client.get(`/tasks/${taskId}/diagnostics`, { params }).then(r => r.data),
  ruleStats: (taskId) => client.get(`/tasks/${taskId}/rule-stats`).then(r => r.data),

  // 任务级媒体（无信令的纯码流包也能看到）
  taskMedia: (taskId, params) => client.get(`/tasks/${taskId}/media`, { params }).then(r => r.data),
  mediaQuality: (id, signal) => client.get(`/tasks/${id}/media-quality`, { signal }).then(r => r.data),
  taskMetrics: (taskId, ids) => client.get(`/tasks/${taskId}/media-metrics`, {
    params: new URLSearchParams(ids.map(id => ['stream_id', id]))
  }).then(r => r.data),
  taskMediaStats: (taskId) => client.get(`/tasks/${taskId}/media-stats`).then(r => r.data),

  packets: (taskId, params) => client.get(`/tasks/${taskId}/packets`, { params }).then(r => r.data),
  packet: (id) => client.get(`/packets/${id}`).then(r => r.data),

  comparisons: (offset=0) => client.get('/comparisons', {params:{offset}}).then(r=>r.data),
  compareCandidates: (taskAId, taskBId) => client.get('/comparisons/candidates',
    { params: { task_a_id: taskAId, task_b_id: taskBId } }).then(r => r.data),
  natTopology: (taskId) => client.get(`/tasks/${taskId}/nat-topology`).then(r => r.data),
  comparison: id => client.get('/comparisons/'+id).then(r=>r.data),
  compare: body => client.post('/comparisons',body).then(r=>r.data),

  // DeepSeek
  aiContext: (taskId) => client.get(`/ai/context/${taskId}`).then(r => r.data),
  aiConfig: () => client.get('/ai/config').then(r => r.data),
  aiSaveConfig: (body) => client.post('/ai/config', body).then(r => r.data),
  aiTest: () => client.post('/ai/test').then(r => r.data)
}

export default api
