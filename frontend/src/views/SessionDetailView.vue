<script setup>
import { ref, onMounted, onUnmounted, computed, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { loadECharts } from '../utils/chartLoader'
import { chartBase as baseOption, chartPalette } from '../utils/chartTheme'
import { bindChartResize } from '../utils/chartResize'
import { api } from '../api/client'
import {
  countTone,
  endReasonTone as endReasonToneOf,
  mediaTone as mediaToneOf,
  metricTone,
  signalTone as signalToneOf,
  THRESHOLDS
} from '../utils/metrics'
import { useTaskStore } from '../stores/task'
import SipLadder from '../components/SipLadder.vue'
import PageNav from '../components/PageNav.vue'
import NatTopology from '../components/NatTopology.vue'
import {
  clearReturnContext, saveReturnContext,
  sessionReportUrl, takeRestoreScroll
} from '../router/taskNavigation'
import { appendTimelinePage } from '../utils/timelinePages'
import { loadSessionMetrics } from '../utils/sessionMetrics'

const store = useTaskStore()
const route = useRoute()
const router = useRouter()
const sid = Number(route.params.id)

const session = ref(null)
const topology = ref(null)
const topologyError = ref('')
const sip = ref([])
const sipTotal = ref(0) // R3-P1-09：会话 SIP 总数（分页接口返回 total 时才有）
const sipTruncated = computed(() => sipTotal.value > sip.value.length)
const timeline = ref([])
const showAllEvents = ref(false) // 仅旧接口（无 total）时用：本地展开全部
const timelinePage = ref(1)
const timelineTotal = ref(0)
const timelinePaged = ref(false) // 后端返回 total 即进入分页模式
const timelineLoadingMore = ref(false)
// R3-P1-09：时间线默认仍 30 条，“显示全部”改为分页追加而非一次全量；
// 追加页 100 条/页，page_size 上限 500（与 review-3 约定一致）。
const TIMELINE_PAGE_SIZE = 30
const TIMELINE_APPEND_SIZE = 100
const visibleTimeline = computed(() =>
  timelinePaged.value ? timeline.value
    : showAllEvents.value ? timeline.value : timeline.value.slice(0, 30))
const timelineHasMore = computed(() =>
  timelinePaged.value
    ? timeline.value.length < timelineTotal.value
    : !showAllEvents.value && timeline.value.length > 30)
const streams = ref([])
const metrics = ref([])
// R4-F-03：422 降级展示标志——超 12 条流时仅展示前 12 条，界面明示总数。
const metricsDegraded = ref(false)
const metricsStreamTotal = ref(0)
const diagnostics = ref([])
const diagnosticsTotal = ref(0) // 会话诊断总数（接口返回的 total），用于截断提示
const diagnosticsTruncated = computed(() => diagnosticsTotal.value > diagnostics.value.length)
const loading = ref(true)
const err = ref('')
const selectedFrame = computed(() => Number(route.query.frame) || undefined)
const selectedMsg = computed(() => {
  const frame = selectedFrame.value
  return sip.value.find(message => message.packet_id === frame) || (frame ? null : sip.value[0])
})
const taskSessions = ref([])
const sessionPage = ref(1)
const sessionsTotal = ref(0)
const sessionsError = ref('')
const sessionsLoading = ref(false)
async function loadSessionChoices(page = 1) {
  sessionsLoading.value = true
  sessionsError.value = ''
  try {
    const response = await api.sessions(session.value.task_id, { page, page_size: 50 })
    if (!active) return
    taskSessions.value = response.items
    sessionsTotal.value = response.total
    sessionPage.value = page
  } catch (error) {
    sessionsError.value = error.message
  } finally {
    sessionsLoading.value = false
  }
}
const priorityFinding = computed(() => {
  const severity = { critical: 0, warning: 1, info: 2 }
  return [...diagnostics.value].sort((a, b) =>
    (severity[a.severity] ?? 3) - (severity[b.severity] ?? 3))[0]
})
function changeSession(event) {
  // 切换会话即丢弃旧帧号与旧返回上下文：检查器只跟当前会话走。
  clearReturnContext()
  router.push({ name: 'session-detail', params: { id: event.target.value },
    query: { task: session.value.task_id } })
}
watch(session, value => { if (value) loadSessionChoices() })
const filterMethod = ref('')
const filterCallId = ref('')

// 判定语义集中在 utils/metrics：同一事实在各页面显示同样的颜色。
const sessionTopology = computed(() =>
  topology.value?.sessions?.find(item => item.session_id === Number(sid)) || null)
const signalTone = computed(() => signalToneOf(session.value?.signal_status))
const mediaTone = computed(() => mediaToneOf(session.value?.media_status))
const endReasonTone = computed(() => endReasonToneOf(session.value?.end_reason))
const diagnosticTone = computed(() => countTone(
  session.value?.critical_count || 0, session.value?.warning_count || 0))
const firstMediaTone = computed(() => metricTone(
  session.value?.first_media_latency == null
    ? null : session.value.first_media_latency * 1000,
  THRESHOLDS.firstMediaMs))
const firstKeyframeTone = computed(() => metricTone(
  session.value?.first_keyframe_latency == null
    ? null : session.value.first_keyframe_latency * 1000,
  THRESHOLDS.firstKeyframeMs))

// 子请求各自独立，任一失败只影响对应板块
const panelErrors = ref({ sip: null, timeline: null, media: null, metrics: null, diagnostics: null })
const panelKeys = ['sip', 'timeline', 'media', 'metrics', 'diagnostics']
const panelRequests = {
  // R3-P1-09：会话 SIP 按 review-3 约定取 page/page_size（上限 500），
  // 后端未落地分页时忽略参数、仍返全量，前端按 total 有无自动适配。
  sip: (id) => api.sessionSip(id, { page: 1, page_size: 500 }),
  timeline: (id) => api.sessionTimeline(id, { page: 1, page_size: TIMELINE_PAGE_SIZE }),
  media: api.sessionMedia,
  // R4-F-03：超 12 条流报 422 时自动取前 12 条降级展示（loadSessionMetrics），
  // 不再只留“重试”按钮；降级标志供界面明示总数。返回 { items } 以保持
  // loadPanels / retryPanel 的“取 res.items”契约不变。
  metrics: (id) => loadSessionMetrics(api, id, streams.value).then((r) => {
    metricsDegraded.value = r.degraded
    metricsStreamTotal.value = r.streamTotal
    return { items: r.items }
  }),
  // 会话诊断默认只取前 50 条会静默截断：按诊断列表同上限取前 200 条，
  // 仍不够时在界面注明总数，不让用户以为这就是全部。
  diagnostics: (id) => api.sessionDiagnostics(id, { page_size: 200 })
}

const charts = {}
async function chart(id, opt) {
  const el = document.getElementById(id)
  if (!el) return
  // 图表库是异步加载的，等它回来时容器可能已经因切换任务被移除
  const echarts = await loadECharts()
  if (!el.isConnected) return
  if (!charts[id] || charts[id].getDom() !== el) charts[id] = echarts.init(el)
  charts[id].setOption(opt, true)
}

const chartBase = (extra = {}) => baseOption({
  grid: { left: 52, right: 16, top: 20, bottom: 26 },
  tooltip: { trigger: 'axis' },
  ...extra
})

let C = chartPalette()

async function load() {
  loading.value = true
  // 重新加载时先清空旧板块错误，避免上一次的提示残留
  panelKeys.forEach(key => { panelErrors.value[key] = null })
  try {
    const [detail, source] = await Promise.all([api.session(sid), api.sessionSource(sid)])
    if (!active) return
    session.value = { ...detail, task_id: source.task_id }
    store.setCurrent(source.task_id)
    if (!store.task) store.loadTask(source.task_id).catch(() => {})
    try {
      topology.value = await api.natTopology(source.task_id)
      topologyError.value = ''
    } catch {
      topology.value = null
      topologyError.value = '拓扑摘要读取失败，不影响其他指标'
    }
    await loadPanels()
  } catch (e) {
    // 这里只可能是主请求（session / source）失败，此时页面确实没有数据
    err.value = e.message
  } finally {
    loading.value = false
  }
}

// 子板块逐一汇总：每个请求独立赋值，失败只记录在该板块上
async function loadPanels() {
  const results = await Promise.allSettled(
    panelKeys.map(key => Promise.resolve().then(() => panelRequests[key](sid)))
  )
  if (!active) return
  panelKeys.forEach((key, i) => {
    const result = results[i]
    if (result.status === 'fulfilled') {
      const items = result.value?.items || []
      if (key === 'sip') {
        sip.value = items
        sipTotal.value = result.value?.total ?? items.length
      } else if (key === 'timeline') {
        timeline.value = items
        timelinePage.value = 1
        timelinePaged.value = typeof result.value?.total === 'number'
        timelineTotal.value = result.value?.total ?? items.length
        showAllEvents.value = false
      } else if (key === 'media') streams.value = items
      else if (key === 'metrics') metrics.value = items
      else if (key === 'diagnostics') {
        diagnostics.value = items
        diagnosticsTotal.value = result.value?.total ?? items.length
      }
      panelErrors.value[key] = null
    } else {
      panelErrors.value[key] = result.reason?.message || '该板块加载失败'
    }
  })
  await nextTick()
  if (active) renderCharts()
}

// 单个板块重试：只重发该请求，其它已加载板块保持原样。
// 同一板块的并发重试用序列号防止旧响应覆盖新结果。
const panelRetrySeq = {}
async function retryPanel(key) {
  const seq = (panelRetrySeq[key] = (panelRetrySeq[key] || 0) + 1)
  panelErrors.value[key] = null
  try {
    const res = await panelRequests[key](sid)
    if (!active || seq !== panelRetrySeq[key]) return
    const items = res?.items || []
    if (key === 'sip') {
      sip.value = items
      sipTotal.value = res?.total ?? items.length
    } else if (key === 'timeline') {
      timeline.value = items
      timelinePage.value = 1
      timelinePaged.value = typeof res?.total === 'number'
      timelineTotal.value = res?.total ?? items.length
      showAllEvents.value = false
    } else if (key === 'media') streams.value = items
    else if (key === 'metrics') metrics.value = items
    else if (key === 'diagnostics') {
      diagnostics.value = items
      diagnosticsTotal.value = res?.total ?? items.length
    }
    if (key === 'metrics') {
      await nextTick()
      if (active) renderCharts()
    }
  } catch (e) {
    if (!active) return
    panelErrors.value[key] = e.message || '该板块加载失败'
  }
}

// R3-P1-09：时间线“显示全部”改为分页追加。旧接口无 total 时不进这里
// （timelinePaged 为 false），仍走本地展开；后端若忽略 page 参数重返
// 同一页，去重后 0 条新增即视为已加载全部，避免空点。
async function loadMoreTimeline() {
  if (!timelinePaged.value || timelineLoadingMore.value || !timelineHasMore.value) return
  timelineLoadingMore.value = true
  try {
    const res = await api.sessionTimeline(sid, { page: timelinePage.value + 1, page_size: TIMELINE_APPEND_SIZE })
    if (!active) return
    const merged = appendTimelinePage(timeline.value, res?.items || [], res?.total)
    timeline.value = merged.items
    timelinePage.value++
    timelineTotal.value = merged.total
    if (merged.added === 0) timelineTotal.value = timeline.value.length
  } catch (e) {
    if (!active) return
    panelErrors.value.timeline = e.message || '该板块加载失败'
  } finally {
    timelineLoadingMore.value = false
  }
}

function renderCharts() {
  C = chartPalette()
  // 码率趋势
  const brSeries = []
  metrics.value.forEach((m, i) => {
    if (!m.bitrate_series?.length) return
    brSeries.push({
      name: 'SSRC ' + (m.ssrc || i),
      type: 'line', smooth: false, showSymbol: false,
      lineStyle: { width: 1.6 },
      data: m.bitrate_series.map(p => [p.t, p.v])
    })
  })
  chart('chart-bitrate', chartBase({
    legend: { top: 0, textStyle: { color: C.dim, fontSize: 11 } },
    xAxis: { type: 'value', name: '秒', axisLine: { lineStyle: { color: C.line2 } },
             splitLine: { lineStyle: { color: C.line } } },
    yAxis: { type: 'value', name: 'kbps', splitLine: { lineStyle: { color: C.line } } },
    series: brSeries.length ? brSeries : []
  }))

  // 抖动趋势
  const jSeries = []
  metrics.value.forEach((m, i) => {
    if (!m.jitter_series?.length) return
    jSeries.push({
      name: 'SSRC ' + (m.ssrc || i),
      type: 'line', smooth: false, showSymbol: false,
      lineStyle: { width: 1.6 },
      data: m.jitter_series.map(p => [p.t, p.v])
    })
  })
  chart('chart-jitter', chartBase({
    legend: { top: 0, textStyle: { color: C.dim, fontSize: 11 } },
    xAxis: { type: 'value', name: '秒', axisLine: { lineStyle: { color: C.line2 } },
             splitLine: { lineStyle: { color: C.line } } },
    yAxis: { type: 'value', name: 'ms', splitLine: { lineStyle: { color: C.line } } },
    series: jSeries.length ? jSeries : []
  }))
}

const ladder = ref(null)

const filteredSip = computed(() => {
  let arr = sip.value
  if (filterMethod.value) {
    arr = arr.filter(m => (m.method || String(m.status_code)) === filterMethod.value)
  }
  if (filterCallId.value) {
    arr = arr.filter(m => (m.call_id || '').includes(filterCallId.value))
  }
  return arr
})

const methods = computed(() => {
  const s = new Set()
  sip.value.forEach(m => s.add(m.method || String(m.status_code)))
  return [...s].sort()
})

function selectMsg(m) {
  router.replace({ query: { ...route.query, frame: m.packet_id } })
}

function gotoPacket(packetId) {
  if (!packetId) return
  // 去报文页前记下返回上下文：回来时恢复本会话、该帧号与滚动位置。
  saveReturnContext({
    kind: 'session', taskId: session.value?.task_id, sessionId: sid,
    frame: packetId, scrollY: window.scrollY
  })
  router.push({ name: 'packets', query: { task: session.value?.task_id, number: packetId } })
}

function downloadSvg() {
  const data = ladder.value?.exportSvg()
  if (!data) return
  const blob = new Blob([data], { type: 'image/svg+xml' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `session-${sid}-timeline.svg`
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

const fmt = (v, d = 3) => v == null ? '—' : Number(v).toFixed(d)

// 诊断等级中文映射，与工作台诊断区同一口径，不再直接渲染英文原文。
const SEV_LABEL = { critical: '严重', warning: '警告', info: '提示', unknown: '未知' }

let active = true
let unbindResize = null
onMounted(async () => {
  window.addEventListener('alma-theme-changed', renderCharts)
  unbindResize = bindChartResize(charts)
  await load()
  // 从报文页返回：恢复离开时的滚动位置（只恢复一次，刷新不复位）。
  // 深链刷新（?frame=）不经过这里，帧号由路由 query 直接恢复。
  const restoreY = takeRestoreScroll()
  if (restoreY != null) {
    await nextTick()
    window.scrollTo(0, restoreY)
  }
})
onUnmounted(() => {
  active = false
  window.removeEventListener('alma-theme-changed', renderCharts)
  unbindResize?.()
  Object.values(charts).forEach(instance => instance.dispose())
})
</script>

<template>
  <div class="page">
    <PageNav
      :title="`会话 #${sid}`"
      :sub="session ? `${session.device_id || '未知设备'} · ${session.session_type === 'live' ? '实时点播' : '回放'} · ${session.start_time?.toFixed(2)}s 开始` : ''"
      :crumbs="[{label:'工作台', to:'/'}, {label:session ? '任务 #'+session.task_id : '历史任务', to:session ? '/tasks/'+session.task_id : '/tasks'}, {label:`会话 #${sid}`}]" />

    <!-- 会话身份与选中帧持续可见（走查第 3 项）：滚动时仍贴在顶栏下，
         帧号与右侧检查器同一来源（?frame=），从报文页返回后也一致。 -->
    <div v-if="session" class="context-bar" role="status" aria-label="当前会话与选中帧">
      <span>会话 <b class="mono">#{{ sid }}</b></span>
      <span class="ctx-sep" aria-hidden="true">·</span>
      <span class="truncate">{{ session.device_id || '未知设备' }}</span>
      <span class="ctx-sep" aria-hidden="true">·</span>
      <span>任务 <b class="mono">#{{ session.task_id }}</b></span>
      <span class="spacer"></span>
      <span v-if="selectedMsg">当前帧 <b class="mono">#{{ selectedMsg.packet_id }}</b> · 检查器已同步</span>
      <span v-else-if="selectedFrame">当前帧 <b class="mono">#{{ selectedFrame }}</b> · 未在已载入时序中找到</span>
      <span v-else>未选帧 · 点时序图任意一条消息</span>
      <button v-if="selectedMsg" class="btn-mini" type="button" @click="gotoPacket(selectedMsg.packet_id)">在报文中查看</button>
    </div>

    <div v-if="err" class="error-state mb-14" role="alert">
      <div class="state-illustration" aria-hidden="true"><AppIcon name="warning" /></div>
      <p class="state-title">会话加载失败</p>
      <p class="state-detail">{{ err }}</p>
      <div class="state-actions"><router-link to="/tasks" class="btn sm">返回历史任务</router-link></div>
    </div>

    <template v-if="session">
      <section class="investigation-summary" aria-labelledby="investigation-title">
        <div>
          <div class="session-picker">
            <label for="investigation-session">切换会话</label>
            <select id="investigation-session" :value="sid" :disabled="sessionsLoading" @change="changeSession">
              <option v-if="!taskSessions.some(item => item.id === sid)" :value="sid">会话 #{{ sid }}</option>
              <option v-for="item in taskSessions" :key="item.id" :value="item.id">
                #{{ item.id }} · {{ item.device_id || '未知设备' }}
              </option>
            </select>
            <button v-if="sessionPage > 1" class="btn-mini" :disabled="sessionsLoading" @click="loadSessionChoices(sessionPage - 1)">上一页</button>
            <button v-if="sessionPage * 50 < sessionsTotal" class="btn-mini" :disabled="sessionsLoading" @click="loadSessionChoices(sessionPage + 1)">下一页</button>
          </div>
          <p v-if="sessionsError" role="status">{{ sessionsError }} <button class="btn-mini" @click="loadSessionChoices(sessionPage)">重试</button></p>
          <p v-if="priorityFinding" class="investigation-evidence">
            {{ { confirmed: '已确认', suspected: '疑似', insufficient: '证据不足' }[priorityFinding.evidence_level] }}
            · {{ priorityFinding.rule_id }}
          </p>
          <h2 id="investigation-title">{{ priorityFinding?.title || '会话调查' }}</h2>
          <p>{{ priorityFinding?.description || (panelErrors.diagnostics ? '诊断暂不可用，可先复核会话时序。' : '从时序中选择一条 SIP 消息，查看相关字段和原始报文。') }}</p>
          <p v-if="priorityFinding?.recommendations?.length">{{ priorityFinding.recommendations[0] }}</p>
          <button v-if="priorityFinding?.related_packet_ids?.length" class="btn-mini"
                  @click="gotoPacket(priorityFinding.related_packet_ids[0])">
            <AppIcon name="open" /> 查看证据 #{{ priorityFinding.related_packet_ids[0] }}
          </button>
        </div>
        <aside class="investigation-ai">
          <button class="investigation-ai-button" @click="store.openAiPanel('sip')">
            <img src="/brand/deepseek.svg" alt="" /> DeepSeek 专家会诊（任务级）
          </button>
          <p>任务级会诊：覆盖任务 #{{ session.task_id }} 的全部会话，不只是本场会话。发送前可预览并确认摘要。</p>
          <!-- 会话摘要导出（走查第 5 项）：只导出本场会话，范围与任务级
               报告不同；不含原始报文头。后端契约见 taskNavigation.js 的
               sessionReportUrl（GET /sessions/{id}/report?format=md|json）。 -->
          <div class="investigation-export">
            <strong>导出本会话摘要</strong>
            <p>仅含会话 #{{ sid }}：结论、证据级别、原始帧号与抓包观察范围。</p>
            <div class="export-acts">
              <a class="btn-mini" :href="sessionReportUrl(sid, 'md')" download>导出 .md</a>
              <a class="btn-mini" :href="sessionReportUrl(sid, 'json')" download>导出 .json</a>
            </div>
          </div>
        </aside>
      </section>
      <div class="investigation-grid">
<!-- SIP 时序图 -->
      <div class="card investigation-trace">
        <div class="card-head">
          <AppIcon name="signal" /> SIP 信令时序
          <span class="count-badge">{{ filteredSip.length }} 条</span>
          <span class="spacer"></span>
          <select v-model="filterMethod" class="mini-select">
            <option value="">全部方法</option>
            <option v-for="m in methods" :key="m" :value="m">{{ m }}</option>
          </select>
          <input v-model="filterCallId" class="mini-input" placeholder="Call-ID 过滤" />
          <button v-if="panelErrors.sip" class="btn-mini" @click="retryPanel('sip')">重试</button>
          <button class="btn-mini" @click="downloadSvg">导出 SVG</button>
        </div>
        <div v-if="panelErrors.sip" class="err-box flat" role="alert">
          该板块加载失败{{ panelErrors.sip ? `：${panelErrors.sip}` : '' }}
        </div>
        <div v-else v-panel-change="filterMethod" class="card-body timeline-body">
          <p v-if="sipTruncated" class="note-inline" role="status">
            会话 SIP 消息仅加载前 500 条（共 {{ sipTotal }} 条），请用方法或 Call-ID 过滤缩小范围。
          </p>
          <SipLadder ref="ladder" :messages="filteredSip" :selected-frame="selectedFrame" @select="selectMsg" />
        </div>
      </div>
<!-- 选中消息详情 -->
      <div v-if="selectedMsg" class="card investigation-inspector">
        <div class="card-head">
          <AppIcon name="file" /> 报文检查器 · #{{ selectedMsg.packet_id }}
          <span class="spacer"></span>
          <button class="btn-mini" @click="gotoPacket(selectedMsg.packet_id)">在报文中查看</button>
        </div>
        <div :key="selectedMsg.packet_id" class="card-body">
          <div class="msg-grid">
            <div><span>方法</span><b class="mono">{{ selectedMsg.is_request ? selectedMsg.method : selectedMsg.status_code }}</b></div>
            <div><span>Call-ID</span><b class="mono truncate">{{ selectedMsg.call_id || '—' }}</b></div>
            <div><span>From Tag</span><b class="mono">{{ selectedMsg.from_tag || '—' }}</b></div>
            <div><span>To Tag</span><b class="mono">{{ selectedMsg.to_tag || '—' }}</b></div>
            <div><span>CSeq</span><b class="mono">{{ selectedMsg.cseq || '—' }}</b></div>
            <div><span>源</span><b class="mono">{{ selectedMsg.source_ip }}:{{ selectedMsg.source_port }}</b></div>
            <div><span>目的</span><b class="mono">{{ selectedMsg.destination_ip }}:{{ selectedMsg.destination_port }}</b></div>
            <div><span>国标命令</span><b>{{ selectedMsg.gb_command || '—' }}</b></div>
          </div>
          <div v-if="selectedMsg.sdp" class="sdp-block">
            <div class="diag-label">SDP</div>
            <div class="sdp-grid">
              <div><span>连接地址</span><b class="mono">{{ selectedMsg.sdp.connection_address || '—' }}</b></div>
              <div><span>媒体</span><b class="mono">
                {{ (selectedMsg.sdp.media || []).map(m => `${m.type}/${m.port}/${m.protocol}`).join(', ') || '—' }}
              </b></div>
              <div><span>setup</span><b class="mono">{{ selectedMsg.sdp.setup || '—' }}</b></div>
              <div><span>y= SSRC</span><b class="mono">{{ selectedMsg.sdp.y_ssrc || '—' }}</b></div>
              <div><span>方向</span><b>{{ selectedMsg.sdp.stream_mode || '—' }}</b></div>
            </div>
          </div>
          <div v-if="selectedMsg.body_preview" class="body-block">
            <div class="diag-label">正文</div>
            <pre class="body-pre">{{ selectedMsg.body_preview }}</pre>
          </div>
        </div>
      </div>
        <aside v-else class="card investigation-inspector">
          <div class="card-head">报文检查器</div>
          <div class="card-body">请选择一条可用的 SIP 消息。</div>
        </aside>
      </div>

      <!-- 会话摘要 -->
      <div class="kpis k8 mb-16">
        <div class="kpi">
          <div class="kpi-label">设备 ID</div>
          <div class="kpi-mono">{{ session.device_id || '—' }}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">信令状态</div>
          <div class="kpi-value" :class="signalTone">
            {{ { success: '成功', failed: '失败', incomplete: '不完整', unknown: '未知' }[session.signal_status] }}
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">媒体状态</div>
          <div class="kpi-value" :class="mediaTone">
            {{ { received: '已收到', no_media: '无媒体', undecodable: '不可解码', unknown: '未知' }[session.media_status] }}
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">会话时长</div>
          <div class="kpi-value">{{ fmt(session.total_duration, 2) }}<span class="kpi-unit">s</span></div>
        </div>
        <div class="kpi">
          <div class="kpi-label">INVITE 响应</div>
          <div class="kpi-value" :class="session.invite_latency == null ? 'na' : ''">
            {{ session.invite_latency != null ? fmt(session.invite_latency, 3) : '无法计算' }}
            <span v-if="session.invite_latency != null" class="kpi-unit">s</span>
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">首媒体包</div>
          <div class="kpi-value" :class="firstMediaTone">
            {{ session.first_media_latency != null ? fmt(session.first_media_latency, 3) : '无媒体' }}
            <span v-if="session.first_media_latency != null" class="kpi-unit">s</span>
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">首关键帧（估算）</div>
          <div class="kpi-value" :class="firstKeyframeTone"
               title="按首个关键帧在流内的偏移估算，不是播放器实际显示时间">
            {{ session.first_keyframe_latency != null
              ? fmt(session.first_keyframe_latency, 3) : '无法计算' }}
            <span v-if="session.first_keyframe_latency != null" class="kpi-unit">s</span>
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">结束原因</div>
          <div class="kpi-value" style="font-size:14px" :class="endReasonTone">
            {{ { normal: '正常', abnormal: '异常', capture_ended: '抓包结束', rejected: '被拒绝', redirected: '已重定向', cancelled: '已取消', unknown: '未知' }[session.end_reason] }}
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">诊断</div>
          <div class="kpi-value" :class="diagnosticTone">
            {{ session.diagnostic_count }}
          </div>
        </div>
      </div>

      <!-- 协商参数 -->
      <div class="card mb-16">
        <div class="card-head">SDP 协商参数</div>
        <div class="card-body">
          <div class="param-grid">
            <div class="param">
              <span>协商地址</span>
              <b class="mono">{{ session.negotiated_ip || '—' }}</b>
            </div>
            <div class="param">
              <span>协商端口</span>
              <b class="mono">{{ session.negotiated_port || '—' }}</b>
            </div>
            <div class="param">
              <span>传输方式</span>
              <b>{{ session.negotiated_transport || '—' }}</b>
            </div>
            <div class="param">
              <span>Subject SSRC</span>
              <b class="mono">{{ session.subject_ssrc || '—' }}</b>
            </div>
            <div class="param">
              <span>SDP y= SSRC</span>
              <b class="mono">{{ session.sdp_ssrc || '—' }}</b>
            </div>
            <div class="param">
              <span>媒体流数</span>
              <b>{{ session.media_stream_count }}</b>
            </div>
          </div>
          <div v-if="session.subject_ssrc && session.sdp_ssrc && session.subject_ssrc.replace(/^0+/,'') !== session.sdp_ssrc.replace(/^0+/,'')"
               class="ssrc-warn">
            <AppIcon name="warning" /> SSRC 不一致：Subject 为 {{ session.subject_ssrc }}，SDP y= 为 {{ session.sdp_ssrc }}
          </div>
        </div>
      </div>

      <section v-if="sessionTopology" class="card mb-16" aria-labelledby="nat-topology-title">
        <div class="card-head"><span id="nat-topology-title">地址拓扑</span>
          <span class="count-badge">SDP 声明 vs 抓包实际</span></div>
        <div class="card-body">
          <NatTopology :sessions="[sessionTopology]" compact />
        </div>
      </section>
      <p v-else-if="topologyError" class="hint-inline">{{ topologyError }}</p>

      <section class="card mb-16" aria-labelledby="event-timeline-title">
        <div class="card-head">
          <span id="event-timeline-title">信令与媒体事件</span>
          <span class="count-badge">{{ timelinePaged ? `${timeline.length} / ${timelineTotal}` : timeline.length }} 条</span>
          <span class="spacer"></span>
          <button v-if="panelErrors.timeline" class="btn-mini" @click="retryPanel('timeline')">重试</button>
          <button v-else-if="timelinePaged && timelineHasMore" class="btn-mini" :disabled="timelineLoadingMore" @click="loadMoreTimeline">
            {{ timelineLoadingMore ? '加载中…' : `加载更多（已加载 ${timeline.length} / 共 ${timelineTotal} 条）` }}
          </button>
          <button v-else-if="!timelinePaged && timeline.length > 30" class="btn-mini" @click="showAllEvents = !showAllEvents">
            {{ showAllEvents ? '收起' : '查看全部' }}
          </button>
        </div>
        <div v-if="panelErrors.timeline" class="err-box flat" role="alert">
          该板块加载失败{{ panelErrors.timeline ? `：${panelErrors.timeline}` : '' }}
        </div>
        <ol v-else-if="visibleTimeline.length" class="event-timeline">
          <li v-for="(event, index) in visibleTimeline" :key="`${event.type}-${event.timestamp}-${index}`">
            <time class="event-time mono">{{ fmt(event.timestamp, 3) }}s</time>
            <span class="event-dot" :class="event.severity"></span>
            <div class="event-content">
              <strong>{{ event.label }}</strong>
              <p>{{ event.detail }}</p>
            </div>
            <button v-if="event.packet_id || event.related_packet_ids?.length" class="btn-mini"
                    @click="gotoPacket(event.packet_id || event.related_packet_ids[0])">查看报文</button>
          </li>
        </ol>
        <div v-else class="empty-state bare">
          <div class="state-illustration" aria-hidden="true"><AppIcon name="info" /></div>
          <p class="state-title">没有可定位时间的事件</p>
          <p class="state-detail">该会话没有带时间戳的信令或媒体事件，可查看下方时序图。</p>
        </div>
      </section>

      <!-- 媒体指标 -->
      <!-- R4-F-03：422 降级展示时明示总数与“仅前 12 条”，不让用户误以为这就是全部。 -->
      <p v-if="metricsDegraded" class="hint" role="status">
        该会话共 {{ metricsStreamTotal }} 条媒体流，单次最多返回 12 条，此处仅展示前 12 条。
      </p>
      <div class="grid-2 mb-16">
        <div class="card">
          <div class="card-head">
            媒体码率趋势
            <span class="spacer"></span>
            <button v-if="panelErrors.metrics" class="btn-mini" @click="retryPanel('metrics')">重试</button>
          </div>
          <div v-if="panelErrors.metrics" class="err-box flat" role="alert">
            该板块加载失败{{ panelErrors.metrics ? `：${panelErrors.metrics}` : '' }}
          </div>
          <div class="chart-md" id="chart-bitrate"></div>
          <div v-if="!panelErrors.metrics && !metrics.some(m => m.bitrate_series?.length)" class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="wave" /></div>
            <p class="state-title">无媒体流，无法计算码率</p>
            <p class="state-detail">该会话没有可用的码率采样。</p>
          </div>
        </div>
        <div class="card">
          <div class="card-head">
            RTP 抖动趋势（RFC 3550）
            <span class="spacer"></span>
            <button v-if="panelErrors.metrics" class="btn-mini" @click="retryPanel('metrics')">重试</button>
          </div>
          <div v-if="panelErrors.metrics" class="err-box flat" role="alert">
            该板块加载失败{{ panelErrors.metrics ? `：${panelErrors.metrics}` : '' }}
          </div>
          <div class="chart-md" id="chart-jitter"></div>
          <div v-if="!panelErrors.metrics && !metrics.some(m => m.jitter_series?.length)" class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="wave" /></div>
            <p class="state-title">无媒体流，无法计算抖动</p>
            <p class="state-detail">该会话没有可用的抖动采样。</p>
          </div>
        </div>
      </div>

      <!-- 媒体流列表 -->
      <div class="card mb-16">
        <div class="card-head">
          媒体流
          <span class="count-badge">{{ streams.length }}</span>
          <span class="spacer"></span>
          <button v-if="panelErrors.media" class="btn-mini" @click="retryPanel('media')">重试</button>
        </div>
        <div v-if="panelErrors.media" class="err-box flat" role="alert">
          该板块加载失败{{ panelErrors.media ? `：${panelErrors.media}` : '' }}
        </div>
        <div v-else class="card-body tight">
          <table class="tbl" v-if="streams.length">
            <thead>
              <tr>
                <th>SSRC</th><th>传输</th><th>端口</th><th>包数</th>
                <th>时长</th><th>码率</th><th>抖动</th><th>序号缺口</th>
                <th>乱序</th><th>最大静默</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="st in streams" :key="st.id">
                <td class="mono">{{ st.ssrc ? '0x' + st.ssrc.toString(16).padStart(8,'0') : '—' }}</td>
                <td><span class="proto">{{ st.transport }}</span></td>
                <td class="mono-sm">{{ st.source_port }} → {{ st.destination_port }}</td>
                <td class="num">{{ st.packet_count }}</td>
                <td class="num">{{ fmt(st.duration, 2) }}s</td>
                <td class="num">{{ st.avg_bitrate != null ? fmt(st.avg_bitrate, 0) + ' kbps' : '—' }}</td>
                <td class="num" :class="st.jitter_avg > 50 ? 'text-warning' : ''">
                  {{ st.jitter_avg != null ? fmt(st.jitter_avg, 2) + ' ms' : '—' }}
                </td>
                <td class="num" :class="st.seq_gap_packets ? 'text-critical' : ''">
                  {{ st.seq_gap_packets }}
                </td>
                <td class="num">{{ st.out_of_order_count }}</td>
                <td class="num" :class="st.max_gap > 3 ? 'text-warning' : ''">
                  {{ st.max_gap != null ? fmt(st.max_gap, 2) + 's' : '—' }}
                </td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="wave" /></div>
            <p class="state-title">未发现该会话的媒体流</p>
            <p class="state-detail">可能是媒体未经过抓包点，或媒体端口未建立连接。</p>
            <div class="state-actions">
              <router-link :to="{ name: 'media', query: { task: session.task_id } }" class="btn sm">查看媒体分析</router-link>
            </div>
          </div>
        </div>
      </div>

      <!-- 诊断 -->
      <div class="card mb-16">
        <div class="card-head">
          诊断结论
          <span class="count-badge">{{ diagnosticsTotal }} 条</span>
          <span class="spacer"></span>
          <button v-if="panelErrors.diagnostics" class="btn-mini" @click="retryPanel('diagnostics')">重试</button>
        </div>
        <div v-if="panelErrors.diagnostics" class="err-box flat" role="alert">
          该板块加载失败{{ panelErrors.diagnostics ? `：${panelErrors.diagnostics}` : '' }}
        </div>
        <div v-else class="card-body">
          <p v-if="diagnosticsTruncated" class="trunc-note">
            仅显示前 {{ diagnostics.length }} 条，共 {{ diagnosticsTotal }} 条诊断事件。
          </p>
          <div v-if="diagnostics.length" class="diag-list">
            <div v-for="d in diagnostics" :key="d.id" class="diag" :class="d.severity">
              <div class="diag-head">
                <span class="badge" :class="d.severity">{{ SEV_LABEL[d.severity] || d.severity }}</span>
                <span class="diag-rule mono">{{ d.rule_id }}</span>
                <span class="diag-title">{{ d.title }}</span>
                <span class="spacer"></span>
                <span class="badge" :class="d.evidence_level === 'confirmed' ? 'ok' : (d.evidence_level === 'suspected' ? 'warning' : 'unknown')">
                  {{ { confirmed: '已确认', suspected: '疑似', insufficient: '证据不足' }[d.evidence_level] }}
                </span>
              </div>
              <div class="diag-desc">{{ d.description }}</div>
              <div v-if="d.possible_causes?.length" class="diag-block">
                <div class="diag-label">可能原因</div>
                <ul><li v-for="(c, i) in d.possible_causes" :key="i">{{ c }}</li></ul>
              </div>
              <div v-if="d.recommendations?.length" class="diag-block">
                <div class="diag-label">建议排查</div>
                <ul><li v-for="(c, i) in d.recommendations" :key="i">{{ c }}</li></ul>
              </div>
              <div v-if="d.related_packet_ids?.length" class="diag-block">
                <div class="diag-label">关联报文</div>
                <div class="row" style="gap:6px;flex-wrap:wrap">
                  <a v-for="p in d.related_packet_ids.slice(0, 10)" :key="p"
                     class="pkt-link mono" @click="gotoPacket(p)">#{{ p }}</a>
                </div>
              </div>
            </div>
          </div>
          <div v-else class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="check" /></div>
            <p class="state-title">未发现异常</p>
            <p class="state-detail">规则引擎未在该会话中检测到问题。</p>
            <div class="state-actions">
              <router-link :to="{ name: 'diagnostics', query: { task: session.task_id } }" class="btn sm">查看全部诊断</router-link>
            </div>
          </div>
        </div>
      </div>

    </template>

    <div v-else-if="loading" class="loading-state" role="status">
      <div class="state-illustration" aria-hidden="true"><span class="spin"></span></div>
      <p class="state-title">加载中…</p>
    </div>
  </div>
</template>

<style scoped>
/* 内容区卡片化：1px 线框、12px 圆角、面板阴影；数字等宽。 */
.card { border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--panel-shadow); }
.kpi { border-radius: 12px; }
.num, .mono, .mono-sm, .kpi-mono, .event-time, .count-badge { font-variant-numeric: tabular-nums; }
.tbl tbody td { padding-top: 11px; padding-bottom: 11px; }

/* 状态样式由 theme.css 全局定义；嵌在卡片内的空态用 .bare 变体去框线。 */

.event-timeline { list-style: none; padding: 8px 18px 16px; }
.event-timeline li { display: grid; grid-template-columns: 76px 10px minmax(0,1fr) auto; gap: 12px; align-items: baseline; padding: 10px 0; border-bottom: 1px solid var(--line); }
.event-timeline li:last-child { border-bottom: 0; }
.event-time { color: var(--text-3); font-size: 12px; }
.event-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--flow); }
.event-dot.warning { background: var(--warning); }
.event-dot.critical { background: var(--critical); }
.event-content { min-width: 0; overflow-wrap: anywhere; }
.event-content p { color: var(--text-2); font-size: 12px; }
@media (max-width: 600px) { .event-timeline li { grid-template-columns: 62px 8px minmax(0,1fr); gap: 8px; } .event-timeline button { grid-column: 3; justify-self: start; } }
.sep { color: var(--text-4); margin: 0 5px; }


.kpi-mono {
  font-family: var(--font-mono); font-size: 13px;
  color: var(--text); margin-top: 3px; word-break: break-all;
}

.param-grid, .msg-grid, .sdp-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 10px 22px;
}
.msg-grid > div, .sdp-grid > div {
  display: flex; gap: 10px; font-size: 12.5px; align-items: baseline;
}
.msg-grid span, .sdp-grid span {
  color: var(--text-3); width: 84px; flex: none; font-size: 12px;
}
.msg-grid b, .sdp-grid b { color: var(--text-2); font-weight: 500; }

/* 协商参数：像仪表铭牌一样成列，而不是一串漂浮的标签 */
.param-grid {
  grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
  gap: 0 26px;
  border-top: 1px solid var(--line);
}
.param {
  display: flex; flex-direction: column; gap: 3px;
  padding: 10px 0;
  border-bottom: 1px solid var(--line);
}
.param span { color: var(--text-4); width: auto; font-size: 11.5px; }
.param b { color: var(--text); font-weight: 500; font-size: 13px; font-family: var(--font-mono); }

.ssrc-warn {
  margin-top: 12px; padding: 9px 12px;
  background: var(--warning-bg); border-left: 2px solid var(--warning);
  border-radius: var(--radius-sm); font-size: 12px; color: var(--warning);
}

.count-badge {
  font-size: 12px; padding: 1px 7px; border-radius: 99px;
  background: var(--surface-3); color: var(--text-3);
}

.trunc-note {
  font-size: 12px; color: var(--text-3); line-height: 1.6; margin: 0 0 10px;
}

.mini-select, .mini-input {
  height: 26px; padding: 0 8px;
  background: var(--surface-2); border: 1px solid var(--line);
  border-radius: var(--radius-sm); color: var(--text-2);
  font-size: 12px; font-family: inherit;
}
.mini-input { width: 130px; }
.mini-select:focus, .mini-input:focus { outline: none; border-color: var(--accent); }


.timeline-body { padding: 0; }

/* R3-P1-09：分页截断提示（中性小字，不抢错误态样式）。 */
.note-inline { font-size: 12px; color: var(--text-3); padding: 10px 18px 0; }
.tl-scroll { max-height: 420px; overflow: auto; }
.tl-svg { width: 100%; display: block; }

.chart-md { height: 240px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
@media (max-width: 1280px) { .grid-2 { grid-template-columns: 1fr; } }

.diag-list { display: flex; flex-direction: column; gap: 12px; }
.diag {
  background: transparent; border-radius: 12px;
  padding: 12px 12px 12px 13px; border-left: 2px solid var(--text-4);
  border-top: 1px solid var(--line);
}
.diag:last-child { border-bottom: 1px solid var(--line); }
.diag.critical { border-left-color: var(--critical); }
.diag.warning { border-left-color: var(--warning); }
.diag.info { border-left-color: var(--info); }
.diag.unknown { border-left-color: var(--text-4); }

.diag-head { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.diag-rule { font-size: 12px; color: var(--text-3); }
.diag-title { font-size: 13px; font-weight: 600; }
.diag-desc { font-size: 12.5px; color: var(--text-2); margin-top: 7px; line-height: 1.7; }
.diag-block { margin-top: 9px; }
.diag-label {
  font-size: 11.5px; color: var(--text-4); margin-bottom: 4px;
}
.diag-block ul { margin-left: 18px; font-size: 12.5px; color: var(--text-2); line-height: 1.8; }

.pkt-link {
  font-family: var(--font-mono); font-size: 11.5px; padding: 1px 4px;
  color: var(--text-2); cursor: pointer;
  border-bottom: 1px solid var(--line-2);
}
.pkt-link:hover { color: var(--text); border-bottom-color: currentColor; }

.sdp-block, .body-block { margin-top: 14px; }
.body-pre {
  background: var(--bg); border: 1px solid var(--border);
  border-radius: var(--radius-sm); padding: 10px 12px;
  font-family: var(--font-mono); font-size: 12px;
  color: var(--text-2); max-height: 260px; overflow: auto;
  white-space: pre-wrap; word-break: break-all; line-height: 1.65;
}

 .sdp-block { background:var(--surface-2); border:1px solid var(--line); border-radius:var(--radius); padding:var(--space-3); }
.sdp-grid b { overflow-wrap:anywhere; }
</style>

<style scoped>
.investigation-summary {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 230px;
  gap: 24px;
  align-items: center;
  padding: 20px 0;
  margin-bottom: 20px;
  border-block: 1px solid var(--line);
}
.investigation-summary h2 { margin: 4px 0; font-size: clamp(22px, 2.5vw, 32px); }
.investigation-summary p { margin: 6px 0; }
.session-picker { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 14px; }
.session-picker select { max-width: 100%; color: inherit; background: var(--surface); border: 1px solid var(--line); padding: 6px; }
.investigation-evidence { font-weight: 650; }
.investigation-ai { border-inline-start: 1px solid var(--line); padding-inline-start: 18px; font-size: 13px; }
/* 会话身份与选中帧持续可见（走查第 3 项）：贴在顶栏下随页滚动。 */
.context-bar {
  position: sticky; top: var(--app-header-height); z-index: 40;
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  min-height: 38px; padding: 6px 12px; margin-bottom: 14px;
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  border: 1px solid var(--line); border-radius: var(--radius);
  box-shadow: var(--panel-shadow);
  font-size: 12.5px; color: var(--text-2);
}
.context-bar b { color: var(--text); font-weight: 650; }
.ctx-sep { color: var(--text-4); }
.investigation-export { margin-top: 14px; padding-top: 12px; border-top: 1px dashed var(--line); }
.investigation-export strong { font-size: 12.5px; color: var(--text); }
.investigation-export p { font-size: 12px; color: var(--text-3); line-height: 1.6; }
.export-acts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.investigation-ai-button { background: var(--ds-soft); color: var(--ds-lt); border: 1px solid var(--ds-line); border-radius: 5px; padding: 9px 14px; font: inherit; font-weight: 700; cursor: pointer; }
.investigation-ai-button img { width: 18px; height: 18px; vertical-align: middle; margin-inline-end: 4px; }
.investigation-ai-button:hover { background: color-mix(in srgb, var(--ds-lt) 17%, var(--surface)); }
.investigation-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(265px, 1fr); gap: 16px; margin-bottom: 20px; align-items: start; }
.investigation-trace, .investigation-inspector { min-width: 0; }
.investigation-trace .card-head { flex-wrap: wrap; border-top: 3px solid var(--color-data-primary); }
.investigation-trace .card-head > svg, .investigation-inspector .card-head > svg { color:var(--brand-lt); }
@media (prefers-reduced-motion:no-preference) {
  .investigation-ai-button { transition:background-color var(--dur) var(--ease); }
  .investigation-inspector .card-body { animation:investigation-enter .24s var(--ease-out); }
  @keyframes investigation-enter { from { opacity:.55; transform:translateY(3px); } }
}
.investigation-inspector .msg-grid { grid-template-columns: minmax(0, 1fr); }
.investigation-inspector .sdp-grid { grid-template-columns: minmax(0, 1fr); }
@media (max-width: 900px) {
  .investigation-summary, .investigation-grid { grid-template-columns: minmax(0, 1fr); }
  .investigation-ai { border-inline-start: 0; padding-inline-start: 0; }
}
</style>
