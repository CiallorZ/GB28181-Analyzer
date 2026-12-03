
/** @vitest-environment jsdom */
/* global process */
// 菜单栏与箭头图标：单一图标体系——24 网格、描边 1.5px、只用 currentColor，
// 不出现十六进制填充/描边；未知名字回退到 info。
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createApp, nextTick } from 'vue'
import AppIcon from '../src/components/AppIcon.vue'

const MENU_ICONS = ['home', 'history', 'codec', 'signal', 'wave', 'file', 'compare', 'settings']
const ARROW_ICONS = ['back', 'forward', 'next', 'prev', 'down', 'open']

let host
beforeEach(() => {
  host = document.createElement('div')
  document.body.appendChild(host)
})
afterEach(() => { host?.remove() })

async function renderIcon(name) {
  const app = createApp(AppIcon, { name })
  app.mount(host)
  await nextTick()
  const svg = host.querySelector('svg.app-icon')
  app.unmount()
  host.innerHTML = ''
  return svg
}

describe('AppIcon single icon system', () => {
  it('renders every menu and arrow icon on one 24 grid in currentColor', async () => {
    for (const name of [...MENU_ICONS, ...ARROW_ICONS]) {
      const svg = await renderIcon(name)
      expect(svg, name).toBeTruthy()
      expect(svg.getAttribute('viewBox')).toBe('0 0 24 24')
      expect(svg.getAttribute('stroke')).toBe('currentColor')
      expect(svg.getAttribute('fill')).toBe('none')
      expect(svg.getAttribute('stroke-width')).toBe('1.5')
      const paths = [...svg.querySelectorAll('path')]
      expect(paths.length, name).toBeGreaterThanOrEqual(1)
      for (const path of paths) {
        expect(path.getAttribute('d').length, `${name} path`).toBeGreaterThan(3)
        expect(path.getAttribute('fill') ?? 'none', `${name} fill`).toBe('none')
        expect(path.getAttribute('stroke') ?? 'currentColor', `${name} stroke`).toBe('currentColor')
      }
    }
  })

  it('keeps the press transition to transform/opacity only, 150ms ease-out', async () => {
    // 断言组件源码里的 transition 声明（jsdom 不计算 scoped 样式）。
    const { readFileSync } = await import('node:fs')
    const { join } = await import('node:path')
    const source = readFileSync(join(process.cwd(), 'src/components/AppIcon.vue'), 'utf8')
    expect(source).toContain('transition: transform 150ms ease-out, opacity 150ms ease-out')
    expect(source).not.toContain('transition: all')
  })

  it('falls back to info for an unknown name', async () => {
    const svg = await renderIcon('no-such-icon')
    expect(svg).toBeTruthy()
    expect(svg.querySelector('path').getAttribute('d')).toContain('a9 9')
  })
})
