/** 抓包时间 ↔ 视频时间 ↔ 媒体曲线的帧索引查询。 */

export function framesOf(index) {
  if (!index || !Array.isArray(index.frames)) return []
  return index.frames
}

function lowerBound(frames, key, value) {
  let lo = 0
  let hi = frames.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (frames[mid][key] < value) lo = mid + 1
    else hi = mid
  }
  return lo
}

/** 找到 capture_ts 最近的一帧；frames 需已按 capture_ts 排序。 */
export function nearestFrameByCapture(index, captureTs) {
  const frames = framesOf(index)
  if (!frames.length || captureTs == null || !Number.isFinite(captureTs)) return null
  const pos = lowerBound(frames, 'capture_ts', captureTs)
  const candidates = [frames[pos - 1], frames[pos]].filter(Boolean)
  return candidates.reduce((best, frame) =>
    !best || Math.abs(frame.capture_ts - captureTs) < Math.abs(best.capture_ts - captureTs)
      ? frame : best, null)
}

/** 找到 video_ts 最近的一帧；用于视频时间更新反查曲线。 */
export function nearestFrameByVideo(index, videoTs) {
  const frames = framesOf(index)
    .filter(frame => frame.video_ts != null)
    .sort((a, b) => a.video_ts - b.video_ts)
  if (!frames.length || videoTs == null || !Number.isFinite(videoTs)) return null
  const pos = lowerBound(frames, 'video_ts', videoTs)
  const candidates = [frames[pos - 1], frames[pos]].filter(Boolean)
  return candidates.reduce((best, frame) =>
    !best || Math.abs(frame.video_ts - videoTs) < Math.abs(best.video_ts - videoTs)
      ? frame : best, null)
}

export function streamOrigin(index, stream) {
  const value = index?.stream_start ?? stream?.start_time
  return Number.isFinite(Number(value)) ? Number(value) : 0
}

/** 曲线 x 轴是抓包绝对秒，帧索引 capture_ts 相对流起点。 */
export function relativeCaptureTs(index, stream, chartTs) {
  return Number(chartTs) - streamOrigin(index, stream)
}

export function chartTsForFrame(index, stream, frame) {
  return streamOrigin(index, stream) + Number(frame?.capture_ts || 0)
}

export function seekForChartTime(index, stream, chartTs) {
  const result = resolveChartTime(index, stream, chartTs)
  return result.status === 'ok'
    ? { frame: result.frame, time: result.time, relative: result.relative }
    : null
}

/**
 * 解析曲线时间对应的帧。截断索引只覆盖前 N 帧：超出末帧覆盖范围时
 * 返回 out_of_range，绝不把末帧当作当前帧静默吸附。
 */
export function resolveChartTime(index, stream, chartTs) {
  const frames = framesOf(index)
  const relative = relativeCaptureTs(index, stream, chartTs)
  if (!frames.length) return { status: 'no_index', relative }
  if (!Number.isFinite(relative)) return { status: 'no_index', relative }
  const last = frames[frames.length - 1]
  if (index?.truncated && relative > last.capture_ts + 0.5) {
    return { status: 'out_of_range', relative, covered_until: last.capture_ts }
  }
  const frame = nearestFrameByCapture(index, relative)
  if (!frame) return { status: 'no_index', relative }
  if (frame.video_ts == null) return { status: 'no_video', relative, frame }
  return {
    status: 'ok', frame, time: frame.video_ts, relative,
    truncated: Boolean(index?.truncated)
  }
}

/** 折线/曲线点击落在两采样点之间时，吸附到最近的采样 x。 */
export function nearestSample(points, ts) {
  if (!Array.isArray(points) || !points.length) return null
  if (ts === null || ts === undefined || !Number.isFinite(Number(ts))) return null
  let best = null
  let bestDelta = Infinity
  for (const point of points) {
    const x = Array.isArray(point) ? Number(point[0]) : Number(point)
    if (!Number.isFinite(x)) continue
    const delta = Math.abs(x - Number(ts))
    if (delta < bestDelta) {
      bestDelta = delta
      best = point
    }
  }
  return best
}

/** 视频播放 → 曲线联动：返回新的 link 状态，重复帧或无法映射时返回 null。 */
export function videoLinkForTime(index, stream, videoTs, current = null) {
  const hit = captureForVideo(index, videoTs)
  if (!hit) return null
  if (current && current.streamId != null && current.streamId !== stream.id) return null
  if (current && current.relativeTs != null
      && Math.abs(current.relativeTs - hit.time) < 0.02) return null
  return {
    streamId: stream.id,
    chartTs: chartTsForFrame(index, stream, hit.frame),
    relativeTs: hit.time,
    videoTs
  }
}

export function seekForCapture(index, captureTs) {
  const frame = nearestFrameByCapture(index, captureTs)
  return frame && frame.video_ts != null
    ? { frame, time: frame.video_ts }
    : null
}

export function captureForVideo(index, videoTs) {
  const frame = nearestFrameByVideo(index, videoTs)
  return frame ? { frame, time: frame.capture_ts } : null
}

export function frameIndexSummary(index) {
  const frames = framesOf(index)
  if (!frames.length) return null
  return {
    count: frames.length,
    source: index.source === 'ps' ? 'PS 访问单元' : 'RTP 帧',
    clockRate: index.clock_rate,
    truncated: Boolean(index.truncated),
    keyframes: frames.filter(frame => frame.keyframe).length
  }
}