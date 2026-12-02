/** @vitest-environment jsdom */
/* global process */
// R3-P2-24：诊断页无限追加无总量提示——加“已加载 N / 共 M 条”，
// 追加超过 1,000 条时提示改用严重度/规则筛选。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const read = (path) => readFileSync(join(process.cwd(), path), 'utf8')

describe('DiagnosticsView load hint (R3-P2-24)', () => {
  it('常驻“已加载 N / 共 M 条”，超 1,000 条提示改用筛选', () => {
    const src = read('src/views/DiagnosticsView.vue')
    expect(src).toContain('已加载 {{ items.length }} / 共 {{ total }} 条')
    expect(src).toContain('v-if="items.length > 1000"')
    expect(src).toContain('建议改用上方严重度 / 规则筛选缩小范围')
    expect(src).toContain('.loaded-hint')
  })
})
