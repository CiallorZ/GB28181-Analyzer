import { describe, expect, it } from 'vitest'
import {
  AI_CONSULT_STATUSES, AI_STEPS, CONSULT_STATUS_LABELS,
  resolveConsultStatus, resolvePhase, stepIndexFor
} from '../src/utils/aiStages.js'

describe('resolvePhase', () => {
  it('配置页优先，即便已有报告', () => {
    expect(resolvePhase({ view: 'config', report: 'x', previewOpen: false })).toBe('config')
  })

  it('已有报告时进入结果阶段', () => {
    expect(resolvePhase({ view: 'flow', report: '# 结论', previewOpen: false })).toBe('result')
  })

  it('确认发送优先于选择专家', () => {
    expect(resolvePhase({ view: 'flow', report: '', previewOpen: true })).toBe('preview')
  })

  it('重新分析时允许旧报告先返回发送确认', () => {
    expect(resolvePhase({ view: 'flow', report: '# 旧报告', previewOpen: true })).toBe('preview')
  })

  it('首个流式片段之前已经进入报告阶段', () => {
    expect(resolvePhase({ view: 'flow', report: '', previewOpen: false, running: true })).toBe('result')
  })

  it('默认停留在选择专家', () => {
    expect(resolvePhase({ view: 'flow', report: '', previewOpen: false })).toBe('choose')
  })
})

describe('stepIndexFor', () => {
  it('三个业务阶段对应 0/1/2', () => {
    expect(stepIndexFor('choose')).toBe(0)
    expect(stepIndexFor('preview')).toBe(1)
    expect(stepIndexFor('result')).toBe(2)
  })

  it('配置阶段不显示进度条，索引回落到 0', () => {
    expect(stepIndexFor('config')).toBe(0)
  })

  it('步骤标签与进度条数量一致', () => {
    expect(AI_STEPS).toHaveLength(3)
  })
})

describe('resolveConsultStatus', () => {
  it('进行中优先于已有报告与失败', () => {
    expect(resolveConsultStatus({ running: true, report: '# 旧报告', error: '断了' })).toBe('running')
  })

  it('有报告即已完成', () => {
    expect(resolveConsultStatus({ running: false, report: '# 结论', error: '', hasKey: true })).toBe('done')
  })

  it('失败时可重试', () => {
    expect(resolveConsultStatus({ running: false, report: '', error: '连接中断', hasKey: true })).toBe('failed')
  })

  it('用户主动停止不算失败', () => {
    expect(resolveConsultStatus({ running: false, report: '', error: '已停止接收报告', hasKey: true, stopped: true })).toBe('idle')
  })

  it('未配密钥时提示规则诊断可用', () => {
    expect(resolveConsultStatus({ running: false, report: '', error: '', hasKey: false })).toBe('no-key')
  })

  it('默认未会诊', () => {
    expect(resolveConsultStatus({ running: false, report: '', error: '', hasKey: true })).toBe('idle')
    expect(resolveConsultStatus({})).toBe('idle')
  })

  it('五种状态都有中文文案，且不暗示 AI 替代规则诊断', () => {
    expect(AI_CONSULT_STATUSES).toEqual(['idle', 'running', 'done', 'failed', 'no-key'])
    expect(CONSULT_STATUS_LABELS).toEqual({
      idle: '未会诊',
      running: '会诊中',
      done: '已完成',
      failed: '失败可重试',
      'no-key': '未配置密钥，规则诊断可用'
    })
  })
})

