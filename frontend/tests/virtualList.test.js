/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest'
import { scrollTopForIndex, virtualWindow } from '../src/utils/virtualList'

describe('virtual packet window', () => {
  it('renders only the visible rows plus overscan for 50,000 packets', () => {
    const w = virtualWindow(50000, 18000, 360, 36, 10)
    // 10 visible + 20 overscan at most; the exact boundary depends on rounding.
    expect(w.rendered).toBeLessThanOrEqual(31)
    expect(w.start).toBeGreaterThan(400)
    expect(w.end).toBeLessThan(560)
    expect(w.top).toBe(w.start * 36)
    expect(w.bottom + w.end * 36).toBe(50000 * 36)
  })

  it('clamps at the top and bottom', () => {
    expect(virtualWindow(50000, 0, 360, 36, 10)).toMatchObject({
      start: 0, firstVisible: 0, lastVisible: 10
    })
    const bottom = virtualWindow(50000, 50000 * 36, 360, 36, 10)
    expect(bottom.end).toBe(50000)
    expect(bottom.bottom).toBe(0)
  })

  it('handles empty lists and invalid input', () => {
    expect(virtualWindow(0, 100, 300, 36).rendered).toBe(0)
    expect(virtualWindow(-5, -1, -1, 0).rendered).toBe(0)
  })

  it('keeps the focused row inside the viewport', () => {
    expect(scrollTopForIndex(0, 900, 360, 36)).toBe(0)
    expect(scrollTopForIndex(40, 0, 360, 36)).toBe(40 * 36 + 36 - 360)
    expect(scrollTopForIndex(20, 0, 360, 36)).toBe(20 * 36 + 36 - 360)
  })
})