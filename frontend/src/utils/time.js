/**
 * 架构-①：后端时间戳是 naive UTC（DB 存 utcnow，API 吐无时区 ISO 字符串，
 * 如 "2026-12-01T08:26:37"）。浏览器 new Date() 会把它按本地时区解析，
 * Asia/Shanghai 下任务创建时间会错 8 小时。这里先按 UTC 解析、再按 UTC
 * 分量渲染，任意时区下都显示同一时刻的 UTC 时间。
 *
 * 已带 Z 或 ±hh:mm 后缀的字符串原样解析；无后缀的补 Z 当 UTC 处理。
 * 空值返回“未知”，无效值原样返回（与 ComparisonDetail 的旧行为一致）。
 */
export function utcTime(value) {
  if (!value) return '未知'
  const iso = /[zZ]|[+-]\d{2}:?\d{2}$/.test(value) ? value : value + 'Z'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = n => String(n).padStart(2, '0')
  return date.getUTCFullYear() + '-' + pad(date.getUTCMonth() + 1) + '-' + pad(date.getUTCDate()) +
    ' ' + pad(date.getUTCHours()) + ':' + pad(date.getUTCMinutes()) + ':' + pad(date.getUTCSeconds())
}
