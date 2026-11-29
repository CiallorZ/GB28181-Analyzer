/** @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, nextTick } from 'vue'
import ExportReportDialog from '../src/components/ExportReportDialog.vue'
import { buildReportUrl } from '../src/utils/reportExport'

let app
let host

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
  document.body.innerHTML = ''
})

async function mount(props = {}) {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(ExportReportDialog, {
    open: true, taskId: 7, 'onUpdate:open': () => {}, ...props
  })
  app.mount(host)
  await nextTick()
}

describe('ExportReportDialog', () => {
  it('defaults to full redaction with credentials locked on', async () => {
    await mount()
    const checks = [...document.querySelectorAll('.report-options input')]
    expect(checks.map(input => input.checked)).toEqual([true, true, true])
    expect(checks[2].disabled).toBe(true)
    expect(document.querySelector('[role="dialog"]').getAttribute('aria-modal'))
      .toBe('true')
    expect(document.body.textContent).toContain('始终移除 Authorization')
    expect(document.body.textContent).toContain('请只在可信范围内分享')
  })

  it('defaults both downloads to full redaction', () => {
    const url = buildReportUrl(9)
    expect(url).toContain('redact_ip=true')
    expect(url).toContain('redact_device=true')
    expect(url).toContain('redact_credentials=true')
  })

  it('keeps the sanitized report URL deterministic', () => {
    const url = buildReportUrl(7, { ip: true, device: false, credentials: true })
    expect(url).toContain('/api/v1/tasks/7/report?')
    expect(url).toContain('format=html')
    expect(url).toContain('redact_ip=true')
    expect(url).toContain('redact_device=false')
    expect(url).toContain('redact_credentials=true')
  })
})