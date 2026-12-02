/** @vitest-environment jsdom */
// R5-F-04：懒加载路由 chunk 加载失败时导航静默拒绝，router.onError 捕获后
// 给一句中文提示并提供刷新入口（文案与 AsyncLoadError 同款）。
/* global process */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { handleRouterError, isChunkLoadError } from '../src/router/index.js'

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')

beforeEach(() => {
  document.querySelectorAll('#chunk-load-error').forEach(el => el.remove())
})

afterEach(() => {
  document.querySelectorAll('#chunk-load-error').forEach(el => el.remove())
  vi.restoreAllMocks()
})

describe('router.onError chunk-load handling (R5-F-04)', () => {
  it('router 上注册了 onError', () => {
    expect(src('src/router/index.js')).toContain('router.onError(handleRouterError)')
  })

  it.each([
    ['Failed to fetch dynamically imported module: http://localhost:5173/assets/SipView-abc.js', true],
    ['Loading chunk 5 failed', true],
    ['Failed to fetch dynamically imported module', true],
    ['Navigation cancelled', false],
    ['Cannot read properties of undefined', false],
    ['', false],
  ])('isChunkLoadError(%s) → %s', (message, expected) => {
    expect(isChunkLoadError(new Error(message))).toBe(expected)
  })

  it('非 Error / 空值不判为 chunk 失败', () => {
    expect(isChunkLoadError(null)).toBe(false)
    expect(isChunkLoadError(undefined)).toBe(false)
    expect(isChunkLoadError({})).toBe(false)
  })

  it('chunk 加载失败时出现中文提示横幅与刷新按钮', () => {
    handleRouterError(new Error('Failed to fetch dynamically imported module: /assets/SipView.js'))
    const bar = document.getElementById('chunk-load-error')
    expect(bar).not.toBeNull()
    expect(bar.getAttribute('role')).toBe('alert')
    expect(bar.textContent).toContain('页面加载失败，可能是旧版缓存或部署中途刷新导致。请刷新页面重试。')
    const btn = bar.querySelector('button')
    expect(btn).not.toBeNull()
    expect(btn.textContent).toBe('刷新页面')
  })

  it('点刷新按钮调用刷新入口（默认 window.location.reload）', () => {
    const reload = vi.fn()
    handleRouterError(new Error('Loading chunk 5 failed'), reload)
    document.querySelector('#chunk-load-error button').click()
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('重复触发只建一个横幅', () => {
    const err = new Error('Loading chunk 5 failed')
    handleRouterError(err)
    handleRouterError(err)
    expect(document.querySelectorAll('#chunk-load-error')).toHaveLength(1)
  })

  it('非 chunk 错误不弹横幅', () => {
    handleRouterError(new Error('Navigation cancelled'))
    expect(document.getElementById('chunk-load-error')).toBeNull()
  })
})
