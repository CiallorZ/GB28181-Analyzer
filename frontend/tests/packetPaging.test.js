import { describe, expect, it } from 'vitest'
import { pageForPacketNumber } from '../src/utils/packetPaging'

const base = { total: 50200, pageSize: 50000 }

describe('pageForPacketNumber', () => {
  it('loads the page that contains the target in ascending order', () => {
    expect(pageForPacketNumber(1, base)).toBe(1)
    expect(pageForPacketNumber(50000, base)).toBe(1)
    expect(pageForPacketNumber(50001, base)).toBe(2)
    expect(pageForPacketNumber(50100, base)).toBe(2)
    expect(pageForPacketNumber(50200, base)).toBe(2)
  })

  it('accounts for descending order', () => {
    expect(pageForPacketNumber(50200, { ...base, descending: true })).toBe(1)
    expect(pageForPacketNumber(50100, { ...base, descending: true })).toBe(1)
    expect(pageForPacketNumber(201, { ...base, descending: true })).toBe(1)
    expect(pageForPacketNumber(200, { ...base, descending: true })).toBe(2)
    expect(pageForPacketNumber(100, { ...base, descending: true })).toBe(2)
    expect(pageForPacketNumber(1, { ...base, descending: true })).toBe(2)
  })

  it('stays on page 1 when everything fits or the list is filtered', () => {
    expect(pageForPacketNumber(42, { total: 200, pageSize: 50000 })).toBe(1)
    expect(pageForPacketNumber(50100, { ...base, filtered: true })).toBeNull()
  })

  it('rejects numbers outside the task', () => {
    expect(pageForPacketNumber(0, base)).toBeNull()
    expect(pageForPacketNumber(-3, base)).toBeNull()
    expect(pageForPacketNumber(60000, base)).toBeNull()
    expect(pageForPacketNumber('x', base)).toBeNull()
  })
})