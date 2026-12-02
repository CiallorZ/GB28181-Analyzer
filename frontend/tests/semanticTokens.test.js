/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest'
/* global process */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

const base = process.cwd()
const root = join(base, 'src')
const read = (path) => readFileSync(join(base, path), 'utf8')

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name)
    return statSync(full).isDirectory() ? walk(full) : [full]
  })
}

describe('design tokens', () => {
  it('exports the v1.5 semantic colour roles', () => {
    const css = read('src/styles/tokens.css')
    for (const token of [
      '--color-brand', '--color-data-primary', '--color-status-error',
      '--color-status-warn', '--color-status-ok', '--focus-ring'
    ]) {
      expect(css).toContain(`${token}:`)
    }
    expect(css).toMatch(/--color-data-primary:\s*#2563eb/i)
  })

  it('keeps the 4px spacing ladder strictly monotonic', () => {
    const css = read('src/styles/tokens.css')
    const values = [...css.matchAll(/--space-([1-8]):\s*(\d+)px/g)]
      .reduce((map, match) => ({ ...map, [Number(match[1])]: Number(match[2]) }), {})
    const ladder = Object.keys(values).map(Number).sort((a, b) => a - b)
    expect(ladder).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
    for (let i = 1; i < ladder.length; i++) {
      expect(values[ladder[i]]).toBeGreaterThan(values[ladder[i - 1]])
    }
    expect(values[8] - values[1]).toBe(28)
  })

  it('declares font stacks only in tokens.css', () => {
    for (const file of ['src/styles/goodui.css', 'src/styles/theme.css']) {
      expect(read(file)).not.toMatch(/--font-(sans|cjk|heading|mono)\s*:/)
    }
    const tokens = read('src/styles/tokens.css')
    for (const token of ['--font-sans', '--font-cjk', '--font-heading', '--font-mono']) {
      expect(tokens).toContain(`${token}:`)
    }
  })

  it('keeps the global stylesheet entry at three files', () => {
    const main = read('src/main.js')
    const imports = [...main.matchAll(/import\s+['"]\.\/styles\/([^'"]+)['"]/g)].map((m) => m[1])
    expect(imports).toHaveLength(3)
    expect(imports).toEqual(['tokens.css', 'goodui.css', 'theme.css'])
  })

  it('keeps hard-coded brand and status reds out of feature files', () => {
    const offenders = walk(root)
      .filter((file) => /\.(vue|css|js)$/.test(file) && !file.endsWith('tokens.css'))
      .flatMap((file) => {
        const text = readFileSync(file, 'utf8')
        return /#(d6232a|dc2626|d97706)\b/i.test(text) ? [file.replace(root, 'src')] : []
      })
    expect(offenders).toEqual([])
  })

  it('keeps text and status colours at WCAG AA 4.5:1 on the surface background (F-05)', () => {
    // 按 WCAG 相对亮度公式，用 tokens.css 里的实际 token 值算比值；
    // 逐屏实测（12 路由 × 深/浅）仍在发布检查单，不在本断言内。
    // 注：深色下 --brand（#d6232a）在 --surface 上只有约 3.2:1，故不列入
    // 本文案断言——深色正文用 --brand-lt（即 --color-data-primary），
    // 品牌红只作标识/填充色，不作表面背景上的正文色。
    const css = read('src/styles/tokens.css')
    const block = (pattern) => {
      const match = css.match(pattern)
      expect(match, `missing token block ${pattern}`).not.toBeNull()
      return match[1]
    }
    const parse = (text) => Object.fromEntries(
      [...text.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]))
    const base = parse(block(/:root\s*\{([\s\S]*?)\n\}/))
    const themes = {
      light: parse(block(/:root\[data-theme="light"\]\s*\{([\s\S]*?)\n\}/)),
      dark: parse(block(/:root,\s*:root\[data-theme="dark"\]\s*\{([\s\S]*?)\n\}/))
    }
    const resolve = (theme, key, seen = new Set()) => {
      const value = theme[key] ?? base[key]
      expect(value, `--${key} 未定义`).toBeTruthy()
      const ref = value.match(/^var\(--([\w-]+)\)$/)
      if (!ref) return value
      expect(seen.has(ref[1]), `token 循环引用 --${key}`).toBe(false)
      seen.add(ref[1])
      return resolve(theme, ref[1], seen)
    }
    const luminance = (hex) => {
      expect(hex, `非十六进制 token 值 ${hex}`).toMatch(/^#[0-9a-f]{6}$/i)
      const channels = [0, 2, 4].map((i) => parseInt(hex.slice(1 + i, 3 + i), 16) / 255)
        .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
      return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    }
    const ratio = (fg, bg) => {
      const [hi, lo] = [luminance(fg), luminance(bg)].sort((a, b) => b - a)
      return (hi + 0.05) / (lo + 0.05)
    }
    // 主文字 / 次级文字 + 在表面背景上作正文/链接用的状态色。
    const textTokens = [
      'text', 'text-2', 'text-3', 'text-4',
      'color-status-warn-text', 'ok', 'info', 'color-data-primary', 'color-status-error'
    ]
    const brandOnLight = ['color-brand']
    for (const [name, theme] of Object.entries(themes)) {
      const surface = resolve(theme, 'surface')
      const tokens = name === 'light' ? [...textTokens, ...brandOnLight] : textTokens
      for (const token of tokens) {
        const fg = resolve(theme, token)
        const value = ratio(fg, surface)
        expect(
          value,
          `${name} 主题 --${token} (${fg}) 对 --surface (${surface}) 仅 ${value.toFixed(2)}:1，低于 WCAG AA 正文线 4.5:1`
        ).toBeGreaterThanOrEqual(4.5)
      }
    }
  })
})
