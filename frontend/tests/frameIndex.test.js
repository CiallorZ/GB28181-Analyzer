/** @vitest-environment jsdom */
import { describe, expect, it } from 'vitest'
import {
  captureForVideo, chartTsForFrame, frameIndexSummary, nearestFrameByCapture,
  nearestFrameByVideo, nearestSample, relativeCaptureTs, resolveChartTime,
  seekForCapture, seekForChartTime, streamOrigin, videoLinkForTime
} from '../src/utils/frameIndex'

const index = {
  source: 'rtp',
  clock_rate: 90000,
  truncated: false,
  frames: [
    { frame: 0, capture_ts: 0.0, video_ts: 0.0, keyframe: true },
    { frame: 1, capture_ts: 0.04, video_ts: 0.04, keyframe: false },
    { frame: 2, capture_ts: 0.08, video_ts: 0.08, keyframe: false },
    { frame: 3, capture_ts: 1.5, video_ts: 1.5, keyframe: true }
  ]
}

describe('frame index linkage', () => {
  it('finds the nearest frame in both directions', () => {
    expect(nearestFrameByCapture(index, 0.041).frame).toBe(1)
    expect(nearestFrameByCapture(index, 0.5).frame).toBe(2)
    expect(nearestFrameByVideo(index, 1.49).frame).toBe(3)
  })

  it('maps capture time to a video seek and back', () => {
    expect(seekForCapture(index, 0.08)).toEqual({ frame: index.frames[2], time: 0.08 })
    expect(captureForVideo(index, 1.51).time).toBe(1.5)
  })

  it('converts between absolute chart time and stream-relative frame time', () => {
    const shifted = { ...index, stream_start: 42.5 }
    const stream = { start_time: 42.5 }
    expect(streamOrigin(shifted, stream)).toBe(42.5)
    expect(relativeCaptureTs(shifted, stream, 42.58)).toBeCloseTo(0.08)
    expect(seekForChartTime(shifted, stream, 42.58)).toMatchObject({ time: 0.08 })
    expect(chartTsForFrame(shifted, stream, index.frames[3])).toBe(44.0)
    expect(seekForChartTime(index, { start_time: 0 }, 0.08)?.time).toBe(0.08)
  })

  it('snaps a click between two samples to the nearest sample', () => {
    const points = [[10.0, 100], [10.4, 120], [11.0, 90]]
    expect(nearestSample(points, 10.15)).toEqual([10.0, 100])
    expect(nearestSample(points, 10.3)).toEqual([10.4, 120])
    expect(nearestSample(points, 99)).toEqual([11.0, 90])
    expect(nearestSample([], 1)).toBeNull()
    expect(nearestSample(points, null)).toBeNull()
  })

  it('refuses to snap past a truncated index', () => {
    const truncated = {
      ...index, truncated: true, stream_start: 0,
      frames: index.frames.slice(0, 3)  // 覆盖到 0.08s
    }
    const stream = { start_time: 0 }
    expect(resolveChartTime(truncated, stream, 0.04)).toMatchObject({
      status: 'ok', truncated: true, time: 0.04
    })
    expect(resolveChartTime(truncated, stream, 30)).toMatchObject({
      status: 'out_of_range', covered_until: 0.08
    })
    expect(seekForChartTime(truncated, stream, 30)).toBeNull()
  })

  it('reports no index and no video mapping separately', () => {
    expect(resolveChartTime(null, { start_time: 0 }, 1).status).toBe('no_index')
    const noVideo = {
      frames: [{ frame: 0, capture_ts: 1.0, video_ts: null }]
    }
    expect(resolveChartTime(noVideo, { start_time: 0 }, 1).status).toBe('no_video')
  })

  it('maps video playback back to the curve link state', () => {
    const shifted = { ...index, stream_start: 42.5 }
    const stream = { id: 3, start_time: 42.5 }
    expect(videoLinkForTime(shifted, stream, 43.51)).toMatchObject({
      streamId: 3, chartTs: 44.0, relativeTs: 1.5
    })
    // 播放器持续触发 timeupdate：同一帧不重复刷新。
    expect(videoLinkForTime(shifted, stream, 43.51,
      { streamId: 3, relativeTs: 1.5 })).toBeNull()
    // 已联动到别的流时不抢走联动状态。
    expect(videoLinkForTime(shifted, stream, 43.51,
      { streamId: 9, relativeTs: 1.5 })).toBeNull()
    expect(videoLinkForTime(shifted, stream, 43.51,
      { streamId: 3, relativeTs: 0.04 })).not.toBeNull()
    expect(videoLinkForTime(null, stream, 1)).toBeNull()
  })

  it('degrades gracefully without an index', () => {
    expect(seekForCapture(null, 1)).toBeNull()
    expect(nearestFrameByCapture({ frames: [] }, 1)).toBeNull()
    expect(frameIndexSummary(null)).toBeNull()
  })

  it('summarises frame count, source and keyframes', () => {
    expect(frameIndexSummary(index)).toMatchObject({
      count: 4, source: 'RTP 帧', keyframes: 2, truncated: false
    })
    expect(frameIndexSummary({ source: 'ps', frames: index.frames }).source)
      .toBe('PS 访问单元')
  })
})