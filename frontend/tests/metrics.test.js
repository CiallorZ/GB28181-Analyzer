import { describe, expect, it } from 'vitest'
import {
  countTone, CRITICAL, endReasonTone, INFO, mediaTone, metricTone,
  NA, OK, signalTone, stageState, STAGE_STATE, THRESHOLDS, WARNING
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

describe('stageState', () => {
  it('未知状态按待观察处理，不伪装成正常', () => {
    expect(stageState('unknown').tone).toBe('unknown')
    expect(stageState('').tone).toBe('unknown')
    expect(stageState(undefined).tone).toBe('unknown')
    expect(stageState('bogus').tone).toBe('unknown')
  })

  it('正常类状态统一为 ok', () => {
    for (const status of ['ok', 'healthy', 'success', 'pass']) {
      expect(stageState(status).tone).toBe('ok')
    }
  })

  it('关注类状态统一为 warning', () => {
    for (const status of ['attention', 'warning', 'suspected']) {
      expect(stageState(status).tone).toBe('warning')
    }
  })

  it('阻断类状态统一为 critical', () => {
    for (const status of ['blocked', 'critical', 'failed']) {
      expect(stageState(status).tone).toBe('critical')
    }
  })

  it('待观察类状态统一为 info', () => {
    for (const status of ['observation', 'info', 'insufficient']) {
      expect(stageState(status).tone).toBe('info')
    }
  })

  it('语义色命名与 CSS 类名一致', () => {
    // 洞察页与工作台都用 tone-<name> 作为类名，命名必须落在同一套上
    const tones = new Set(Object.values(STAGE_STATE).map(v => v.tone))
    for (const tone of tones) {
      expect(['ok', 'warning', 'critical', 'info', 'unknown']).toContain(tone)
    }
  })
})
