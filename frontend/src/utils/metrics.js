/**
 * 判定语义（design system 的"语义层"）。
 *
 * 同一个事实在不同页面应该显示同样的颜色：抖动 80ms 在媒体页是黄色，
 * 在会话详情就不该是绿色。阈值与语义判定集中在这里，页面只负责渲染。
 *
 * 命名沿用现有 CSS 类名（na / ok / info / warning / critical），
 * 这样模板里 :class="metricTone(...)" 直接落到 .kpi-value / .badge。
 */

/** 无法计算：不是 0，也不是"正常"，而是"没有数据"。 */
export const NA = 'na'
export const OK = 'ok'
export const INFO = 'info'
export const WARNING = 'warning'
export const CRITICAL = 'critical'

/** 指标阈值（毫秒 / 比率）。与诊断规则的判定保持同一量级。 */
export const THRESHOLDS = {
  /** RTP 抖动：超过 50ms 需关注，超过 120ms 视为严重 */
  jitterMs: { warn: 50, crit: 120 },
  /** 首媒体包耗时：超过 1s 需关注，超过 3s 视为严重 */
  firstMediaMs: { warn: 1000, crit: 3000 },
  /** 首关键帧耗时：超过 2s 需关注，超过 5s 视为严重 */
  firstKeyframeMs: { warn: 2000, crit: 5000 },
  /** 对端丢包率：超过 1% 需关注，超过 5% 视为严重 */
  peerLossPercent: { warn: 1, crit: 5 },
  /** 媒体静默时长（秒）：超过 3s 需关注，超过 10s 视为严重 */
  silenceSeconds: { warn: 3, crit: 10 },
  /** 序号缺口占比：超过 1% 需关注，超过 5% 视为严重 */
  gapRatio: { warn: 0.01, crit: 0.05 }
}

/**
 * 数值型指标：按阈值给出语义色；null 一律是"无法计算"。
 * @param {number|null|undefined} value
 * @param {{warn:number, crit:number}} limits
 */
export function metricTone(value, limits) {
  if (value == null || Number.isNaN(value)) return NA
  if (limits && limits.crit != null && value >= limits.crit) return CRITICAL
  if (limits && limits.warn != null && value >= limits.warn) return WARNING
  return OK
}

/** 布尔型指标：正常/异常。 */
export function flagTone(ok, bad = CRITICAL) {
  return ok ? OK : bad
}

/**
 * 信令状态 → 语义色。
 * success / received 表示链路建立；failed / no_media 表示问题；
 * incomplete / unknown 表示"还不能下结论"，用 info 而不是 ok。
 */
export function signalTone(status) {
  switch (status) {
    case 'success': return OK
    case 'failed': return CRITICAL
    case 'incomplete': return WARNING
    default: return INFO
  }
}

/** 媒体状态 → 语义色。 */
export function mediaTone(status) {
  switch (status) {
    case 'received': return OK
    case 'no_media': return CRITICAL
    case 'undecodable': return WARNING
    default: return INFO
  }
}

/** 会话结束原因 → 语义色。正常结束为 ok，其余需关注。 */
export function endReasonTone(reason) {
  return reason === 'normal' ? OK : WARNING
}

/** 诊断计数 → 语义色。有严重项最严重，其次警告。 */
export function countTone(critical, warning) {
  if (critical) return CRITICAL
  if (warning) return WARNING
  return OK
}

/** 语义色对应的中文标签，供 aria-label 与 tooltip 使用。 */
export const TONE_LABEL = {
  na: '无法计算',
  ok: '正常',
  info: '待观察',
  warning: '需关注',
  critical: '严重'
}
