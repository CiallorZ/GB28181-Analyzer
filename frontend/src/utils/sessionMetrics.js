/**
 * R4-F-03：session_metrics 超 12 条流报 422 时的降级取数。
 *
 * 后端 session_metrics 单次最多返回 12 条流；会话流数超限且未用
 * stream_id 筛选时报 422（review-3 复审跟进缺口：页内只有“重试”，
 * 重试会原样再发同一请求、再次 422）。这里自动取前 12 条流降级展示，
 * 而不是只留一条不可执行的报错。
 *
 * @param {object} apiClient - 至少含 sessionMetrics / sessionMedia 的 api 对象
 * @param {number|string} sessionId
 * @param {Array} loadedStreams - 已加载的媒体流列表（可能为空；为空时现取）
 * @returns {Promise<{items: Array, degraded: boolean, streamTotal: number}>}
 *   degraded 为 true 表示走了降级路径（仅展示前 12 条），streamTotal
 *   为该会话媒体流总数（降级时用于提示，未降级时为 items 对应流数）。
 * 非 422 错误、或降级取数本身失败时，原样抛出原始错误。
 */
export async function loadSessionMetrics(apiClient, sessionId, loadedStreams = []) {
  try {
    const res = await apiClient.sessionMetrics(sessionId)
    const items = res?.items || []
    return { items, degraded: false, streamTotal: items.length }
  } catch (err) {
    if (err?.status !== 422) throw err
    let streams = Array.isArray(loadedStreams) ? loadedStreams : []
    if (!streams.length) {
      try {
        const media = await apiClient.sessionMedia(sessionId)
        streams = media?.items || []
      } catch {
        throw err
      }
    }
    if (!streams.length) throw err
    const picked = streams.slice(0, 12)
    try {
      const res = await apiClient.sessionMetrics(sessionId, {
        stream_id: picked.map((s) => s.id)
      })
      return { items: res?.items || [], degraded: true, streamTotal: streams.length }
    } catch {
      throw err
    }
  }
}
