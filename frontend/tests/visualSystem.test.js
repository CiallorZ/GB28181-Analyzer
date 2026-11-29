/** @vitest-environment jsdom */
/* global process */
// 视觉系统回归：token 清单、共享状态类、图表主题结构、共享组件渲染。
// 不测行为与路由（守卫、确认流程等由其他测试覆盖）。
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createApp, nextTick } from 'vue'
import AppIcon from '../src/components/AppIcon.vue'
import { chartAxis, chartBase, chartPalette, seriesPalette } from '../src/utils/chartTheme.js'

const css = (name) => readFileSync(join(process.cwd(), 'src/styles', name), 'utf8')

let host
beforeEach(() => {
  host = document.createElement('div')
  document.body.appendChild(host)
  // jsdom 没有 matchMedia；chartBase 用它判断 reduced-motion。
  window.matchMedia = window.matchMedia || ((query) => ({
    matches: false, media: query, addEventListener() {}, removeEventListener() {}
  }))
})
afterEach(() => { host?.remove() })

async function mount(component, props) {
  const app = createApp(component, props)
  app.component('AppIcon', AppIcon)
  app.mount(host)
  await nextTick()
  return app
}

describe('design tokens', () => {
  it('defines the new type / spacing / shadow / easing tokens', () => {
    const tokens = css('tokens.css')
    for (const token of [
      '--fs-display: clamp(24px, 2.4vw, 30px)',
      '--fs-title: 19px',
      '--fs-h: 15px',
      '--fs-body: 13px',
      '--fs-sm: 12px',
      '--fs-xs: 11px',
      '--space-7: 40px',
      '--space-9: 48px',
      '--shadow-lift: 0 8px 24px -12px rgb(0 0 0 / 18%)',
      '--ease-out',
      '--ease:'
    ]) expect(tokens).toContain(token)
  })

  it('keeps every status colour token in both themes', () => {
    const tokens = css('tokens.css')
    for (const token of ['--critical:', '--warning:', '--info:', '--ok:', '--unknown:', '--status-ai:']) {
      // 每个状态色在明暗两套主题里各出现一次。
      expect(tokens.split(token).length - 1).toBe(2)
    }
  })

  it('defines the shared state classes and their slots', () => {
    const theme = css('theme.css')
    for (const cls of ['.empty-state', '.loading-state', '.error-state', '.state-illustration', '.state-title', '.state-detail', '.state-actions']) {
      expect(theme).toContain(cls)
    }
  })

  it('keeps the global focus-visible outline and reduced-motion kill switch', () => {
    const theme = css('theme.css')
    expect(theme).toContain(':focus-visible')
    expect(theme).toContain('outline: 2px solid var(--focus-ring)')
    expect(theme).toContain('prefers-reduced-motion: reduce')
  })

  it('keeps 28px minimum hit targets for small controls', () => {
    const theme = css('theme.css')
    expect(theme).toContain('.btn.xs { height: 28px;')
    expect(theme).toContain('height: 28px;\n  min-height: 28px;')
    expect(css('desktop-workspace.css')).toContain('.btn.xs { min-height: 28px; }')
  })
})

describe('chart theme', () => {
  it('exposes the full palette keys without adding a chart library', () => {
    const palette = chartPalette()
    for (const key of ['text', 'dim', 'line', 'surface', 'brand', 'ds', 'ai', 'ok', 'warn', 'crit', 'info', 'unknown']) {
      expect(palette).toHaveProperty(key)
    }
    expect(seriesPalette()).toHaveLength(7)
  })

  it('chartBase stays transparent and chartAxis is token-driven', () => {
    expect(chartBase().backgroundColor).toBe('transparent')
    const axis = chartAxis()
    expect(axis).toHaveProperty('axisLine')
    expect(axis).toHaveProperty('axisLabel')
    expect(axis).toHaveProperty('splitLine')
  })
})

describe('shared state component', () => {
  it('empty / loading / error map to the shared state classes', async () => {
    const { default: InterfaceState } = await import('../src/components/InterfaceState.vue')
    const app = await mount(InterfaceState, { kind: 'empty', title: '没有任务', detail: '先导入抓包' })
    expect(host.querySelector('.empty-state')).toBeTruthy()
    expect(host.querySelector('.state-illustration')).toBeTruthy()
    expect(host.querySelector('.state-title')?.textContent).toBe('没有任务')
    expect(host.querySelector('.state-detail')?.textContent).toBe('先导入抓包')
    app.unmount()

    const loading = await mount(InterfaceState, { kind: 'loading', title: '读取中…' })
    expect(host.querySelector('.loading-state .spin')).toBeTruthy()
    loading.unmount()

    const error = await mount(InterfaceState, { kind: 'error', title: '加载失败' })
    expect(host.querySelector('.error-state[role="alert"]')).toBeTruthy()
    error.unmount()
  })
})

describe('metric card', () => {
  it('renders label, formatted value and tone class without changing props', async () => {
    const { default: MetricCard } = await import('../src/components/MetricCard.vue')
    const app = await mount(MetricCard, { label: '报文数', value: 1234, tone: 'ok', sub: '共 2 个会话' })
    expect(host.textContent).toContain('报文数')
    expect(host.textContent).toContain('1,234')
    expect(host.querySelector('.kpi.ok')).toBeTruthy()
    app.unmount()
  })
})
