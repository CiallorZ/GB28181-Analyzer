/**
 * R3-P1-09：时间线分页追加的合并逻辑。
 *
 * 后端分页落地前 /timeline 不认 page 参数、每次都返全量；若直接 concat，
 * 第 2 页会把同一批事件再追加一遍。用事件稳定键去重守门：去重后 0 条
 * 新增即视为已加载全部，调用方据此收口，不再空点。
 */
export function timelineEventKey(event) {
  if (!event || typeof event !== 'object') return String(event)
  return [
    event.type ?? '',
    event.timestamp ?? '',
    event.label ?? '',
    event.packet_id ?? '',
    event.session_message_id ?? '',
    event.diagnostic_id ?? '',
    event.stream_id ?? ''
  ].join('|')
}

/** 把新取回的一页追加到已加载列表，返回合并后列表、总数与新增条数。 */
export function appendTimelinePage(existing, incoming, total) {
  const seen = new Set((existing || []).map(timelineEventKey))
  const fresh = (incoming || []).filter((event) => !seen.has(timelineEventKey(event)))
  const items = [...(existing || []), ...fresh]
  return {
    items,
    total: typeof total === 'number' ? total : items.length,
    added: fresh.length
  }
}
