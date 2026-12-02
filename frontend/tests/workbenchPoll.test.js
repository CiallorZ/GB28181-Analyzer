/** @vitest-environment jsdom */
/* global process */
// R3-P2-05：工作台轮询放弃逻辑——连续失败 5 次后停轮询；404 直接写
// “任务已被删除”并停轮询，不再每秒打无效请求。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { isTaskDeleted } from '../src/api/client'

const read = (path) => readFileSync(join(process.cwd(), path), 'utf8')

describe('isTaskDeleted (R3-P2-05)', () => {
  it('HTTP 404 按已删除判定', () => {
    const error = new Error('任务不存在')
    error.status = 404
    expect(isTaskDeleted(error)).toBe(true)
  })

  it('拦截器剥掉 status 后仍可用 message 兜底判定', () => {
    expect(isTaskDeleted(new Error('任务不存在'))).toBe(true)
  })

  it('非 404 错误不按已删除判定', () => {
    const error = new Error('网络连接失败，请检查服务是否启动')
    error.status = 500
    expect(isTaskDeleted(error)).toBe(false)
    expect(isTaskDeleted(new Error('请求超时，请稍后重试'))).toBe(false)
    expect(isTaskDeleted(null)).toBe(false)
    expect(isTaskDeleted(undefined)).toBe(false)
  })
})

describe('WorkbenchView poll give-up (R3-P2-05)', () => {
  it('轮询有连续失败计数与终态文案，404 直接停轮询', () => {
    const src = read('src/views/WorkbenchView.vue')
    expect(src).toContain('const POLL_MAX_FAILURES = 5')
    expect(src).toContain('let failures = 0')
    expect(src).toContain('failures = 0')
    expect(src).toContain('failures++')
    expect(src).toContain('if (failures >= POLL_MAX_FAILURES)')
    expect(src).toContain("err.value = '任务已被删除'")
    expect(src).toContain("err.value = '多次读取分析进度失败，已停止轮询，请刷新页面重试。'")
    expect(src).toContain('if (isTaskDeleted(error))')
    // R4-F-07：收紧断言——stopPoll 必须落在各自的终态分支内（旧断言只查
    // “该行之后的文件任意位置含 stopPoll”，分支外移了也照样通过）。
    // 终态分支里 stopPoll 后必须 return，否则 active() 仍为真、下一轮照打。
    const deletedBranch = src.slice(
      src.indexOf('if (isTaskDeleted(error)) {'),
      src.indexOf('if (isTaskDeleted(error)) {') + 200)
    expect(deletedBranch).toContain("err.value = '任务已被删除'")
    expect(deletedBranch).toContain('stopPoll()')
    expect(deletedBranch).toContain('return')
    const giveUpBranch = src.slice(
      src.indexOf('if (failures >= POLL_MAX_FAILURES) {'),
      src.indexOf('if (failures >= POLL_MAX_FAILURES) {') + 250)
    expect(giveUpBranch).toContain('stopPoll()')
    expect(giveUpBranch).toContain('return')
    // 停轮后不再续约：stopPoll 递增世代号，active() 按世代号守门，
    // 续约行只在 active() 时执行。
    expect(src).toContain('pollGeneration++')
    expect(src).toContain('const active = () => generation === pollGeneration')
    expect(src).toContain('if (active()) pollTimer = setTimeout(poll, 1000)')
  })

  it('client.js 把 HTTP 状态挂在错误对象上', () => {
    const src = read('src/api/client.js')
    expect(src).toContain('error.status = err.response.status')
    expect(src).toContain('export function isTaskDeleted(error)')
  })
})
