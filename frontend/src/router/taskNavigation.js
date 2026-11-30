// Detailed views retain the capture identity in copied links and browser history.
//
// A deep link must never silently fall back to the last-opened task from
// localStorage: showing the wrong task's evidence is worse than showing none.
//   - No ?task on a task-scoped detail view -> task list with ?task_missing=1
//     (TasksView renders the "please pick a task" empty state).
//   - An invalid ?task -> task list with ?task_error=<raw id> so the list can
//     explain that the link is wrong or the task no longer exists.
//   - /sessions/:id carries no task in its in-app links: clear any stale
//     current task instead of redirecting; SessionDetailView re-derives the
//     task from the session itself once it loads.
const TASK_VIEWS = ['sip', 'media', 'diagnostics', 'insight', 'packets']

function parseTaskId(raw) {
  if (raw == null || raw === '') return null
  const id = Number(raw)
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

// ---------------------------------------------------------------------------
// 会话级报告导出 URL（产品走查 v1.4.6 第 5 项）
//
// 后端契约（已核对后端实现 backend/app/api/sessions.py session_report）：
//   GET /api/v1/sessions/{session_id}/report?format=md|json
//   （任务级为 GET /api/v1/tasks/{task_id}/report，见 backend/app/api/tasks.py）
// 与任务级同一风格：浏览器直接下载，文件名由后端 Content-Disposition
// 下发（gb28181-session-<id>.md/.json）。后端只支持 md/json，
// csv/html 会 422，故这里只保留两种格式，其余回落到 md。
// 导出只含结构化字段，不带原始报文头；本函数只拼 URL，不接触任何报文内容。
// ---------------------------------------------------------------------------
export const SESSION_REPORT_FORMATS = ['md', 'json']
export function sessionReportUrl(sessionId, format = 'md') {
  const id = Number(sessionId)
  const fmt = SESSION_REPORT_FORMATS.includes(format) ? format : 'md'
  return `/api/v1/sessions/${Number.isSafeInteger(id) && id > 0 ? id : sessionId}/report?format=${fmt}`
}

// ---------------------------------------------------------------------------
// 缺失运行依赖指引（产品走查 v1.4.6 第 2 项，首页导入区与媒体页共用）
// 输入即 /health 返回的 dependencies 对象；缺失即取不到数据时返回 null，
// 调用方不编造缺失项、不挡导入。
//   blocking: 缺 TShark —— 信令解析与报文分析无法进行，导入前必须先处理。
//   videoBlocked: 缺 FFmpeg 或 FFprobe —— 只有视频重建/预览受影响，
//     信令、报文与诊断入口不受影响，提示只放在视频重建处。
// ---------------------------------------------------------------------------
export function missingDependencyGuidance(dependencies) {
  if (!dependencies || typeof dependencies !== 'object') return null
  const missing = (key) => dependencies[key] === false
  const tshark = missing('tshark')
  const ffmpeg = missing('ffmpeg')
  const ffprobe = missing('ffprobe')
  return {
    tshark, ffmpeg, ffprobe,
    capinfos: missing('capinfos'),
    dumpcap: missing('dumpcap'),
    blocking: tshark,
    videoBlocked: ffmpeg || ffprobe,
    // 设置页里负责配置工具路径的分区；SettingsView 目前不读 ?tab，
    // 链接落到设置页后由文案指明分区名，见 CaptureIntake / MediaView。
    settingsPath: '/settings',
    settingsTabLabel: '运行依赖'
  }
}

// ---------------------------------------------------------------------------
// 从原始报文返回的上下文（产品走查 v1.4.6 第 3 项）
//
// 路由与 URL 不动：返回信息不写进 query，只存在 sessionStorage（随标签页
// 消失），由 PacketsView 的“返回”按钮消费。字段：
//   { kind: 'session' | 'task', taskId, sessionId?, frame, scrollY }
// frame 是去报文页之前选中的原始帧号；scrollY 是离开时的页面滚动位置。
// ---------------------------------------------------------------------------
export const RETURN_CONTEXT_KEY = 'gb28181-return-context'
export const RESTORE_SCROLL_KEY = 'gb28181-restore-scroll'

function readSessionJson(key) {
  try {
    const raw = sessionStorage.getItem(key)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function saveReturnContext(context) {
  try {
    sessionStorage.setItem(RETURN_CONTEXT_KEY, JSON.stringify(context || null))
  } catch { /* 存储不可用时返回按钮直接隐藏，不阻塞看报文。 */ }
}

export function readReturnContext() {
  const value = readSessionJson(RETURN_CONTEXT_KEY)
  if (!value || typeof value !== 'object') return null
  return value
}

export function clearReturnContext() {
  try { sessionStorage.removeItem(RETURN_CONTEXT_KEY) } catch { /* 忽略 */ }
}

// 返回目标页挂载后恢复滚动：调用方在加载完成后读一次即清掉，避免刷新复位。
export function takeRestoreScroll() {
  const value = readSessionJson(RESTORE_SCROLL_KEY)
  try { sessionStorage.removeItem(RESTORE_SCROLL_KEY) } catch { /* 忽略 */ }
  const y = Number(value?.scrollY)
  return Number.isFinite(y) && y > 0 ? y : null
}

export function saveRestoreScroll(scrollY) {
  try {
    sessionStorage.setItem(RESTORE_SCROLL_KEY, JSON.stringify({ scrollY }))
  } catch { /* 存储不可用时只丢滚动位置，不阻塞返回。 */ }
}

export function resolveTaskContext(to, store) {
  if (to.name === 'task') store.setCurrent(Number(to.params.id))

  if (to.name === 'session-detail') {
    if (to.query.task == null || to.query.task === '') {
      // No task context on this link: drop the stale one rather than letting
      // the sidebar and top bar keep pointing at the previous task.
      if (store.currentTaskId != null) store.setCurrent(null)
      return undefined
    }
    const id = parseTaskId(to.query.task)
    if (id == null) return { name: 'tasks', query: { task_error: String(to.query.task) } }
    store.setCurrent(id)
    return undefined
  }

  if (TASK_VIEWS.includes(to.name)) {
    if (to.query.task == null || to.query.task === '') {
      return { name: 'tasks', query: { task_missing: '1' } }
    }
    const id = parseTaskId(to.query.task)
    if (id == null) return { name: 'tasks', query: { task_error: String(to.query.task) } }
    store.setCurrent(id)
  }
}
