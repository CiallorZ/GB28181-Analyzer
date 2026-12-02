/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest'
/* global process */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const base = process.cwd()
const read = (path) => readFileSync(join(base, path), 'utf8')

// S-06：六个异步组件有加载失败态；S-01：新增 end_reason 'rejected' 三处有文案。
// S-09：ConfirmDialog 加载失败时 onError 把待确认当作取消 resolve；
// S-10：两个旧异步组件（PrecisionWorkspace、ExportReportDialog）同样走 asyncView；
// M-10：AiPanel 与 AiExpertPicker 同样补 errorComponent；M-16：补极简加载态。
describe('async components / end_reason labels', () => {
  it('WorkbenchView wires the eight async components with error state and timeout', () => {
    const src = read('src/views/WorkbenchView.vue')
    expect(src).toContain('errorComponent: AsyncLoadErrorComp')
    expect(src).toContain('const AsyncLoadErrorComp = defineAsyncComponent(')
    expect(src).toContain('timeout: 10000')
    expect(src).toContain('loadingComponent: AsyncLoading')
    for (const name of [
      'CaptureIntake', 'ConfirmDialog', 'VideoPlayer',
      'AiSummarySection', 'CaptureEvidence', 'CaptureFlow',
      'PrecisionWorkspace', 'ExportReportDialog',
    ]) {
      expect(src).toContain(`const ${name} = asyncView(`)
    }
  })

  it('ConfirmDialog load failure settles a pending askConfirm as cancelled (S-09)', () => {
    const src = read('src/views/WorkbenchView.vue')
    expect(src).toContain('() => resolveConfirm(false)')
    // onError 只接在 ConfirmDialog 的 asyncView 上，不是所有组件。
    expect(src).toMatch(/const ConfirmDialog = asyncView\([\s\S]*?\(\) => resolveConfirm\(false\)\)/)
  })

  it('AsyncLoadError shows a message and a page-reload retry', () => {
    const src = read('src/components/AsyncLoadError.vue')
    expect(src).toContain('组件加载失败')
    expect(src).toContain('window.location.reload()')
    expect(src).toContain('role="alert"')
  })

  it('AsyncLoadError itself has an inline errorComponent (R3-P2-06)', () => {
    const src = read('src/views/WorkbenchView.vue')
    // 内联最小失败态：纯文本，不依赖外部 chunk；它的 chunk 失败时仍有字可看。
    expect(src).toContain('const AsyncLoadErrorInline = {')
    expect(src).toContain("render: () => h('p', { class: 'async-loading', role: 'alert' }")
    expect(src).toContain('errorComponent: AsyncLoadErrorInline')
    // 不改回静态 import：静态 import 会吃首屏余量。
    expect(src).not.toMatch(/^import .*AsyncLoadError\.vue/m)
    expect(src).toContain("loader: () => import('../components/AsyncLoadError.vue')")
  })

  it('end_reason "rejected" has a label in all three display maps', () => {
    expect(read('src/utils/compare.js')).toContain("rejected:'被拒绝'")
    expect(read('src/views/SessionDetailView.vue')).toContain("rejected: '被拒绝'")
    expect(read('src/views/WorkbenchView.vue')).toContain("rejected:'被拒绝'")
  })

  it('end_reason "redirected"/"cancelled" (M-09) has a label in all three display maps', () => {
    expect(read('src/utils/compare.js')).toContain("redirected:'已重定向'")
    expect(read('src/utils/compare.js')).toContain("cancelled:'已取消'")
    expect(read('src/views/SessionDetailView.vue')).toContain("redirected: '已重定向'")
    expect(read('src/views/SessionDetailView.vue')).toContain("cancelled: '已取消'")
    expect(read('src/views/WorkbenchView.vue')).toContain("redirected:'已重定向'")
    expect(read('src/views/WorkbenchView.vue')).toContain("cancelled:'已取消'")
  })

  it('AiPanel and AiExpertPicker (M-10) have an error component and timeout', () => {
    expect(read('src/App.vue')).toContain('errorComponent: AsyncLoadErrorComp')
    expect(read('src/App.vue')).toContain('timeout: 10000')
    expect(read('src/components/AiPanel.vue')).toContain('errorComponent: AsyncLoadError')
    expect(read('src/components/AiPanel.vue')).toContain('timeout: 10000')
  })

  it('AsyncLoadError itself (R5-F-02) has an inline errorComponent and timeout in App.vue', () => {
    const src = read('src/App.vue')
    // 与 WorkbenchView 同款的内联最小失败态：纯文本，不依赖外部 chunk。
    expect(src).toContain('const AsyncLoadErrorInline = {')
    expect(src).toContain("render: () => h('p', { class: 'async-loading', role: 'alert' }")
    expect(src).toContain('errorComponent: AsyncLoadErrorInline')
    expect(src).toContain('timeout: 10000')
    // 不改回静态 import：静态 import 会吃首屏余量。
    expect(src).not.toMatch(/^import .*AsyncLoadError\.vue/m)
    expect(src).toContain("loader: () => import('./components/AsyncLoadError.vue')")
  })

  it('BackButton (R5-F-03) has an error component and timeout, still async', () => {
    const src = read('src/views/WorkbenchView.vue')
    expect(src).toMatch(/const BackButton = defineAsyncComponent\(\{[\s\S]*?errorComponent: AsyncLoadErrorComp[\s\S]*?timeout: 10000/)
    // 不改回静态 import：静态 import 会吃首屏余量。
    expect(src).not.toMatch(/^import .*BackButton\.vue/m)
    expect(src).toContain("loader: () => import('../components/BackButton.vue')")
  })
})
