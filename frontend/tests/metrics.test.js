import { describe, expect, it } from 'vitest'
import {
  countTone, CRITICAL, endReasonTone, INFO, mediaTone, metricTone,
  NA, OK, signalTone, THRESHOLDS, WARNING
} from '../src/utils/metrics'

describe('metricTone', () => {
  it('无法计算的值为 na，而不是 0 或正常', () => {
    expect(metricTone(null, THRESHOLDS.jitterMs)).toBe(NA)
    expect(metricTone(undefined, THRESHOLDS.jitterMs)).toBe(NA)
    expect(metricTone(NaN, THRESHOLDS.jitterMs)).toBe(NA)
  })

  it('按阈值分级', () => {
    const limits = { warn: 50, crit: 120 }
    expect(metricTone(10, limits)).toBe(OK)
    expect(metricTone(50, limits)).toBe(WARNING)
    expect(metricTone(119, limits)).toBe(WARNING)
    expect(metricTone(120, limits)).toBe(CRITICAL)
  })

  it('阈值为 0 时也能正确判定', () => {
    expect(metricTone(0, { warn: 0, crit: 1 })).toBe(WARNING)
  })

  it('没有阈值时只区分空值', () => {
    expect(metricTone(999, null)).toBe(OK)
    expect(metricTone(null, null)).toBe(NA)
  })
})

describe('signalTone', () => {
  it('成功为正常，失败为严重', () => {
    expect(signalTone('success')).toBe(OK)
    expect(signalTone('failed')).toBe(CRITICAL)
  })

  it('不完整是需关注，未知是待观察而不是正常', () => {
    expect(signalTone('incomplete')).toBe(WARNING)
    expect(signalTone('unknown')).toBe(INFO)
    expect(signalTone(undefined)).toBe(INFO)
  })
})

describe('mediaTone', () => {
  it('已收到为正常，无媒体为严重，不可解码为需关注', () => {
    expect(mediaTone('received')).toBe(OK)
    expect(mediaTone('no_media')).toBe(CRITICAL)
    expect(mediaTone('undecodable')).toBe(WARNING)
    expect(mediaTone('unknown')).toBe(INFO)
  })
})

describe('endReasonTone', () => {
  it('正常结束为正常，其余为需关注', () => {
    expect(endReasonTone('normal')).toBe(OK)
    expect(endReasonTone('abnormal')).toBe(WARNING)
    expect(endReasonTone('capture_ended')).toBe(WARNING)
  })
})

describe('countTone', () => {
  it('严重项优先于警告项', () => {
    expect(countTone(0, 0)).toBe(OK)
    expect(countTone(0, 2)).toBe(WARNING)
    expect(countTone(1, 2)).toBe(CRITICAL)
  })
})

describe('thresholds', () => {
  it('阈值量级与诊断规则一致（毫秒 / 百分比）', () => {
    expect(THRESHOLDS.jitterMs.warn).toBeGreaterThan(0)
    expect(THRESHOLDS.firstMediaMs.warn).toBeGreaterThan(THRESHOLDS.jitterMs.warn)
    expect(THRESHOLDS.firstKeyframeMs.warn).toBeGreaterThan(THRESHOLDS.firstMediaMs.warn)
    expect(THRESHOLDS.gapRatio.crit).toBeLessThanOrEqual(1)
  })
})
