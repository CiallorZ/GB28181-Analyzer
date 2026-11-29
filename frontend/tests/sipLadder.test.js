import { describe, expect, it } from 'vitest'
import {
  clampPage,
  pageCount,
  effectivePageSize,
  pageForIndex,
  pageWindow,
  nextFocusIndex,
  navFocusIndex,
  isFailureMessage
} from '../src/components/SipLadder.vue'

describe('分页数学', () => {
  it('页数按页大小向上取整，空列表也有一页', () => {
    expect(pageCount(0, 120)).toBe(1)
    expect(pageCount(1, 120)).toBe(1)
    expect(pageCount(120, 120)).toBe(1)
    expect(pageCount(121, 120)).toBe(2)
    expect(pageCount(240, 120)).toBe(2)
    expect(pageCount(241, 120)).toBe(3)
  })

  it('clampPage 把越界值夹到 [1, totalPages]', () => {
    expect(clampPage(0, 3)).toBe(1)
    expect(clampPage(-5, 3)).toBe(1)
    expect(clampPage(2, 3)).toBe(2)
    expect(clampPage(99, 3)).toBe(3)
    expect(clampPage(2, 1)).toBe(1)
    expect(clampPage('', 3)).toBe(1)
  })

  it('pageWindow 给出有界的半开区间 [start, end)', () => {
    expect(pageWindow(250, 1, 120)).toEqual({ start: 0, end: 120, page: 1 })
    expect(pageWindow(250, 2, 120)).toEqual({ start: 120, end: 240, page: 2 })
    expect(pageWindow(250, 3, 120)).toEqual({ start: 240, end: 250, page: 3 })
    expect(pageWindow(250, 999, 120)).toEqual({ start: 240, end: 250, page: 3 })
    expect(pageWindow(0, 2, 120)).toEqual({ start: 0, end: 0, page: 1 })
  })

  it('pageForIndex 与 pageWindow 互相一致', () => {
    for (const [idx, page] of [[0, 1], [119, 1], [120, 2], [239, 2], [240, 3]]) {
      expect(pageForIndex(idx, 120)).toBe(page)
      const w = pageWindow(250, page, 120)
      expect(idx >= w.start && idx < w.end).toBe(true)
    }
  })

  it('非整数 pageSize 被安全地向下取整，不会除零', () => {
    expect(pageCount(5, 0)).toBe(5)
    expect(pageWindow(3, 2, 2.9)).toEqual({ start: 2, end: 3, page: 2 })
  })
})

describe('长会话窗口化', () => {
  it('超过 500 条时把渲染窗口封顶到 120 条', () => {
    expect(effectivePageSize(5000, 1000)).toBe(120)
    expect(effectivePageSize(501, 240)).toBe(120)
    expect(effectivePageSize(500, 240)).toBe(240)
    expect(effectivePageSize(5000, 60)).toBe(60)
    const w = pageWindow(5000, 2, effectivePageSize(5000, 1000))
    expect(w.start).toBe(120)
    expect(w.end).toBe(240)
  })
})

describe('方向键索引导航', () => {
  it('在页内循环，首尾相接', () => {
    expect(nextFocusIndex(0, 1, 5)).toBe(1)
    expect(nextFocusIndex(4, 1, 5)).toBe(0)
    expect(nextFocusIndex(0, -1, 5)).toBe(4)
    expect(nextFocusIndex(2, -1, 5)).toBe(1)
  })

  it('ArrowUp / ArrowDown / Home / End 映射到当前页索引', () => {
    expect(navFocusIndex(0, 'ArrowDown', 5)).toBe(1)
    expect(navFocusIndex(0, 'ArrowUp', 5)).toBe(4)
    expect(navFocusIndex(3, 'Home', 5)).toBe(0)
    expect(navFocusIndex(1, 'End', 5)).toBe(4)
    expect(navFocusIndex(2, 'Tab', 5)).toBe(-1)
  })

  it('空页或未知键返回 -1，不会产生无效焦点', () => {
    expect(nextFocusIndex(0, 1, 0)).toBe(-1)
    expect(navFocusIndex(0, 'ArrowDown', 0)).toBe(-1)
    expect(navFocusIndex(-1, 'End', 0)).toBe(-1)
  })

  it('单元素页里上下键停留在该元素', () => {
    expect(nextFocusIndex(0, 1, 1)).toBe(0)
    expect(nextFocusIndex(0, -1, 1)).toBe(0)
  })
})

describe('失败响应判定', () => {
  it('非请求的 4xx / 5xx 算失败，请求与 1xx / 2xx 不算', () => {
    expect(isFailureMessage({ is_request: false, status_code: 404 })).toBe(true)
    expect(isFailureMessage({ is_request: false, status_code: 500 })).toBe(true)
    expect(isFailureMessage({ is_request: false, status_code: '486' })).toBe(true)
    expect(isFailureMessage({ is_request: false, status_code: 200 })).toBe(false)
    expect(isFailureMessage({ is_request: false, status_code: 180 })).toBe(false)
    expect(isFailureMessage({ is_request: true, method: 'INVITE' })).toBe(false)
  })

  it('缺状态码、空消息、越界码都不算失败', () => {
    expect(isFailureMessage({ is_request: false })).toBe(false)
    expect(isFailureMessage({ is_request: false, status_code: 399 })).toBe(false)
    expect(isFailureMessage({ is_request: false, status_code: 700 })).toBe(false)
    expect(isFailureMessage(null)).toBe(false)
    expect(isFailureMessage(undefined)).toBe(false)
  })
})
