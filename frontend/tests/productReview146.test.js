/** @vitest-environment jsdom */
/* global process */
// 产品走查 v1.4.6 第 2 / 3 / 5 / 6 项（前端部分）的回归：
// 依赖指引、返回恢复、会话导出 URL、深链守卫语义与视觉收敛。
// 源码断言沿用 visualSystem.test.js 的写法：只锁关键文案与结构，
// 不测后端（会话导出后端契约见 taskNavigation.js 的 sessionReportUrl 注释）。
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  clearReturnContext, missingDependencyGuidance, readReturnContext,
  resolveTaskContext, saveRestoreScroll, saveReturnContext,
  sessionReportUrl, takeRestoreScroll
} from '../src/router/taskNavigation'

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')
const store = (currentTaskId = null) => ({ currentTaskId, setCurrent: vi.fn() })

describe('item 2: missing-dependency guidance', () => {
  it('no health data fabricates nothing', () => {
    expect(missingDependencyGuidance(null)).toBeNull()
    expect(missingDependencyGuidance(undefined)).toBeNull()
  })

  it('missing tshark blocks signal/packet analysis', () => {
    const g = missingDependencyGuidance({ tshark: false, ffmpeg: true, ffprobe: true })
    expect(g.blocking).toBe(true)
    expect(g.tshark).toBe(true)
    expect(g.videoBlocked).toBe(false)
  })

  it('missing ffmpeg only blocks video rebuild, not signal/packet', () => {
    const g = missingDependencyGuidance({ tshark: true, ffmpeg: false, ffprobe: true })
    expect(g.blocking).toBe(false)
    expect(g.videoBlocked).toBe(true)
  })

  it('all present blocks nothing', () => {
    const g = missingDependencyGuidance({ tshark: true, ffmpeg: true, ffprobe: true, capinfos: true, dumpcap: true })
    expect(g.blocking).toBe(false)
    expect(g.videoBlocked).toBe(false)
  })

  it('intake banner sits next to the import buttons with a settings entry', () => {
    const intake = src('src/components/CaptureIntake.vue')
    expect(intake).toContain('缺少 TShark，导入的抓包无法完成信令与报文分析')
    expect(intake).toContain('去设置 · 运行依赖 配置 TShark')
    expect(intake).toContain('重新检查')
    expect(intake).toContain('视频预览不可用')
    // 趋势已移出首页。
    expect(intake).not.toContain('报文量趋势')
  })

  it('ffmpeg hint lives at video rebuild, not at the intake gate', () => {
    const media = src('src/views/MediaView.vue')
    expect(media).toContain('视频重建不可用')
    expect(media).toContain('趋势、流质量对比与报文分析不受影响')
    const workbench = src('src/views/WorkbenchView.vue')
    expect(workbench).toContain('缺少 FFmpeg 只影响视频重建，信令与报文分析不受影响')
  })
})

describe('item 3: workbench to raw evidence', () => {
  it('deep-link guard semantics are unchanged', () => {
    expect(resolveTaskContext({ name: 'sip', query: {} }, store()))
      .toEqual({ name: 'tasks', query: { task_missing: '1' } })
    expect(resolveTaskContext({ name: 'sip', query: { task: 'abc' } }, store()))
      .toEqual({ name: 'tasks', query: { task_error: 'abc' } })
  })

  it('return context round-trips through sessionStorage only', () => {
    clearReturnContext()
    expect(readReturnContext()).toBeNull()
    saveReturnContext({ kind: 'session', taskId: 7, sessionId: 3, frame: 42, scrollY: 120 })
    expect(readReturnContext()).toEqual({ kind: 'session', taskId: 7, sessionId: 3, frame: 42, scrollY: 120 })
    clearReturnContext()
    expect(readReturnContext()).toBeNull()
  })

  it('restore scroll is consumed once', () => {
    saveRestoreScroll(250)
    expect(takeRestoreScroll()).toBe(250)
    expect(takeRestoreScroll()).toBeNull()
  })

  it('workbench loads sections independently with per-section retry', () => {
    const wb = src('src/views/WorkbenchView.vue')
    expect(wb).toContain('Promise.allSettled')
    expect(wb).toContain('retrySection')
    expect(wb).toContain('sectionErrors')
    expect(wb).toContain('部分内容加载失败')
    // 失败的诊断不伪装成“未发现异常”。
    expect(wb).toContain("v-else-if=\"!sectionErrors.diagnostics\"")
  })

  it('session page keeps identity and frame visible and restores on return', () => {
    const session = src('src/views/SessionDetailView.vue')
    expect(session).toContain('context-bar')
    expect(session).toContain('检查器已同步')
    expect(session).toContain('saveReturnContext')
    expect(session).toContain('takeRestoreScroll')
    const packets = src('src/views/PacketsView.vue')
    expect(packets).toContain('返回会话')
    expect(packets).toContain('返回任务总览')
    expect(packets).toContain('goBackToOrigin')
  })
})

describe('item 5: consult and report scope', () => {
  it('session report URL follows the backend contract (md/json only)', () => {
    expect(sessionReportUrl(12, 'md')).toBe('/api/v1/sessions/12/report?format=md')
    expect(sessionReportUrl(12, 'json')).toBe('/api/v1/sessions/12/report?format=json')
    // 后端只支持 md/json，csv/html/pdf 都会 422，故回落到 md。
    expect(sessionReportUrl(12, 'pdf')).toBe('/api/v1/sessions/12/report?format=md')
    expect(sessionReportUrl(12, 'csv')).toBe('/api/v1/sessions/12/report?format=md')
  })

  it('ai panel states the task-level scope at entry, choice and confirm', () => {
    const panel = src('src/components/AiPanel.vue')
    expect(panel).toContain('consultScope')
    expect(panel).toContain('任务级 · 覆盖全部')
    expect(panel).toContain('发送范围：整个任务')
    expect(panel).toContain('不是单场会话')
  })

  it('session page exports only its own session and says so', () => {
    const session = src('src/views/SessionDetailView.vue')
    expect(session).toContain('导出本会话摘要')
    expect(session).toContain('仅含会话')
    expect(session).toContain('不含原始报文头')
    expect(session).toContain('sessionReportUrl(sid, \'md\')')
  })
})

describe('item 6: visual convergence', () => {
  it('trend moved from home to the history page', () => {
    const tasks = src('src/views/TasksView.vue')
    expect(tasks).toContain('报文量趋势')
    expect(tasks).toContain('volume-fill-history')
    expect(tasks).toContain('loadTrend')
  })

  it('compact tables exist and are used by sip and packet pages', () => {
    const theme = src('src/styles/theme.css')
    expect(theme).toContain('.tbl.compact td { padding: 7px 10px; }')
    expect(src('src/views/SipView.vue')).toContain('tbl compact')
    expect(src('src/views/PacketsView.vue')).toContain('pkt-tbl compact')
  })

  it('keeps the tower-red primary action and deepseek-blue entry', () => {
    const tokens = src('src/styles/tokens.css')
    expect(tokens).toContain('--brand:')
    expect(tokens).toContain('--ds:')
    const theme = src('src/styles/theme.css')
    expect(theme).toContain('outline: 2px solid var(--focus-ring)')
    expect(theme).toContain('prefers-reduced-motion: reduce')
  })
})
