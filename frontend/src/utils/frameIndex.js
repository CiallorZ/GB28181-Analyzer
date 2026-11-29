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
  return seekForCapture(index, relativeCaptureTs(index, stream, chartTs))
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