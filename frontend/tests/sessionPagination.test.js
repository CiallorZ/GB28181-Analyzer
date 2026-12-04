/** @vitest-environment jsdom */
/* global process */
// R3-P1-09（前端接线）：会话 SIP / 时间线按 page/page_size 取数（上限 500）；
// 时间线“显示全部”改为分页追加。后端未落地分页时接口忽略参数仍返全量，
// 前端按 total 有无自动适配（无 total 走本地展开，不追加、不重复）。
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { appendTimelinePage, timelineEventKey } from '../src/utils/timelinePages'

const read = (path) => readFileSync(join(process.cwd(), path), 'utf8')
const sipEvent = (packet_id, timestamp) => ({
  type: 'sip', timestamp, label: 'INVITE', packet_id, session_message_id: packet_id
})

describe('appendTimelinePage (R3-P1-09)', () => {
  it('正常追加：新页拼到已加载列表后，总数取后端 total', () => {
    const first = [sipEvent(1, 0.1), sipEvent(2, 0.2)]
    const { items, total, added } = appendTimelinePage(first, [sipEvent(3, 0.3)], 130)
    expect(items.map(e => e.packet_id)).toEqual([1, 2, 3])
    expect(total).toBe(130)
    expect(added).toBe(1)
  })

  it('后端未分页重返同一页：去重后 0 条新增，调用方可据此收口', () => {
    const first = [sipEvent(1, 0.1), sipEvent(2, 0.2)]
    const { items, added } = appendTimelinePage(first, [sipEvent(1, 0.1), sipEvent(2, 0.2)], 2)
    expect(items.map(e => e.packet_id)).toEqual([1, 2])
    expect(added).toBe(0)
  })

  it('无 total 时总数退化为已加载条数', () => {
    const { total } = appendTimelinePage([sipEvent(1, 0.1)], [sipEvent(2, 0.2)], undefined)
    expect(total).toBe(2)
  })

  it('去重键区分同时间不同报文', () => {
    expect(timelineEventKey(sipEvent(1, 0.1))).not.toBe(timelineEventKey(sipEvent(2, 0.1)))
    expect(timelineEventKey(sipEvent(1, 0.1))).toBe(timelineEventKey(sipEvent(1, 0.1)))
  })
})

describe('session pagination wiring (R3-P1-09)', () => {
  it('client.js 的 sessionSip/sessionTimeline 接受分页参数', () => {
    const src = read('src/api/client.js')
    expect(src).toContain('sessionSip: (id, params) => client.get(`/sessions/${id}/sip`, { params })')
    expect(src).toContain('sessionTimeline: (id, params) => client.get(`/sessions/${id}/timeline`, { params })')
  })

  it('SessionDetailView 时间线默认 30 条、追加 100 条/页，有去重收口', () => {
    const src = read('src/views/SessionDetailView.vue')
    expect(src).toContain('const TIMELINE_PAGE_SIZE = 30')
    expect(src).toContain('const TIMELINE_APPEND_SIZE = 100')
    expect(src).toContain('timeline: (id) => api.sessionTimeline(id, { page: 1, page_size: TIMELINE_PAGE_SIZE })')
    expect(src).toContain('timelinePaged.value = typeof result.value?.total')
    expect(src).toContain('async function loadMoreTimeline()')
    expect(src).toContain('appendTimelinePage(timeline.value, res?.items || [], res?.total)')
    expect(src).toContain('if (merged.added === 0) timelineTotal.value = timeline.value.length')
    expect(src).toContain('加载更多（已加载 ${timeline.length} / 共 ${timelineTotal} 条）')
    expect(src).toContain("sip: (id) => api.sessionSip(id, { page: 1, page_size: 500 })")
    expect(src).toContain('仅加载前 500 条（共 {{ sipTotal }} 条）')
  })

  it('SipView 会话 SIP 同样按 500 封顶取数，超量时提示总数', () => {
    const src = read('src/views/SipView.vue')
    expect(src).toContain('api.sessionSip(id, { page: 1, page_size: 500 })')
    expect(src).toContain('sipTotal.value = r.total ?? sip.value.length')
    // 模板里 ref 自动解包，sip 就是数组本身：{{ sip.value.length }} 会
    // 在 sipTruncated 为真时整页崩掉（CI run #164 基准失败的根因），
    // 只能写 sip.length；script 里才用 .value。
    expect(src).toContain('仅加载前 {{ sip.length }} 条（共 {{ sipTotal }} 条）')
  })
})
