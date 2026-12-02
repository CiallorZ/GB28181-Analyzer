/** @vitest-environment jsdom */
/* global process */
// 架构-①：后端时间戳是 naive UTC 字符串，必须先按 UTC 解析再渲染。
// 本文件固定 TZ 为 Pacific/Kiritimati（UTC+14）：同一时刻的本地时间是
// 22:26，若按本地解析渲染会错 14 小时；utcTime 必须在任意时区下都
// 渲染为 UTC 08:26。
process.env.TZ = 'Pacific/Kiritimati'
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { utcTime } from '../src/utils/time'

const read = (path) => readFileSync(join(process.cwd(), path), 'utf8')

describe('utcTime (架构-①)', () => {
  it('带 Z 的 UTC 时间在任意时区下渲染为 UTC 08:26，而非本地时间', () => {
    // 对照：同一时刻在 Kiritimati 本地是 22:26，旧的本地解析写法会 render 22:26。
    expect(new Date('2026-12-01T08:26:37Z').getHours()).toBe(22)
    expect(utcTime('2026-12-01T08:26:37Z')).toBe('2026-12-01 08:26:37')
  })

  it('无后缀的 naive UTC 字符串同样按 UTC 解析（真实的后端格式）', () => {
    expect(utcTime('2026-12-01T08:26:37')).toBe('2026-12-01 08:26:37')
    expect(utcTime('2026-12-01T08:26:37.123456')).toBe('2026-12-01 08:26:37')
  })

  it('带显式偏移的字符串原样解析', () => {
    expect(utcTime('2026-12-01T08:26:37+00:00')).toBe('2026-12-01 08:26:37')
    expect(utcTime('2026-12-01T16:26:37+08:00')).toBe('2026-12-01 08:26:37')
  })

  it('空值与无效值不抛错', () => {
    expect(utcTime('')).toBe('未知')
    expect(utcTime(null)).toBe('未知')
    expect(utcTime('not-a-date')).toBe('not-a-date')
  })

  it('三处展示 naive 时间戳的视图都走 utcTime', () => {
    const tasks = read('src/views/TasksView.vue')
    expect(tasks).toContain('{{ utcTime(t.created_at) }}')
    expect(tasks).not.toContain("new Date(t.created_at).toLocaleString('zh-CN')")
    const compare = read('src/views/CompareView.vue')
    expect(compare).toContain('{{ utcTime(h.created_at) }}')
    expect(compare).not.toContain('function localTime')
    const detail = read('src/views/ComparisonDetail.vue')
    expect(detail).toContain("import { utcTime } from '../utils/time'")
    expect(detail).not.toMatch(/function utcTime\(value\)/)
  })
})

// 说明（扫仓结论）：SettingsView 的 fmtAuditTime 未改——审计日志 time 是
// datetime.now(timezone.utc).isoformat()，自带 +00:00 后缀，new Date(v)
// 解析正确，不是同一类 naive 字符串；CaptureIntake 的 localDate 已在
// 解析前补 Z，解析正确，只差显示口径（本地时区），也不改。
