/** 离线 HTML 报告下载 URL。 */
export function buildReportUrl(taskId, options = {}) {
  const params = new URLSearchParams({
    format: 'html',
    redact_ip: String(options.ip !== false),
    redact_device: String(options.device !== false),
    // 后端始终移除认证字段；保留参数便于未来审计与 API 兼容。
    redact_credentials: String(options.credentials !== false)
  })
  return `/api/v1/tasks/${encodeURIComponent(taskId)}/report?${params.toString()}`
}