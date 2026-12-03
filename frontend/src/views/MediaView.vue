<script setup>
import { ref, shallowRef, onMounted, onUnmounted, computed, nextTick, watch } from 'vue'
import { loadECharts } from '../utils/chartLoader'
import { chartPalette, seriesPalette } from '../utils/chartTheme'
import { bindChartResize } from '../utils/chartResize'
import { api } from '../api/client'
import { metricTone, THRESHOLDS } from '../utils/metrics'
import AiFocusButton from '../components/AiFocusButton.vue'
import PageNav from '../components/PageNav.vue'
import VideoPlayer from '../components/VideoPlayer.vue'
import { useTaskStore } from '../stores/task'
import { cachedLoad, cacheKey, set, taskRevision } from '../utils/taskCache'
import {
  frameIndexSummary, nearestSample,
  resolveChartTime, seekForChartTime, videoLinkForTime
} from '../utils/frameIndex'
import { missingDependencyGuidance } from '../router/taskNavigation'

const store = useTaskStore()
const streams = shallowRef([])
const err = ref('')
const loading = ref(false)
const activeMetric = ref('bitrate')
const previewId = ref(null)
const previewStream = computed(() =>
  streams.value.find(stream => stream.id === previewId.value) ??
  streams.value.find(stream => stream.has_rebuilt_video) ?? streams.value[0]
)
const link = ref({ streamId: null, chartTs: null, relativeTs: null })
const videoSeek = ref(null)
const linkStatus = ref('')
const linkIndexSummary = computed(() =>
  frameIndexSummary(previewStream.value?.extra?.frame_index))

function streamSeriesName(stream) {
  return stream.ssrc == null ? '流 #' + stream.id : '0x' + stream.ssrc.toString(16)
}

function seriesStreams() {
  return streams.value.filter(stream => (stream[activeMetric.value] || []).length)
}

function chartTsFromParams(params, chart) {
  const value = Array.isArray(params.value) ? params.value[0] : params.value
  if (value !== null && value !== undefined && Number.isFinite(Number(value))) {
    return Number(value)
  }
  // 折线线段事件可能不带 value（只给系列信息）；用点击像素反算 x。
  const event = params.event || {}
  if (!chart || !Number.isFinite(event.offsetX)) return null
  try {
    const point = chart.convertFromPixel(
      { gridIndex: 0 }, [event.offsetX, event.offsetY ?? 0])
    const x = Array.isArray(point) ? point[0] : point
    return Number.isFinite(Number(x)) ? Number(x) : null
  } catch {
    return null
  }
}

function onChartClick(params, chart) {
  if (activeMetric.value === 'gap') return
  // 命中区散点与折线同名（后缀仅用于区分），按名称回查流，避免
  // seriesIndex 因“折线 + 命中区”配对而错位。
  const name = String(params.seriesName || '').replace(/ 命中区$/, '')
  const stream = streams.value.find(item => streamSeriesName(item) === name)
    || seriesStreams()[Math.floor(Number(params.seriesIndex) / 2)]
  if (!stream) return
  let chartTs = chartTsFromParams(params, chart)
  if (chartTs == null) return
  // 点击落在两采样点之间时吸附到最近采样，仍然给出可定位的时间。
  const sample = nearestSample(stream[activeMetric.value], chartTs)
  if (sample) chartTs = Array.isArray(sample) ? Number(sample[0]) : Number(sample)
  const index = stream.extra?.frame_index
  const result = resolveChartTime(index, stream, chartTs)
  if (result.status === 'out_of_range') {
    // 截断索引覆盖不到这里：不标联动线，也不把末帧当作当前帧。
    previewId.value = stream.id
    link.value = { streamId: stream.id, chartTs: null, relativeTs: result.relative }
    videoSeek.value = null
    linkStatus.value = `曲线 ${chartTs.toFixed(3)}s（流内 ${result.relative.toFixed(3)}s）`
      + ` · 无法精确定位：帧索引已截断，仅覆盖前 ${index?.frames?.length || 0} 帧`
    render()
    return
  }
  previewId.value = stream.id
  link.value = { streamId: stream.id, chartTs, relativeTs: result.relative }
  const seek = seekForChartTime(index, stream, chartTs)
  if (!stream.has_rebuilt_video) {
    videoSeek.value = null
    linkStatus.value = `曲线 ${chartTs.toFixed(3)}s（流内 ${result.relative.toFixed(3)}s）· 该流没有重建视频，只高亮曲线时间点`
  } else if (seek) {
    videoSeek.value = { time: seek.time, nonce: Date.now() }
    linkStatus.value = `曲线 ${chartTs.toFixed(3)}s（流内 ${seek.relative.toFixed(3)}s）→ 视频 ${seek.time.toFixed(3)}s`
  } else if (result.status === 'no_video') {
    videoSeek.value = null
    linkStatus.value = '该帧没有视频时间映射，无法定位画面'
  } else {
    videoSeek.value = null
    linkStatus.value = index?.frames?.length
      ? '该帧没有视频时间映射，无法定位画面'
      : '该流没有帧索引（旧任务需重新分析），只高亮曲线'
  }
  if (seek && index?.truncated) {
    linkStatus.value += ` · 帧索引已截断（仅覆盖前 ${index.frames.length} 帧）`
  }
  render()
}

function onVideoTime(seconds) {
  const stream = previewStream.value
  if (!stream) return
  if (link.value.streamId && link.value.streamId !== stream.id) return
  const next = videoLinkForTime(stream.extra?.frame_index, stream, seconds, link.value)
  if (!next) return
  link.value = { streamId: next.streamId, chartTs: next.chartTs, relativeTs: next.relativeTs }
  linkStatus.value = `视频 ${seconds.toFixed(3)}s → 抓包 ${next.chartTs.toFixed(3)}s`
  render()
}

watch(previewId, id => {
  if (link.value.streamId && link.value.streamId !== id) {
    link.value = { streamId: null, chartTs: null, relativeTs: null }
    videoSeek.value = null
    linkStatus.value = ''
    render()
  }
})

const charts = {}
let C = chartPalette()
let PALETTE = seriesPalette()

async function chart(id, opt) {
  const el = document.getElementById(id)
  if (!el) return
  // 图表库是异步加载的，等它回来时容器可能已经因切换任务被移除
  const echarts = await loadECharts()
  if (!el.isConnected) return
  if (charts[id]?.getDom() !== el) {
    charts[id]?.dispose()
    charts[id] = echarts.init(el)
    charts[id].on('click', params => onChartClick(params, charts[id]))
  }
  charts[id].setOption({ animation: false, ...opt }, true)
}

// 任务版本号（revision，旧库回退 completed_at）作为缓存版本号。深链直接进 /media 时任务详情可能还没加载，
// 版本号从 null 变成实际值后，用已经取到的结果补写缓存，不重复请求。
const revision = computed(() => taskRevision(store.task))
let loaded = null        // { taskId, key, items }

watch([() => store.currentTaskId, revision], async ([id], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  err.value = ''
  loading.value = !!id
  if (!id) {
    streams.value = []
    loaded = null
    return
  }
  const rev = revision.value
  const key = rev ? cacheKey(id, rev, 'media-quality') : ''

  if (loaded && loaded.taskId === id) {
    // 已有数据，没有需要重取的理由时直接返回；但 loading 是进函数时
    // 置上的，提前返回前必须清掉，否则深链补版本号这条路径会让
    // “正在读取媒体质量指标…”永远停在页面上。
    if (!key || loaded.key === key) {
      loading.value = false
      return
    }
    if (!loaded.key) {
      // 版本号补上了：把已取到的结果归入该版本，避免再打一次接口。
      loaded.key = key
      set(key, { items: loaded.items })
      loading.value = false
      return
    }
  }

  streams.value = []
  try {
    // 缓存条目要能被后续页面复用，所以请求本身不绑定本次的 abort signal；
    // 切换任务时只用 aborted 决定是否把结果写进组件。
    const load = () => api.mediaQuality(id)
    const result = key ? await cachedLoad(key, load) : await load()
    if (controller.signal.aborted) return
    if (loaded?.taskId !== id) previewId.value = null
    streams.value = result.items
    loaded = { taskId: id, key, items: result.items }
  } catch (e) {
    if (!controller.signal.aborted) err.value = e.message
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

function render() {
  C = chartPalette()
  PALETTE = seriesPalette()
  if (activeMetric.value === 'gap') {
    renderGaps()
    return
  }
  const metric = activeMetric.value
  const linkedTs = link.value.streamId != null ? link.value.chartTs : null
  const series = streams.value.flatMap((st, i) => {
    if (!st[metric].length) return []
    const name = streamSeriesName(st)
    return [{
      name,
      type: 'line', showSymbol: false,
      itemStyle: { color: PALETTE[i % PALETTE.length] },
      lineStyle: { width: 2, color: PALETTE[i % PALETTE.length] },
      data: st[metric],
      triggerLineEvent: true,
      emphasis: { focus: 'series' },
      markLine: linkedTs != null && link.value.streamId === st.id ? {
        silent: true, symbol: 'none', animation: false,
        label: { show: true, formatter: '联动', color: C.info, fontSize: 10 },
        lineStyle: { color: C.info, width: 1, type: 'solid' },
        data: [{ xAxis: linkedTs }]
      } : undefined
    }, {
      // 透明命中区：折线本身在 ECharts 中命中范围很窄，数据点散点提供
      // 12px 可点击区域，同时保留 triggerLineEvent 的整线点击能力。
      name: name + ' 命中区',
      type: 'scatter', symbolSize: 12, z: 10,
      itemStyle: { color: 'rgba(0,0,0,0.001)' },
      emphasis: { disabled: true },
      tooltip: { show: false },
      data: st[metric]
    }]
  })

  chart('c-' + metric, {
    backgroundColor: 'transparent',
    grid: { left: 52, right: 38, top: 26, bottom: 26 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: C.tipBg, borderColor: C.tipBorder,
      textStyle: { color: C.tipText, fontSize: 11 }
    },
    legend: {
      top: 0, right: 0, itemWidth: 8, itemHeight: 8,
      textStyle: { color: C.dim, fontSize: 11 },
      data: series.filter(entry => !entry.name.endsWith(' 命中区')).map(s => s.name)
    },
    xAxis: {
      type: 'value', name: '秒',
      nameTextStyle: { color: C.faint, fontSize: 10 },
      axisLine: { lineStyle: { color: C.line } },
      axisTick: { show: false },
      axisLabel: { color: C.dim, fontSize: 10.5 },
      splitLine: { lineStyle: { color: C.line, type: 'dashed' } }
    },
    yAxis: {
      type: 'value', name: metric === 'bitrate' ? 'kbps' : 'ms',
      nameTextStyle: { color: C.faint, fontSize: 10 },
      axisLine: { show: false }, axisTick: { show: false },
      axisLabel: { color: C.dim, fontSize: 10.5 },
      splitLine: { lineStyle: { color: C.line, type: 'dashed' } }
    },
    series: series
  })

}

function renderGaps() {
  // 3. 序号缺口事件时间轴
  const gapPoints = []
  streams.value.forEach((st, i) => {
    const evs = st.gaps
    evs.slice(0, 100).forEach(e => {
      gapPoints.push([e.time, i, e.gap])
    })
  })
  chart('c-gap', {
    backgroundColor: 'transparent',
    grid: { left: 52, right: 38, top: 22, bottom: 26 },
    tooltip: {
      backgroundColor: C.tipBg, borderColor: C.tipBorder,
      textStyle: { color: C.tipText, fontSize: 11 },
      formatter: (p) => {
        const st = streams.value[p.value[1]]
        return `流 0x${st?.ssrc?.toString(16) || '?'}<br/>` +
               `时间 ${p.value[0]}s<br/>缺失 ${p.value[2]} 包`
      }
    },
    xAxis: {
      type: 'value', name: '秒',
      nameTextStyle: { color: C.faint, fontSize: 10 },
      axisLine: { lineStyle: { color: C.line } },
      axisTick: { show: false },
      axisLabel: { color: C.dim, fontSize: 10.5 },
      splitLine: { lineStyle: { color: C.line, type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      data: streams.value.map((s, i) => '0x' + (s.ssrc ? s.ssrc.toString(16) : i)),
      axisLine: { lineStyle: { color: C.line } },
      axisTick: { show: false },
      axisLabel: { color: C.dim, fontSize: 10.5, fontFamily: 'monospace' }
    },
    series: [{
      type: 'scatter',
      data: gapPoints,
      symbolSize: (v) => Math.min(16, 5 + (v[2] || 1) * 1.4),
      itemStyle: { color: C.crit, opacity: .8 }
    }]
  })
}

// 缺口散点每流只取前 100 个：超出时在图下提示，避免误以为缺口只有这些。
const gapTotal = computed(() => streams.value.reduce((n, s) => n + (s.gaps?.length || 0), 0))
const gapShown = computed(() => streams.value.reduce((n, s) => n + Math.min(100, s.gaps?.length || 0), 0))
const gapTruncated = computed(() => gapTotal.value > gapShown.value)

const stats = computed(() => {
  const out = {
    total: streams.value.length,
    totalPackets: 0,
    totalBytes: 0,
    avgBitrate: null,
    maxJitter: null,
    totalGap: 0,
    totalOoo: 0,
    totalDup: 0,
    maxSilence: null,
    duration: null
  }
  if (!streams.value.length) return out
  streams.value.forEach(s => {
    out.totalPackets += s.packet_count || 0
    out.totalBytes += s.byte_count || 0
    out.totalGap += s.seq_gap_packets || 0
    out.totalOoo += s.out_of_order_count || 0
    out.totalDup += s.duplicate_count || 0
    if (s.jitter_max != null) out.maxJitter = Math.max(out.maxJitter || 0, s.jitter_max)
    if (s.max_gap != null) out.maxSilence = Math.max(out.maxSilence || 0, s.max_gap)
    if (s.duration != null) out.duration = Math.max(out.duration || 0, s.duration)
  })
  const brs = streams.value.map(s => s.avg_bitrate).filter(v => v != null)
  if (brs.length) out.avgBitrate = brs.reduce((a, b) => a + b, 0) / brs.length
  return out
})

const fmt = (v, d = 2) => v == null ? '—' : Number(v).toFixed(d)

// 抖动与静默的判定阈值集中到 utils/metrics，保证与诊断规则同一量级，
// 同一事实在媒体页与会话详情显示同样的颜色。
const jitterTone = computed(() =>
  metricTone(stats.value.maxJitter, THRESHOLDS.jitterMs))
const silenceTone = computed(() =>
  metricTone(stats.value.maxSilence, THRESHOLDS.silenceSeconds))

// FFmpeg 缺失提示放在视频重建处（走查第 2 项）：只影响视频预览，
// 码率 / 抖动趋势与报文分析不受影响，不挡其它入口。
const mediaHealth = ref(null)
const videoGuidance = computed(() => missingDependencyGuidance(mediaHealth.value?.dependencies))
async function refreshMediaHealth() {
  try { mediaHealth.value = await api.health() } catch { mediaHealth.value = null }
}

let unbindResize = null
onMounted(async () => {
  window.addEventListener('alma-theme-changed', render)
  render()
  refreshMediaHealth()
  unbindResize = bindChartResize(charts)
})
onUnmounted(() => {
  window.removeEventListener('alma-theme-changed', render)
  unbindResize?.()
  Object.values(charts).forEach(instance => instance.dispose())
})

// v-show 的图表在隐藏时 init 会得到 0 宽，切回来必须重新量一次
watch([activeMetric, streams, loading], async () => {
  await nextTick()
  render()
  charts['c-' + activeMetric.value]?.resize()
})
</script>

<template>
  <div class="page">
    <PageNav
      title="媒体质量分析"
      :sub="`任务 #${store.currentTaskId || '未选择'} · ${stats.total} 条 RTP 流 · ${stats.totalPackets.toLocaleString()} 个包`"
      :crumbs="[{label:'工作台', to:'/'}, {label:'媒体质量分析'}]">
      <template #actions><AiFocusButton focus="media" label="用 AI 复核本页结论" /></template>
    </PageNav>

    <div v-if="err" class="error-state mb-12" role="alert">
      <div class="state-illustration" aria-hidden="true"><AppIcon name="warning" /></div>
      <p class="state-title">媒体指标读取失败</p>
      <p class="state-detail">{{ err }}</p>
      <div class="state-actions"><router-link to="/" class="btn sm">返回工作台</router-link></div>
    </div>

    <div v-if="!store.currentTaskId" class="empty-state">
      <div class="state-illustration" aria-hidden="true"><AppIcon name="file" /></div>
      <p class="state-title">尚未选择分析任务</p>
      <p class="state-detail">请先在工作台上传抓包文件，或从历史任务中选一个查看。</p>
      <div class="state-actions">
        <router-link to="/" class="btn sm primary">去工作台导入抓包</router-link>
        <router-link to="/tasks" class="btn sm">查看历史任务</router-link>
      </div>
    </div>

    <template v-else>
      <div v-if="loading" class="loading-state" role="status">
        <div class="state-illustration" aria-hidden="true"><span class="spin"></span></div>
        <p class="state-title">正在读取媒体质量指标…</p>
      </div>
      <!-- 统计卡 -->
      <div class="kpis mb-12">
        <div class="kpi">
          <div class="kpi-label">RTP 流</div>
          <div class="kpi-value">{{ stats.total }}</div>
          <div class="kpi-sub">{{ stats.totalPackets.toLocaleString() }} 个包</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">平均码率</div>
          <div class="kpi-value" :class="stats.avgBitrate == null ? 'na' : ''">
            {{ stats.avgBitrate != null ? fmt(stats.avgBitrate, 0) : '无媒体' }}
            <span v-if="stats.avgBitrate != null" class="kpi-unit">kbps</span>
          </div>
        </div>
        <div class="kpi" :class="jitterTone">
          <div class="kpi-label">峰值抖动</div>
          <div class="kpi-value" :class="jitterTone">
            {{ stats.maxJitter != null ? fmt(stats.maxJitter, 2) : '无媒体' }}
            <span v-if="stats.maxJitter != null" class="kpi-unit">ms</span>
          </div>
        </div>
        <div class="kpi" :class="stats.totalGap ? 'critical' : 'ok'">
          <div class="kpi-label">序号缺口</div>
          <div class="kpi-value" :class="stats.totalGap ? 'critical' : 'ok'">
            {{ stats.totalGap }}
          </div>
          <div class="kpi-sub">包（观察值）</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">乱序 / 重复</div>
          <div class="kpi-value">{{ stats.totalOoo }} / {{ stats.totalDup }}</div>
        </div>
        <div class="kpi" :class="silenceTone">
          <div class="kpi-label">最大静默</div>
          <div class="kpi-value" :class="silenceTone">
            {{ stats.maxSilence != null ? fmt(stats.maxSilence, 2) : '无媒体' }}
            <span v-if="stats.maxSilence != null" class="kpi-unit">s</span>
          </div>
        </div>
      </div>

      <!-- 图表 -->
      <div class="media-workspace mb-12">
      <section v-panel-change="activeMetric" class="card trend-panel">
        <header class="trend-head"><h2>媒体传输趋势</h2><div class="seg">
          <button v-for="m in [
              {k:'bitrate',l:'码率'},
              {k:'jitter',l:'抖动'},
              {k:'gap',l:'序号缺口'}
            ]" :key="m.k" :class="{ on: activeMetric === m.k }" :aria-pressed="activeMetric === m.k"
            @click="activeMetric = m.k">{{ m.l }}</button>
        </div></header>
        <template v-if="streams.length">
          <div v-for="metric in ['bitrate','jitter','gap']" :key="metric" v-show="metric===activeMetric" class="chart-lg" :id="'c-'+metric"></div>
          <p v-if="activeMetric==='gap'" class="hint-inline">点大小表示序号缺失包数。<span v-if="gapTruncated">仅显示每流前 100 个，共 {{ gapTotal }} 个缺口。</span></p>
          <p v-else class="hint-inline link-hint" role="status">
            点击曲线定位视频；视频播放时曲线跟随最近帧。
            <template v-if="linkStatus"> {{ linkStatus }}</template>
            <template v-if="linkIndexSummary"> · {{ linkIndexSummary.source }} {{ linkIndexSummary.count }} 帧<template v-if="linkIndexSummary.truncated">（已截断）</template></template>
          </p>
        </template>
        <div v-else-if="!loading" class="empty-state bare">
          <div class="state-illustration" aria-hidden="true"><AppIcon name="wave" /></div>
          <p class="state-title">无媒体流</p>
          <p class="state-detail">可能是媒体未经过抓包点，或媒体端口未建立连接。</p>
          <div class="state-actions">
            <router-link :to="{ name: 'diagnostics', query: { task: store.currentTaskId } }" class="btn sm">查看诊断</router-link>
          </div>
        </div>
      </section>
      <section v-if="previewStream" class="card media-preview" aria-label="重建视频预览">
        <div class="card-head">
          <span>重建视频预览</span>
          <select class="inp sm" :value="previewStream.id" aria-label="预览媒体流"
                  @change="previewId = Number($event.target.value)">
            <option v-for="stream in streams" :key="stream.id" :value="stream.id">
              流 #{{ stream.id }}<template v-if="stream.ssrc != null"> · 0x{{ stream.ssrc.toString(16) }}</template>
            </option>
          </select>
        </div>
        <div v-if="videoGuidance?.videoBlocked" class="ffmpeg-note" role="status">
          <strong>视频重建不可用（缺少 {{ videoGuidance.ffmpeg ? 'FFmpeg' : 'FFprobe' }}）</strong>
          <span>趋势、流质量对比与报文分析不受影响。</span>
          <router-link class="btn-mini" to="/settings?tab=dependencies">去设置 · 运行依赖 配置</router-link>
          <button class="btn-mini" type="button" @click="refreshMediaHealth">重新检查</button>
        </div>
        <div class="card-body tight">
          <VideoPlayer :stream="previewStream" :task-id="store.currentTaskId"
                       :seek="videoSeek" @timeupdate="onVideoTime" />
          <p v-if="!linkIndexSummary" class="hint-inline media-link-note">
            该流没有帧索引（旧任务需重新分析），视频与曲线只能独立查看。
          </p>
        </div>
      </section>
      </div>
      <div class="mb-12">
        <div class="card">
          <div class="card-head">流质量对比</div>
          <div class="card-body tight stream-list">
            <table class="tbl" v-if="streams.length">
              <thead>
                <tr>
                  <th>SSRC / 会话</th><th>传输</th><th>包数</th><th>码率</th>
                  <th>抖动</th><th>缺口</th><th>对端丢包</th><th>RTT</th><th>静默</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="st in streams" :key="st.id">
                  <td class="stream-cell"><strong>{{ st.ssrc == null ? '未知 SSRC' : '0x' + st.ssrc.toString(16) }}</strong><router-link v-if="st.session_id" :to="{ name: 'session-detail', params: { id: st.session_id }, query: { task: store.currentTaskId } }">会话 #{{st.session_id}} <AppIcon name="open" /></router-link><small v-else>未关联会话</small></td>
                  <td><span class="proto">{{ st.transport }}</span></td>
                  <td class="num">{{ st.packet_count }}</td>
                  <td class="num">{{ st.avg_bitrate != null ? fmt(st.avg_bitrate, 0) : '—' }}</td>
                  <td class="num" :class="st.jitter_avg > 50 ? 'text-warning' : ''">
                    {{ st.jitter_avg != null ? fmt(st.jitter_avg, 2) : '—' }}
                  </td>
                  <td class="num" :class="st.seq_gap_packets ? 'text-critical' : ''">
                    {{ st.seq_gap_packets }}
                  </td>
                  <td class="num" :class="st.extra?.rtcp?.fraction_lost_latest > 1 ? 'text-warning' : ''"
                      :title="st.extra?.rtcp ? '来自对端 RTCP 接收报告' : '抓包中未观察到 RTCP 接收报告'">
                    {{ st.extra?.rtcp?.fraction_lost_latest != null
                      ? fmt(st.extra.rtcp.fraction_lost_latest, 2) + '%' : '—' }}
                  </td>
                  <td class="num"
                      :title="st.extra?.rtcp?.rtt_estimated ? 'TCP 承载没有逐帧时间戳，到达时间由时间窗插值，RTT 仅为估算值' : ''">
                    {{ st.extra?.rtcp?.rtt_ms_latest != null
                      ? fmt(st.extra.rtcp.rtt_ms_latest, 1) + 'ms'
                        + (st.extra.rtcp.rtt_estimated ? '（估算）' : '') : '—' }}
                  </td>
                  <td class="num" :class="st.max_gap > 3 ? 'text-warning' : ''">
                    {{ st.max_gap != null ? fmt(st.max_gap, 2) : '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="empty-state bare">
              <div class="state-illustration" aria-hidden="true"><AppIcon name="wave" /></div>
              <p class="state-title">未发现媒体流</p>
              <p class="state-detail">可能是媒体未经过抓包点，或媒体端口未建立连接。</p>
              <div class="state-actions">
                <router-link :to="{ name: 'diagnostics', query: { task: store.currentTaskId } }" class="btn sm">查看诊断</router-link>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 说明 -->
      <div class="card">
        <div class="card-head">指标口径说明</div>
        <div class="card-body">
          <div class="notes">
            <div class="note-item">
              <b>序号缺口 ≠ 网络丢包</b>
              <p>缺口是"在抓包点观察到的序号不连续"。可能来自真实丢包、
                抓包缓冲区溢出、或抓包点位于会话中途。
                <span class="text-critical">TCP 承载时尤其不能直接判定为丢包</span>——
                TCP 本身可靠，缺口通常意味着抓包不完整。</p>
            </div>
            <div class="note-item">
              <b>抖动按 RFC 3550 计算</b>
              <p>J(i) = J(i-1) + (|D(i-1,i)| - J(i-1)) / 16，
                其中 D 是传输时间差。国标 PS 流时钟频率为 90000。
                抖动只反映到达间隔变化，不代表画面质量。</p>
            </div>
            <div class="note-item">
              <b>码率是网络层统计</b>
              <p>这里统计的是抓包点观察到的 RTP 字节速率，
                <span class="text-warning">不等于编码器输出的视频码率</span>。
                两者差异来自封装开销、重传与抓包丢失。</p>
            </div>
            <div class="note-item">
              <b>静默可能是正常的</b>
              <p>静止画面的监控流码率极低，长间隔可能是正常可变码率行为。
                需结合诊断规则与其他指标综合判断。</p>
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* 内容区卡片化：1px 线框、12px 圆角、面板阴影；数字等宽。 */
.card { border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--panel-shadow); }
.kpi { border-radius: 12px; }
.num, .mono, .mono-sm, .kpi-value { font-variant-numeric: tabular-nums; }
.stream-list .tbl td, .stream-list .tbl th { padding-top: 11px; padding-bottom: 11px; }

/* 状态样式由 theme.css 全局定义；嵌在卡片内的空态用 .bare 变体去框线。 */

/* 码率 / 抖动 / 缺口三 tab：沿用全站分段控件，分段按钮提到 28px。 */
.trend-head .seg > button { height: 28px; font-size: var(--fs-sm, 12px); }
.trend-panel {overflow:hidden}
.trend-head {display:flex;justify-content:space-between;align-items:center;gap:10px;padding:14px 18px;background:var(--surface-2);border-bottom:1px solid var(--line)}
.trend-head h2 {font-size:var(--fs-h, 15px);font-weight:650}
.chart-lg {height:clamp(220px,30vh,350px);margin:12px 8px 4px}
.trend-panel .hint-inline {padding:0 18px 12px}
.stream-list {overflow:auto;max-height:460px}
.stream-list th {position:sticky;top:0;background:var(--surface-2)}

.hint-inline { font-size: 11.5px; color: var(--text-4); font-weight: 400; }
.link-hint { padding: 0 18px 12px; }
.media-link-note { padding: 8px 2px 0; }

.notes { display: flex; flex-direction: column; gap: 13px; }
.note-item { padding-left: 11px; border-left: 2px solid var(--line-2); }
.note-item b {
  display: block; font-size: 12.5px;
  color: var(--text); font-weight: 600; margin-bottom: 4px;
}
.note-item p {
  font-size: 12px; color: var(--text-3);
  line-height: 1.75;
}
.stream-cell strong{display:block;font:600 12px var(--font-mono)}.stream-cell small,.stream-cell a{font-size:11px}.stream-cell small{color:var(--text-3)}
.trend-panel .chart-lg { border-top:1px solid var(--line); }
.media-workspace { display:grid; grid-template-columns:minmax(0,1.6fr) minmax(290px,1fr); gap:var(--space-3); align-items:start; }
.media-workspace > :only-child { grid-column:1/-1; }
.media-preview .card-head { display:flex; align-items:center; justify-content:space-between; gap:8px; }
/* FFmpeg 缺失提示（走查第 2 项）：只贴在视频预览区，不挡趋势与流表。 */
.ffmpeg-note {
  display:flex; flex-wrap:wrap; align-items:center; gap:6px 10px;
  margin:12px 16px 0; padding:10px 12px;
  background:var(--warning-soft); border:1px solid color-mix(in srgb, var(--warning) 30%, transparent);
  border-left:3px solid var(--warning); border-radius:var(--radius);
  font-size:12px; line-height:1.6; color:var(--text-2);
}
.ffmpeg-note strong { color:var(--text); }
@media (max-width:900px) { .media-workspace { grid-template-columns:minmax(0,1fr); } }
</style>
