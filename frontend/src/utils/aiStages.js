/**
 * 会诊流程的阶段判定
 *
 * 面板里"当前该显示哪一屏"和"进度条走到第几步"是同一份状态的两个视图，
 * 抽出来单独测，避免以后调整顺序时两边不一致。
 */

export const AI_STEPS = ['选择专家', '确认发送', '研判报告']

export function resolvePhase({ view, report, previewOpen, running }) {
  if (view === 'config') return 'config'
  if (running) return 'result'
  if (previewOpen) return 'preview'
  if (report) return 'result'
  return 'choose'
}

export function stepIndexFor(phase) {
  return { choose: 0, preview: 1, result: 2 }[phase] ?? 0
}

/**
 * 会诊状态外显的派生状态（纯函数，只读面板已有状态，不改任何流程）
 *
 * 供结论区状态芯片与面板内状态条共用：
 * - idle：尚未开始本次会诊
 * - running：流式输出进行中
 * - done：已生成研判报告
 * - failed：失败（含连接中断、模型无返回），可重试
 * - no-key：未配置密钥，规则诊断仍可用
 * 优先级：进行中 > 已完成 > 失败 > 未配置密钥 > 未会诊。
 * 用户主动停止（stopped）不算失败，回到未会诊。
 */
export const AI_CONSULT_STATUSES = ['idle', 'running', 'done', 'failed', 'no-key']

export const CONSULT_STATUS_LABELS = {
  idle: '未会诊',
  running: '会诊中',
  done: '已完成',
  failed: '失败可重试',
  'no-key': '未配置密钥，规则诊断可用'
}

export function resolveConsultStatus({ running, report, error, hasKey, stopped = false } = {}) {
  if (running) return 'running'
  if (typeof report === 'string' ? report.trim() : report) return 'done'
  if (error && !stopped) return 'failed'
  if (hasKey === false) return 'no-key'
  return 'idle'
}

