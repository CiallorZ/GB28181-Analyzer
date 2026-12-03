/** @vitest-environment jsdom */
/* global process */
// R3-P2-04：askConfirm 单槽位——连续两次调用，第一次必须能 settle，
// 第二次直接按取消结算，不覆盖第一次的 resolve。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createConfirmSlot } from '../src/utils/confirmSlot'

const read = (path) => readFileSync(join(process.cwd(), path), 'utf8')

describe('confirmSlot (R3-P2-04)', () => {
  it('第二次并发 ask 直接按取消结算，第一次仍可正常结算', async () => {
    const slot = createConfirmSlot()
    const first = slot.ask()
    let firstSettled = false
    first.then(() => { firstSettled = true })
    const second = slot.ask()
    await expect(second).resolves.toBe(false)
    // 第二次调用不能悄悄把第一次 resolve 掉：第一次仍在等用户操作。
    expect(firstSettled).toBe(false)
    expect(slot.hasPending).toBe(true)
    slot.settle(true)
    await expect(first).resolves.toBe(true)
    expect(slot.hasPending).toBe(false)
  })

  it('结算后槽位空闲，下一次 ask 重新挂起', async () => {
    const slot = createConfirmSlot()
    const first = slot.ask()
    slot.settle(false)
    await expect(first).resolves.toBe(false)
    expect(slot.hasPending).toBe(false)
    const next = slot.ask()
    expect(slot.hasPending).toBe(true)
    slot.settle(true)
    await expect(next).resolves.toBe(true)
  })

  it('无待结算时 settle 为空操作，不抛错', () => {
    const slot = createConfirmSlot()
    expect(() => slot.settle(true)).not.toThrow()
    expect(slot.hasPending).toBe(false)
  })

  it('WorkbenchView 的 askConfirm 走单槽位守卫', () => {
    const src = read('src/views/WorkbenchView.vue')
    expect(src).toContain("import { createConfirmSlot } from '../utils/confirmSlot'")
    expect(src).toContain('const confirmSlot = createConfirmSlot()')
    expect(src).toContain('if (confirmSlot.hasPending) return Promise.resolve(false)')
    expect(src).toContain('confirmSlot.settle(ok)')
  })

  it('R4-F-08：OnboardingView / SettingsView / TasksView 同款单槽位守卫', () => {
    for (const file of [
      'src/views/OnboardingView.vue',
      'src/views/SettingsView.vue',
      'src/views/TasksView.vue'
    ]) {
      const src = read(file)
      expect(src).toContain("import { createConfirmSlot } from '../utils/confirmSlot'")
      expect(src).toContain('const confirmSlot = createConfirmSlot()')
      expect(src).toContain('if (confirmSlot.hasPending) return Promise.resolve(false)')
      expect(src).toContain('confirmSlot.settle(ok)')
      // 单变量写法已清掉：第二次调用再也不会覆盖第一次的 resolve。
      expect(src).not.toContain('let confirmResolve')
    }
  })
})
