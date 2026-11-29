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
})