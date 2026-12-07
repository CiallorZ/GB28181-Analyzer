<script setup>
/**
 * 智能洞察：面向单个已完成任务的分析驾驶舱。
 *
 * 与工作台的「瀑布式全量结果」不同，这里只回答三个问题：
 *   结论是什么（verdict hero）→ 各阶段如何得出（结论时间线）→ 下一步做什么（AI 会诊 / 证据页）。
 * 后端 verdict.stages 是新增字段，旧任务可能没有；缺失时由 overview 汇总派生出
 * 只读的「概览数据」阶段，并明确标注其不是规则结论。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { useTaskStore } from '../stores/task'
import { STAGE_STATE } from '../utils/metrics'
import RootCauseChain from '../components/RootCauseChain.vue'
import BusinessConclusions from '../components/BusinessConclusions.vue'
import NatTopology from '../components/NatTopology.vue'
import ExportReportDialog from '../components/ExportReportDialog.vue'
import { cachedLoad, cacheKey, taskRevision } from '../utils/taskCache'
import AiConsultStatusChip from '../components/AiConsultStatusChip.vue'
import AiFocusButton from '../components/AiFocusButton.vue'

const router = useRouter()
const store = useTaskStore()

const task = ref(null)
const overview = ref(null)
const loading = ref(false)
const err = ref('')
const expandedKeys = ref([])
const natTopology = ref(null)
const natError = ref('')
const exportOpen = ref(false)
let loadSeq = 0
// 展开态存 localStorage（按任务），刷新不复位；未存过时默认展开首个异常阶段。
let expandedInitFor = null
function expandedStorageKey(tid) { return `gb28181-insight-expanded:${tid}` }
function readStoredExpanded(tid) {
  try {
    const raw = localStorage.getItem(expandedStorageKey(tid))
    const arr = raw ? JSON.parse(raw) : null
    return Array.isArray(arr) ? arr : null
  } catch { return null }
}
function saveExpanded(tid) {
  try { localStorage.setItem(expandedStorageKey(tid), JSON.stringify(expandedKeys.value)) } catch { /* 忽略存储失败 */ }
}
function defaultExpanded() {
  const abnormal = stages.value.find(s => s.tone === 'critical' || s.tone === 'warning')
  const first = abnormal || stages.value[0]
  return first ? [first.key] : []
}

const taskId = computed(() => store.currentTaskId)
const summary = computed(() => overview.value?.summary || store.task?.summary || {})
const stale = (seq, tid) => seq !== loadSeq || tid !== store.currentTaskId

async function loadAll() {
  const tid = store.currentTaskId
  if (!tid) {
    task.value = null
    overview.value = null
    loading.value = false
    return
  }
  const seq = ++loadSeq
  loading.value = true
  err.value = ''
  try {
    const current = await store.loadTask(tid)
    if (stale(seq, tid)) return
    task.value = current
    if (current.status !== 'completed') return
    // 与工作台共用「任务 ID + 版本号」缓存，切换页面不重复取 overview。
    const rev = taskRevision(current)
    const [ov, topo] = await Promise.all([
      cachedLoad(cacheKey(tid, rev, 'overview'), () => api.overview(tid)),
      cachedLoad(cacheKey(tid, rev, 'nat-topology'),
        () => api.natTopology(tid)).catch(() => null)
    ])
    if (stale(seq, tid)) return
    overview.value = ov
    natTopology.value = topo
    natError.value = topo ? '' : '拓扑摘要读取失败，不影响其他结论'
  } catch (error) {
    if (!stale(seq, tid)) err.value = error.message || '读取分析结果失败'
  } finally {
    if (!stale(seq, tid)) loading.value = false
  }
}

watch(taskId, () => {
  task.value = null
  overview.value = null
  natTopology.value = null
  natError.value = ''
  expandedKeys.value = []
  expandedInitFor = null
  err.value = ''
  loadAll()
}, { immediate: true })

/* ---------------- 结论 ---------------- */
const VD_STATUS = {
  blocked: { label: '存在阻断问题', icon: 'warning' },
  attention: { label: '需关注', icon: 'warning' },
  observation: { label: '待观察', icon: 'info' },
  healthy: { label: '已确认正常', icon: 'check' }
}
const CONFIDENCE = { confirmed: '已确认', suspected: '疑似', insufficient: '证据不足' }
const verdict = computed(() => {
  const v = summary.value.verdict
  return v && typeof v === 'object' && v.status && v.headline ? v : null
})
// 未知状态一律按「待观察」呈现，避免把没见过的状态染成正常绿。
const verdictStatusKey = computed(() => verdict.value && VD_STATUS[verdict.value.status]
  ? verdict.value.status : 'observation')
const verdictStatus = computed(() => VD_STATUS[verdictStatusKey.value])
const confidenceLabel = computed(() => CONFIDENCE[verdict.value?.confidence] || '')
const confidenceTone = computed(() => ({
  confirmed: 'ok', suspected: 'warning', insufficient: 'info'
}[verdict.value?.confidence] || 'info'))
const actions = computed(() => Array.isArray(verdict.value?.actions)
  ? verdict.value.actions.filter(a => typeof a === 'string' && a.trim()).slice(0, 4)
  : [])
const leadRules = computed(() => Array.isArray(verdict.value?.lead_rule_ids)
  ? verdict.value.lead_rule_ids.filter(v => v != null).map(String).slice(0, 5)
  : [])
// F-08：截断不是静默的——超限时在列表末尾补「还有 N 条」并链到对应页。
// 总数按与 slice 同口径过滤后计数，避免空字符串/空值把 N 算大。
const actionsTotal = computed(() => Array.isArray(verdict.value?.actions)
  ? verdict.value.actions.filter(a => typeof a === 'string' && a.trim()).length
  : 0)
const actionsOverflow = computed(() => Math.max(0, actionsTotal.value - actions.value.length))
const leadRulesTotal = computed(() => Array.isArray(verdict.value?.lead_rule_ids)
  ? verdict.value.lead_rule_ids.filter(v => v != null).length
  : 0)
const leadRulesOverflow = computed(() => Math.max(0, leadRulesTotal.value - leadRules.value.length))
// 业务结论：后端 verdict.business_conclusions 的附加字段；旧任务没有时
// 整块不显示，不影响其他结论。
const businessConclusions = computed(() => Array.isArray(verdict.value?.business_conclusions)
  ? verdict.value.business_conclusions.filter(
      (c) => c && typeof c.summary === 'string' && c.summary.trim())
  : [])

/* ---------------- 根因链 ---------------- */
// 后端新增的 summary.root_cause 是附加字段；缺失时整块不显示，不影响其他结论。
const rootCause = computed(() => {
  const r = summary.value.root_cause
  return r && typeof r === 'object' && r.failure_stage && r.label ? r : null
})
const rootCauseTone = computed(() => ({
  confirmed: 'critical', suspected: 'warning', insufficient: 'info'
}[rootCause.value?.confidence] || 'info'))
/* 先查一行：根因链的下一步优先，否则取首条行动建议；都没有时不渲染。 */
const nextCheck = computed(() => rootCause.value?.next_check
  || actions.value[0] || '')

/* ---------------- 阶段时间线 ---------------- */
const STAGE_LABEL = {
  signal: '信令会话', negotiation: '媒体协商', media: '媒体传输',
  codec: '编码解析', capture: '抓包覆盖'
}
const STAGE_ICON = {
  signal: 'signal', negotiation: 'wave', media: 'wave',
  codec: 'codec', capture: 'file'
}
const STAGE_ROUTE = {
  signal: 'sip', negotiation: 'sip', media: 'media',
  codec: 'media', capture: 'packets'
}
// 阶段状态的语义统一来自 utils/metrics，与工作台的链路判定共用同一份。
const STAGE_STATUS = Object.fromEntries(
  Object.entries(STAGE_STATE).map(([key, v]) => [key, { tone: v.tone, label: v.label }])
)

function normalizeStage(raw, index) {
  if (!raw || typeof raw !== 'object') return null
  const key = typeof raw.key === 'string' && raw.key ? raw.key : `stage-${index + 1}`
  const status = String(raw.status || '').toLowerCase()
  const mapped = STAGE_STATUS[status]
  return {
    key,
    label: typeof raw.label === 'string' && raw.label ? raw.label : (STAGE_LABEL[key] || `阶段 ${index + 1}`),
    summary: typeof raw.summary === 'string' ? raw.summary : '',
    hint: typeof raw.evidence_hint === 'string' ? raw.evidence_hint : '',
    rules: Array.isArray(raw.rule_ids)
      ? raw.rule_ids.filter(v => v != null).map(String).slice(0, 6) : [],
    tone: mapped?.tone || 'info',
    statusLabel: mapped?.label || (status ? String(raw.status) : '已记录'),
    icon: STAGE_ICON[key] || 'info',
    derived: false
  }
}

// 旧任务没有 verdict.stages：用真实汇总数字派生各阶段概览，不编造规则结论。
function deriveStages(s) {
  const d = s.diagnostics || {}
  const num = v => Number(v) || 0
  const hasSignal = s.session_count != null
  const rows = [
    {
      key: 'signal',
      summary: hasSignal
        ? `识别 ${num(s.session_count)} 个 SIP 会话，信令成功 ${num(s.signal_success)} 个` +
          (s.signal_success_rate != null ? `（成功率 ${num(s.signal_success_rate).toFixed(1)}%）` : '')
        : '任务汇总未提供信令统计'
    },
    {
      key: 'negotiation',
      summary: hasSignal
        ? `基于 ${num(s.session_count)} 个会话的 SDP 协商记录，详细过程请查看 SIP 证据页`
        : '未捕获 SIP 协商过程，请查看 SIP 证据页'
    },
    {
      key: 'media',
      summary: `发现 ${num(s.total_streams)} 条 RTP 流，${num(s.sessions_with_media)} 个会话收到媒体`
    },
    {
      key: 'codec',
      summary: num(s.total_streams)
        ? `已解析 ${num(s.total_streams)} 条流的编码信息，格式与分辨率请查看媒体分析`
        : '本任务未捕获可解析的媒体编码'
    },
    {
      key: 'capture',
      summary: `共 ${num(s.packet_count).toLocaleString()} 个报文，${num(s.capture_warnings)} 项抓包提示；` +
        `${num(d.critical)} 严重 · ${num(d.warning)} 警告`
    }
  ]
  return rows.map(row => ({
    ...row,
    label: STAGE_LABEL[row.key],
    icon: STAGE_ICON[row.key],
    tone: 'info',
    statusLabel: '概览数据',
    rules: [],
    hint: '该阶段信息由任务汇总推导，不是规则引擎结论。打开「查看证据」可核对原始分析结果。',
    derived: true
  }))
}

const stages = computed(() => {
  const raw = verdict.value?.stages
  if (Array.isArray(raw) && raw.length) {
    const normalized = raw.slice(0, 5).map(normalizeStage).filter(Boolean)
    if (normalized.length) return normalized
  }
  return deriveStages(summary.value)
})
const stagesFromVerdict = computed(() => stages.value.some(s => !s.derived))
// F-08：规则结论阶段超 5 个时，速览与分阶段结论只显示前 5 个，余数见完整报告
// （导出报告的阶段上限是 20 条，见 backend report.py 的 caps）。
const stagesTotal = computed(() => stagesFromVerdict.value && Array.isArray(verdict.value?.stages)
  ? verdict.value.stages.length
  : stages.value.length)
const stagesOverflow = computed(() => Math.max(0, stagesTotal.value - stages.value.length))

// 阶段就绪后初始化展开态：有保存的展开态用保存的，否则默认展开首个异常阶段。
watch(stages, () => {
  const tid = store.currentTaskId
  if (!tid || !stages.value.length || expandedInitFor === tid) return
  expandedInitFor = tid
  const stored = readStoredExpanded(tid)
  expandedKeys.value = stored !== null
    ? stored.filter(k => stages.value.some(s => s.key === k))
    : defaultExpanded()
})

function isOpen(key) { return expandedKeys.value.includes(key) }
function toggleStage(key) {
  expandedKeys.value = isOpen(key)
    ? expandedKeys.value.filter(k => k !== key)
    : [...expandedKeys.value, key]
  if (store.currentTaskId) saveExpanded(store.currentTaskId)
}
/* 速览条点某阶段：展开该阶段并滚动到它的完整结论处。 */
async function focusStage(key) {
  if (!isOpen(key)) toggleStage(key)
  await nextTick()
  document.getElementById(`ins-stage-${key}`)?.scrollIntoView({
    block: 'start',
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
  })
}
function evidenceTarget(stage) {
  return { name: STAGE_ROUTE[stage.key] || 'diagnostics', query: { task: store.currentTaskId } }
}

/* ---------------- 证据入口 ---------------- */
const diags = computed(() => summary.value.diagnostics || {})
const diagTotal = computed(() => ['critical', 'warning', 'info', 'unknown']
  .reduce((n, k) => n + (Number(diags.value[k]) || 0), 0))
const diagTone = computed(() => num(diags.value.critical) ? 'critical'
  : num(diags.value.warning) ? 'warning' : 'ok')

function num(v) { return Number(v) || 0 }
function count(v) { return num(v).toLocaleString() }

const shortcuts = computed(() => [
  {
    key: 'diagnostics', name: 'diagnostics', icon: 'warning', label: '诊断结论',
    value: count(diagTotal.value),
    sub: `${num(diags.value.critical)} 严重 · ${num(diags.value.warning)} 警告`,
    tone: diagTone.value
  },
  {
    key: 'sip', name: 'sip', icon: 'signal', label: 'SIP 信令',
    value: count(summary.value.session_count), sub: '点播会话', tone: ''
  },
  {
    key: 'media', name: 'media', icon: 'wave', label: '媒体分析',
    value: count(summary.value.total_streams), sub: 'RTP 流', tone: ''
  },
  {
    key: 'packets', name: 'packets', icon: 'file', label: '原始报文',
    value: count(summary.value.packet_count), sub: '抓包报文', tone: ''
  }
])

const TASK_STATUS = {
  pending: ['待分析', 'unknown'], analyzing: ['分析中', 'brand'],
  completed: ['已完成', 'ok'], failed: ['失败', 'critical'],
  cancelled: ['已取消', 'unknown']
}
const taskStatus = computed(() => TASK_STATUS[task.value?.status] || ['状态未知', 'unknown'])

function goWorkbench() { router.push({ name: 'task', params: { id: store.currentTaskId } }) }
function goTasks() { router.push({ name: 'tasks' }) }
function goHome() { router.push({ name: 'workbench' }) }
function goDiagnostics() {
  router.push({ name: 'diagnostics', query: { task: store.currentTaskId } })
}
function consult() { store.openAiPanel('general') }
</script>

<template>
  <div class="page insight-page">
    <!-- 未选择任务 -->
    <section v-if="!taskId" class="ins-placeholder" aria-labelledby="ins-no-task-title">
      <span class="ins-placeholder-icon"><AppIcon name="file" /></span>
      <h1 id="ins-no-task-title">尚未选择分析任务</h1>
      <p>智能洞察基于已完成任务的结构化结论生成。请先上传抓包文件，或从历史任务中选择一个任务。</p>
      <div class="ins-placeholder-actions">
        <button class="btn" @click="goHome">返回工作台</button>
        <button class="btn ghost" @click="goTasks">历史任务</button>
      </div>
    </section>

    <template v-else>
      <!-- 首次加载骨架 -->
      <div v-if="loading && !task" class="ins-skeleton" role="status" aria-label="正在加载智能洞察">
        <div class="ins-sk-head">
          <div class="ins-sk-block ins-sk-line lg"></div>
          <div class="ins-sk-block ins-sk-line sm"></div>
        </div>
        <div class="ins-sk-block ins-sk-hero"></div>
        <div class="ins-sk-block ins-sk-line md"></div>
        <div class="ins-sk-stages">
          <div v-for="n in 4" :key="n" class="ins-sk-block ins-sk-stage"></div>
        </div>
        <p class="ins-skeleton-note">正在读取任务结论…</p>
      </div>

      <!-- 读取失败 -->
      <section v-else-if="err && !task" class="ins-placeholder" role="alert">
        <span class="ins-placeholder-icon"><AppIcon name="warning" /></span>
        <h1>无法读取智能洞察</h1>
        <p>{{ err }}</p>
        <div class="ins-placeholder-actions">
          <button class="btn" @click="loadAll">重试</button>
          <button class="btn ghost" @click="goTasks">历史任务</button>
        </div>
      </section>

      <template v-else-if="task">
        <!-- 任务上下文 -->
        <header class="ins-header">
          <div class="ins-header-main">
            <div class="ins-eyebrow"><AppIcon name="codec" /> 智能洞察 · 任务结论</div>
            <h1 class="ins-title truncate" :title="task.file?.filename || task.name">
              {{ task.file?.filename || task.name || `任务 #${taskId}` }}
            </h1>
            <div class="ins-meta">
              <span class="mono-sm">任务 #{{ taskId }}</span>
              <span class="badge" :class="taskStatus[1]">{{ taskStatus[0] }}</span>
              <span v-if="task.file?.duration != null" class="mono-sm ins-duration">
                {{ num(task.file.duration).toFixed(1) }}s 抓包
              </span>
            </div>
          </div>
          <div class="ins-head-actions">
            <button class="btn" @click="exportOpen = true"><AppIcon name="file" /> 导出报告</button>
            <button class="btn ins-back" @click="goWorkbench"><AppIcon name="back" /> 返回工作台</button>
          </div>
        </header>

        <!-- 未完成任务 -->
        <section v-if="task.status !== 'completed'" class="ins-placeholder">
          <span class="ins-placeholder-icon"><AppIcon name="info" /></span>
          <h1>分析尚未完成</h1>
          <p>任务当前处于「{{ taskStatus[0] }}」状态。结构化结论在分析完成后生成，请稍后返回。</p>
          <div class="ins-placeholder-actions">
            <button class="btn" @click="goWorkbench">返回工作台</button>
            <button class="btn ghost" @click="loadAll">重新读取</button>
          </div>
        </section>

        <template v-else>
          <div v-if="err" class="err-box flat" role="alert">
            {{ err }} <button class="btn sm" @click="loadAll">重试</button>
          </div>

          <!-- 主结论面：结论 + 置信度 + 行动建议 + 根因链 + 5 阶段速览，
               同属首屏第一视觉单元（F1：洞察页是唯一主结论面）。 -->
          <div class="ins-verdict-unit">
          <!-- 主结论 -->
          <section v-if="verdict" class="vd-card ins-hero vd-hero" :class="'vd-' + verdictStatusKey"
                   aria-labelledby="ins-verdict-title">
            <div class="vd-card-main">
              <span class="vd-status" :class="'vd-' + verdictStatusKey" role="status"
                    :aria-label="`结论状态：${verdictStatus.label}`">
                <AppIcon :name="verdictStatus.icon" />{{ verdictStatus.label }}
              </span>
              <h2 id="ins-verdict-title" class="vd-headline">{{ verdict.headline }}</h2>
              <p class="vd-meta">
                结论置信度 · {{ confidenceLabel || '未标注' }}
                <template v-if="leadRules.length"> · 主导规则 {{ leadRules.join(' / ') }}</template>
                <template v-if="leadRulesOverflow"> · 还有 {{ leadRulesOverflow }} 条主导规则，见<router-link :to="{ name: 'diagnostics', query: { task: taskId } }">诊断页</router-link></template>
              </p>
              <p v-if="nextCheck" class="vd-next">
                <strong>先查</strong><span>{{ nextCheck }}</span>
              </p>
              <ol v-if="actions.length" class="vd-actions">
                <li v-for="(action, i) in actions" :key="i" :data-n="i + 1">{{ action }}</li>
              </ol>
              <p v-if="actionsOverflow" class="vd-more">
                还有 {{ actionsOverflow }} 条行动建议，见<router-link :to="{ name: 'diagnostics', query: { task: taskId } }">诊断页</router-link>
              </p>
            </div>
            <div class="vd-card-side">
              <span class="ins-confidence-label">结论置信度</span>
              <span class="ins-confidence" :class="confidenceTone">{{ confidenceLabel || '未标注' }}</span>
              <AiConsultStatusChip :status="store.aiConsultStatus" />
              <button class="btn sm" @click="goDiagnostics">
                查看诊断 <AppIcon name="forward" />
              </button>
              <AiFocusButton focus="general" />
            </div>
          </section>

          <!-- 老任务：无结构化结论时的空状态 -->
          <section v-else class="vd-card ins-hero vd-hero vd-observation ins-verdict-empty"
                   aria-labelledby="ins-verdict-empty-title">
            <div class="vd-card-main">
              <span class="vd-status vd-observation"><AppIcon name="info" />结论未生成</span>
              <h2 id="ins-verdict-empty-title" class="vd-headline">该任务暂无结构化结论</h2>
              <p class="vd-meta">
                旧版本任务可能没有可供会诊引用的结论数据。分阶段概览与证据页仍可正常使用。
              </p>
              <div class="ins-empty-actions">
                <button class="btn" @click="goWorkbench">返回工作台</button>
                <button class="btn ghost" @click="goTasks">历史任务</button>
              </div>
            </div>
          </section>

          <!-- 业务结论：报文内容解析结果，紧跟 verdict hero，放在首屏第一单元内 -->
          <BusinessConclusions v-if="businessConclusions.length"
                               :conclusions="businessConclusions" />

          <!-- 根因链：最可能的失败环节，来自本地规则推理 -->
          <section v-if="rootCause" class="ins-root-cause"
                   :class="'ins-rc-' + rootCauseTone" aria-labelledby="ins-rc-title">
            <div class="ins-section-head">
              <div class="ins-section-heading">
                <h2 id="ins-rc-title" class="ins-section-title">根因链</h2>
                <p class="ins-section-sub">按抓包范围 → 信令 → 协商 → 媒体 → 编码逐层定位 · 本地规则推导</p>
              </div>
              <span class="ins-rc-stage">{{ rootCause.label }}</span>
            </div>
            <RootCauseChain class="ins-rc" :chain="rootCause.chain"
              :next-check="rootCause.next_check || ''" />
          </section>

          <!-- 5 阶段结论速览：点任一阶段展开下方完整结论 -->
          <div class="ins-stage-strip" role="list" aria-label="5 阶段结论速览">
            <button v-for="(stage, i) in stages" :key="stage.key" type="button" role="listitem"
                    class="ins-strip-chip" :class="`tone-${stage.tone}`"
                    :aria-label="`${stage.label}：${stage.statusLabel}，点击查看完整结论`"
                    @click="focusStage(stage.key)">
              <span class="ins-strip-num" aria-hidden="true">{{ i + 1 }}</span>
              <span class="ins-strip-label">{{ stage.label }}</span>
              <span class="ins-strip-status">{{ stage.statusLabel }}</span>
            </button>
          </div>
          </div>

          <!-- NAT / SDP 声明地址与实际 RTP 流向 -->
          <section v-if="natTopology?.sessions?.length" class="ins-section nat-section"
                   aria-labelledby="ins-nat-title">
            <div class="ins-section-head">
              <div class="ins-section-heading">
                <h2 id="ins-nat-title" class="ins-section-title">地址拓扑</h2>
                <p class="ins-section-sub">SDP 声明（虚线） vs 抓包实际（实线） · 只使用已解析证据</p>
              </div>
              <span class="ins-section-count">{{ natTopology.sessions.length }} 个会话</span>
            </div>
            <NatTopology :sessions="natTopology.sessions" />
          </section>
          <p v-else-if="natError" class="ins-nat-error">{{ natError }}</p>

          <!-- 分阶段结论 -->
          <section class="ins-section" aria-labelledby="ins-timeline-title">
            <div class="ins-section-head">
              <div class="ins-section-heading">
                <h2 id="ins-timeline-title" class="ins-section-title">分阶段结论</h2>
                <p class="ins-section-sub">
                  {{ stagesFromVerdict ? '来自任务结论' : '由任务汇总推导 · 非规则结论' }} ·
                  点击任一步骤查看依据
                </p>
              </div>
              <span class="ins-section-count">{{ stages.length }} / {{ stagesTotal }}</span>
            </div>

            <p v-if="stagesOverflow" class="ins-stages-more">
              还有 {{ stagesOverflow }} 个阶段未在此列出，见<button type="button" class="linklike" @click="exportOpen = true">完整报告</button>
            </p>

            <div class="ins-stages">
              <article v-for="(stage, i) in stages" :key="stage.key"
                       :id="`ins-stage-${stage.key}`" style="scroll-margin-top: 72px"
                       class="ins-stage" :class="[`tone-${stage.tone}`, { open: isOpen(stage.key) }]"
                       :style="{ animationDelay: `${i * 40}ms` }">
                <div class="ins-stage-row">
                  <button type="button" class="ins-stage-toggle" :aria-expanded="isOpen(stage.key)"
                          @click="toggleStage(stage.key)">
                    <span class="ins-stage-rail">
                      <span class="ins-stage-dot"><AppIcon :name="stage.icon" /></span>
                    </span>
                    <span class="ins-stage-main">
                      <span class="ins-stage-titleline">
                        <strong class="ins-stage-label">{{ stage.label }}</strong>
                        <span class="ins-stage-status">{{ stage.statusLabel }}</span>
                        <span v-if="stage.derived" class="ins-derived">推导</span>
                      </span>
                      <span class="ins-stage-summary">{{ stage.summary || '暂无阶段摘要' }}</span>
                      <span v-if="stage.rules.length" class="ins-rules">
                        <span v-for="rule in stage.rules" :key="rule" class="ins-rule mono">{{ rule }}</span>
                      </span>
                    </span>
                    <AppIcon name="down" class="ins-stage-chev" />
                  </button>
                  <router-link class="ins-evidence-link" :to="evidenceTarget(stage)"
                               :aria-label="`查看${stage.label}的证据`">
                    查看证据 <AppIcon name="forward" />
                  </router-link>
                </div>
                <div class="ins-stage-expand" :aria-hidden="!isOpen(stage.key)">
                  <div class="ins-stage-expand-inner">
                    <p class="ins-hint-body">
                      <span class="ins-hint-label">依据提示</span>
                      {{ stage.hint || '该阶段未提供额外依据说明，请打开证据页查看原始分析结果。' }}
                    </p>
                  </div>
                </div>
              </article>
            </div>
          </section>

          <!-- AI 会诊 -->
          <section class="ins-ai" aria-labelledby="ins-ai-title">
            <span class="ins-ai-icon"><img src="/brand/deepseek.svg" alt="" width="22" height="22" /></span>
            <div class="ins-ai-copy">
              <h2 id="ins-ai-title">让 AI 基于以上结论做二次研判</h2>
              <p>将结论、分阶段依据与关键规则交给 DeepSeek 交叉验证，生成可执行的排障建议。</p>
            </div>
            <button class="btn ds" @click="consult">
              <img src="/brand/deepseek.svg" alt="" width="16" height="16" /> 发起 AI 会诊
              <AppIcon name="forward" />
            </button>
          </section>

          <!-- 证据快捷入口 -->
          <section class="ins-section" aria-labelledby="ins-shortcuts-title">
            <div class="ins-section-head">
              <div class="ins-section-heading">
                <h2 id="ins-shortcuts-title" class="ins-section-title">证据入口</h2>
                <p class="ins-section-sub">按分析层级快速定位原始数据</p>
              </div>
            </div>
            <div class="ins-shortcuts">
              <router-link v-for="item in shortcuts" :key="item.key" class="ins-shortcut"
                           :class="item.tone ? `tone-${item.tone}` : ''"
                           :to="{ name: item.name, query: { task: taskId } }">
                <span class="ins-shortcut-top">
                  <span class="ins-shortcut-icon"><AppIcon :name="item.icon" /></span>
                  <AppIcon name="forward" class="ins-shortcut-arrow" />
                </span>
                <span class="ins-shortcut-label">{{ item.label }}</span>
                <span class="ins-shortcut-value">{{ item.value }}</span>
                <span class="ins-shortcut-sub">{{ item.sub }}</span>
              </router-link>
            </div>
          </section>
        </template>
      </template>
    </template>

    <ExportReportDialog :open="exportOpen" :task-id="taskId"
                        @update:open="exportOpen = $event" />
  </div>
</template>

<style scoped src="../styles/verdict.css"></style>
<style scoped>
/* 智能洞察页面：布局、时间线、骨架与动效。
   颜色全部来自既有的语义令牌，不引入任何硬编码色值。 */

.insight-page {
  max-width: 1060px;
  margin-inline: auto;
  padding-block: var(--space-4) var(--space-8);
}

/* ---------- 主结论面：首屏第一视觉单元 ----------
   结论 hero + 根因链 + 5 阶段速览收进同一单元，进页面 3 秒内能读出
   “哪坏了、该查哪”。单元内各块只做结论出现时的轻淡入（见 verdict.css
   的 vd-in / vd-item-in，160–220ms ease-out），reduced-motion 下全关。 */
.ins-verdict-unit {
  display: grid;
  gap: var(--space-4);
  margin-bottom: var(--space-7, 40px);
  padding: var(--space-5);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  box-shadow: var(--panel-shadow);
}
.ins-verdict-unit .ins-hero { margin: 0; }
.ins-verdict-unit .ins-root-cause { margin: 0; }

/* 5 阶段结论速览：5 枚状态 chip，点任一枚展开下方完整结论。 */
.ins-stage-strip {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--space-2);
}
.ins-strip-chip {
  --strip-tone: var(--info);
  --strip-soft: var(--info-soft);
  display: flex; align-items: center; gap: 6px;
  min-height: 28px;
  padding: 6px 10px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  color: inherit; font: inherit; text-align: left;
  cursor: pointer;
  transition: border-color var(--dur) var(--ease), box-shadow var(--dur) var(--ease);
}
.ins-strip-chip.tone-ok { --strip-tone: var(--ok); --strip-soft: var(--ok-soft); }
.ins-strip-chip.tone-warning { --strip-tone: var(--warning); --strip-soft: var(--warning-soft); }
.ins-strip-chip.tone-critical { --strip-tone: var(--critical); --strip-soft: var(--critical-soft); }
.ins-strip-chip:hover {
  border-color: color-mix(in srgb, var(--strip-tone) 40%, var(--line));
  box-shadow: var(--shadow-lift);
}
.ins-strip-chip:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.ins-strip-num {
  display: grid; place-items: center; flex: none;
  width: 18px; height: 18px; border-radius: 50%;
  font: 600 11px/1 var(--font-data);
  color: var(--strip-tone); background: var(--strip-soft);
  border: 1px solid color-mix(in srgb, var(--strip-tone) 28%, transparent);
}
.ins-strip-label {
  flex: 1; min-width: 0;
  font-size: var(--fs-sm); font-weight: 600; color: var(--text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ins-strip-status {
  flex: none;
  font-size: var(--fs-xs); font-weight: 600; color: var(--strip-tone);
}

/* ---------- 任务上下文 ---------- */
.ins-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  padding-bottom: var(--space-5);
  margin-bottom: var(--space-5);
  border-bottom: 1px solid var(--line);
  animation: ins-rise var(--dur-lg) var(--ease-out) backwards;
}
.ins-header-main { min-width: 0; }
.ins-eyebrow {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--color-data-primary);
  letter-spacing: .06em;
}
.ins-eyebrow .app-icon { width: 13px; height: 13px; }
.ins-title {
  font-size: clamp(20px, 2.2vw, 28px);
  font-weight: 700;
  letter-spacing: -.03em;
  line-height: 1.2;
  margin-top: var(--space-2);
}
.ins-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
  color: var(--text-3);
}
.ins-duration::before { content: '·'; margin-right: var(--space-2); color: var(--text-4); }
.ins-back { flex: none; }
.ins-head-actions { display: flex; flex-wrap: wrap; gap: 8px; flex: none; }

/* ---------- 主结论 ---------- */
.ins-hero {
  margin: 0 0 var(--space-6);
  padding: var(--space-5) var(--space-6);
  gap: var(--space-4) var(--space-6);
  animation-delay: 60ms;
}
.ins-hero .vd-headline {
  font-size: clamp(20px, 2.4vw, 29px);
  font-weight: 700;
  letter-spacing: -.025em;
}
.ins-hero .vd-meta { margin-top: var(--space-2); }
.ins-hero .vd-actions { margin-top: var(--space-4); max-width: 76ch; }
.ins-hero .vd-actions li { padding-block: 2px; }
.ins-confidence-label {
  font-size: var(--fs-xs);
  color: var(--text-4);
  letter-spacing: .04em;
}
.ins-confidence { font-size: 14px; font-weight: 650; color: var(--text-2); }
.ins-confidence.ok { color: var(--ok); }
.ins-confidence.warning { color: var(--warning); }
.ins-confidence.info { color: var(--info); }
.ins-empty-actions { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-4); }

/* ---------- 分区标题 ---------- */
.ins-section { margin-bottom: var(--space-6); animation: ins-rise var(--dur-lg) var(--ease-out) backwards; }
.ins-section:nth-of-type(2) { animation-delay: 90ms; }
.ins-section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}
.ins-section-title { font-size: 16px; font-weight: 650; letter-spacing: -.015em; }
.ins-section-sub { font-size: var(--fs-xs); color: var(--text-4); margin-top: 3px; }
.ins-section-count {
  font-family: var(--font-data);
  font-size: var(--fs-xs);
  color: var(--text-4);
  font-variant-numeric: tabular-nums;
}

/* F-08：阶段截断余数行；「完整报告」是打开导出对话框的文本按钮。 */
.ins-stages-more {
  margin: 2px 0 10px;
  font-size: var(--fs-sm);
  color: var(--text-3);
}
.ins-stages-more .linklike {
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  color: var(--color-data-primary);
  text-decoration: underline;
  cursor: pointer;
}
.ins-stages-more .linklike:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}

/* ---------- 根因链 ---------- */
.ins-root-cause {
  --rc-tone: var(--info);
  padding: var(--space-4);
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 3px solid var(--rc-tone);
  border-radius: var(--radius);
}
.ins-rc-critical { --rc-tone: var(--critical); }
.ins-rc-warning { --rc-tone: var(--warning); }
.ins-rc-info { --rc-tone: var(--info); }
.ins-rc-stage {
  font-size: var(--fs-xs);
  font-weight: 650;
  color: var(--rc-tone);
  background: color-mix(in srgb, var(--rc-tone) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--rc-tone) 28%, transparent);
  border-radius: 999px;
  padding: 3px 10px;
  white-space: nowrap;
}
/* ---------- 阶段时间线 ---------- */
.ins-stages {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.ins-stage {
  position: relative;
  --stage-tone: var(--info);
  --stage-soft: var(--info-soft);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  overflow: hidden;
  animation: ins-rise var(--dur-lg) var(--ease-out) backwards;
  transition: border-color var(--dur) var(--ease),
              background-color var(--dur) var(--ease),
              box-shadow var(--dur) var(--ease);
}
.ins-stage.tone-ok { --stage-tone: var(--ok); --stage-soft: var(--ok-soft); }
.ins-stage.tone-warning { --stage-tone: var(--warning); --stage-soft: var(--warning-soft); }
.ins-stage.tone-critical { --stage-tone: var(--critical); --stage-soft: var(--critical-soft); }
.ins-stage:hover {
  border-color: var(--line-2);
  box-shadow: var(--shadow-sm);
}
.ins-stage.open { border-color: color-mix(in srgb, var(--stage-tone) 34%, var(--line)); }

/* 轨道贯穿所有阶段；最后一根用伪元素收尾，避免悬空 */
.ins-stages::before {
  content: '';
  position: absolute;
  left: calc(var(--space-4) + 13px);
  top: var(--space-4);
  bottom: var(--space-4);
  width: 1px;
  background: var(--line);
  pointer-events: none;
}
.ins-stage-row {
  display: flex;
  align-items: stretch;
  gap: var(--space-2);
  padding-right: var(--space-3);
}
.ins-stage-toggle {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-2) var(--space-3) var(--space-4);
  background: transparent;
  border: 0;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.ins-stage-toggle:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: -2px; }
.ins-stage-rail { position: relative; z-index: 1; flex: none; padding-top: 2px; }
.ins-stage-dot {
  display: grid;
  place-items: center;
  width: 27px;
  height: 27px;
  border-radius: 50%;
  background: var(--stage-soft);
  border: 1px solid color-mix(in srgb, var(--stage-tone) 30%, transparent);
  color: var(--stage-tone);
  transition: box-shadow var(--dur) var(--ease);
}
.ins-stage.open .ins-stage-dot { box-shadow: 0 0 0 3px var(--stage-soft); }
.ins-stage-dot .app-icon { width: 14px; height: 14px; }
.ins-stage-main { min-width: 0; flex: 1; display: block; }
.ins-stage-titleline { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.ins-stage-label { font-size: 13px; font-weight: 650; color: var(--text); }
.ins-stage-status {
  font-size: var(--fs-xs);
  color: var(--stage-tone);
  background: var(--stage-soft);
  border-radius: var(--radius-xs);
  padding: 1px 6px;
  font-weight: 600;
}
.ins-derived {
  font-size: var(--fs-xs);
  color: var(--text-4);
  border: 1px dashed var(--line-2);
  border-radius: var(--radius-xs);
  padding: 0 5px;
}
.ins-stage-summary {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-2);
  overflow-wrap: anywhere;
}
.ins-rules { display: flex; flex-wrap: wrap; gap: 5px; margin-top: var(--space-2); }
.ins-rule {
  font-size: 10.5px;
  color: var(--text-3);
  background: var(--surface-3);
  border: 1px solid var(--line);
  border-radius: var(--radius-xs);
  padding: 1px 6px;
}
.ins-stage-chev {
  flex: none;
  width: 15px;
  height: 15px;
  margin-top: 8px;
  color: var(--text-4);
  transition: transform var(--dur) var(--ease);
}
.ins-stage.open .ins-stage-chev { transform: rotate(180deg); }
.ins-evidence-link {
  flex: none;
  align-self: center;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 5px 8px;
  border-radius: var(--radius-xs);
  color: var(--color-data-primary);
  font-size: var(--fs-xs);
  text-decoration: none;
  white-space: nowrap;
  transition: background-color var(--dur) var(--ease), color var(--dur) var(--ease);
}
.ins-evidence-link:hover { background: var(--surface-3); color: var(--text); text-decoration: none; }
.ins-evidence-link:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.ins-evidence-link .app-icon { width: 12px; height: 12px; }

/* grid 行动画：0 ↔ 1fr，避免 max-height 的魔法数字 */
.ins-stage-expand {
  display: grid;
  grid-template-rows: 0fr;
  opacity: 0;
  transition: grid-template-rows var(--dur-lg) var(--ease-out),
              opacity var(--dur) var(--ease);
}
.ins-stage.open .ins-stage-expand { grid-template-rows: 1fr; opacity: 1; }
.ins-stage-expand-inner { min-height: 0; overflow: hidden; }
.ins-hint-body {
  margin: 0 var(--space-4) var(--space-4) calc(var(--space-4) + 39px);
  padding: var(--space-3) var(--space-4);
  background: var(--surface-2);
  border-inline-start: 2px solid var(--stage-tone);
  border-radius: var(--radius-xs);
  font-size: var(--fs-xs);
  line-height: 1.75;
  color: var(--text-2);
  overflow-wrap: anywhere;
}
.ins-hint-label {
  display: block;
  margin-bottom: 2px;
  color: var(--text-4);
  font-weight: 600;
  letter-spacing: .04em;
}

/* ---------- AI 会诊 ---------- */
.ins-ai {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-5);
  margin-bottom: var(--space-6);
  border: 1px solid var(--ds-line);
  border-radius: var(--radius-lg);
  background: linear-gradient(105deg, var(--ds-soft), var(--surface) 78%);
  animation: ins-rise var(--dur-lg) var(--ease-out) backwards;
  animation-delay: 120ms;
  transition: border-color var(--dur) var(--ease), box-shadow var(--dur) var(--ease);
}
.ins-ai:hover { border-color: var(--ds-lt); box-shadow: var(--shadow-sm); }
.ins-ai-icon {
  flex: none;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: var(--radius);
  background: var(--surface);
  border: 1px solid var(--ds-line);
}
.ins-ai-copy { flex: 1; min-width: 0; }
.ins-ai-copy h2 { font-size: 14px; font-weight: 650; letter-spacing: -.01em; }
.ins-ai-copy p { font-size: var(--fs-xs); color: var(--text-3); line-height: 1.65; margin-top: 4px; }
.ins-ai .btn.ds { flex: none; white-space: nowrap; }
.ins-ai .btn.ds img { width: 16px; height: 16px; }

/* ---------- 证据快捷入口 ---------- */
.ins-shortcuts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}
.ins-shortcut {
  --short-tone: var(--color-data-primary);
  display: block;
  min-width: 0;
  padding: var(--space-4);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  color: inherit;
  text-decoration: none;
  transition: transform var(--dur) var(--ease-out),
              border-color var(--dur) var(--ease), box-shadow var(--dur) var(--ease);
  animation: ins-rise var(--dur-lg) var(--ease-out) backwards;
  animation-delay: 150ms;
}
.ins-shortcut:nth-child(2) { animation-delay: 190ms; }
.ins-shortcut:nth-child(3) { animation-delay: 230ms; }
.ins-shortcut:nth-child(4) { animation-delay: 270ms; }
.ins-shortcut.tone-ok { --short-tone: var(--ok); }
.ins-shortcut.tone-warning { --short-tone: var(--warning); }
.ins-shortcut.tone-critical { --short-tone: var(--critical); }
.ins-shortcut:hover {
  transform: translateY(-2px);
  border-color: color-mix(in srgb, var(--short-tone) 38%, var(--line));
  box-shadow: var(--shadow-sm);
  text-decoration: none;
}
.ins-shortcut:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.ins-shortcut-top { display: flex; align-items: center; justify-content: space-between; }
.ins-shortcut-icon {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-xs);
  background: var(--surface-3);
  color: var(--text-2);
}
.ins-shortcut-icon .app-icon { width: 15px; height: 15px; }
.ins-shortcut-arrow { width: 14px; height: 14px; color: var(--text-4); transition: color var(--dur) var(--ease); }
.ins-shortcut:hover .ins-shortcut-arrow { color: var(--color-data-primary); }
.ins-shortcut-label {
  display: block;
  margin-top: var(--space-3);
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.ins-shortcut-value {
  display: block;
  margin-top: 2px;
  font-family: var(--font-data);
  font-size: 22px;
  font-weight: 650;
  line-height: 1.2;
  color: var(--text);
  font-variant-numeric: tabular-nums;
  letter-spacing: -.02em;
}
.ins-shortcut.tone-critical .ins-shortcut-value { color: var(--critical); }
.ins-shortcut.tone-warning .ins-shortcut-value { color: var(--warning); }
.ins-shortcut.tone-ok .ins-shortcut-value { color: var(--ok); }
.ins-shortcut-sub { display: block; margin-top: 3px; font-size: var(--fs-xs); color: var(--text-4); }

/* ---------- 空状态 ---------- */
.ins-placeholder {
  max-width: 560px;
  margin: clamp(40px, 8vh, 96px) auto;
  padding: var(--space-8) var(--space-6);
  text-align: center;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  animation: ins-rise var(--dur-lg) var(--ease-out) backwards;
}
.ins-placeholder-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  margin: 0 auto var(--space-4);
  border-radius: var(--radius);
  background: var(--surface-3);
  color: var(--text-3);
}
.ins-placeholder-icon .app-icon { width: 22px; height: 22px; }
.ins-placeholder h1 { font-size: 19px; font-weight: 650; }
.ins-placeholder p {
  margin-top: var(--space-2);
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--text-3);
}
.ins-placeholder-actions {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-5);
}

/* ---------- 加载骨架 ---------- */
.ins-skeleton { animation: ins-fade var(--dur) var(--ease) backwards; }
.ins-sk-block {
  background: linear-gradient(90deg, var(--surface-2) 25%, var(--surface-3) 37%, var(--surface-2) 63%);
  background-size: 400% 100%;
  border-radius: var(--radius-xs);
  animation: ins-shimmer 1.8s ease-in-out infinite;
}
.ins-sk-head { margin-bottom: var(--space-4); }
.ins-sk-line { height: 12px; margin-bottom: 10px; }
.ins-sk-line.lg { height: 26px; width: min(62%, 420px); }
.ins-sk-line.md { width: min(40%, 280px); margin-bottom: var(--space-5); }
.ins-sk-line.sm { width: 170px; }
.ins-sk-hero { height: 190px; border-radius: var(--radius-lg); margin-bottom: var(--space-5); }
.ins-sk-stages { display: grid; gap: var(--space-2); }
.ins-sk-stage { height: 74px; border-radius: var(--radius); }
.ins-skeleton-note { margin-top: var(--space-4); font-size: var(--fs-xs); color: var(--text-4); }

/* ---------- 动效 ---------- */
@keyframes ins-rise {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
@keyframes ins-fade {
  from { opacity: 0; }
  to { opacity: 1; }
}
@keyframes ins-shimmer {
  0% { background-position: 100% 0; }
  100% { background-position: 0 0; }
}

@media (max-width: 860px) {
  .ins-verdict-unit { padding: var(--space-4); }
  .ins-stage-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ins-shortcuts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ins-hero { flex-direction: column; }
  .ins-hero .vd-card-side { flex-direction: row; align-items: center; flex-wrap: wrap; }
  .ins-ai { flex-wrap: wrap; }
}
@media (max-width: 560px) {
  .ins-header { flex-direction: column; }
  .ins-back { width: 100%; }
  .ins-hero { padding: var(--space-4); }
  .ins-shortcuts { grid-template-columns: minmax(0, 1fr); gap: var(--space-2); }
  .ins-shortcut { padding: var(--space-3) var(--space-4); }
  .ins-shortcut-value { font-size: 20px; }
  .ins-stage-row { flex-wrap: wrap; padding-right: 0; }
  .ins-stage-toggle { padding-right: var(--space-4); }
  .ins-evidence-link { margin: 0 var(--space-4) var(--space-3) calc(var(--space-4) + 39px); align-self: flex-start; }
  .ins-hint-body { margin-inline: var(--space-4); }
  .ins-stages::before { display: none; }
  .ins-ai { padding: var(--space-4); gap: var(--space-3); }
  .ins-ai .btn.ds { width: 100%; justify-content: center; }
}
@media (max-width: 390px) {
  .ins-section-title { font-size: 15px; }
  .ins-eyebrow { font-size: 10px; }
  .ins-hero .vd-headline { font-size: 19px; }
  .ins-stage-label { font-size: 12.5px; }
  .ins-shortcut-value { font-size: 19px; }
  .ins-placeholder { padding: var(--space-6) var(--space-4); margin-inline: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .insight-page *,
  .insight-page *::before,
  .insight-page *::after {
    animation: none !important;
    transform: none !important;
    transition: none !important;
  }
}
</style>

<!-- 根因链共享组件的调用方样式：RootCauseChain 只负责结构，呈现由调用方决定
     （与工作台 LinkVerdict 的 .chain-rc :deep 做法一致）。
     这里复刻视觉重写的 stepper：编号圆节点 + 末步加粗，色调继承 section 的 --rc-tone。 -->
<style scoped>
.ins-rc :deep(.rc-chain) {
  list-style: none;
  margin: 0;
  padding: 0 0 0 var(--space-1);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  counter-reset: rcstep;
}
.ins-rc :deep(.rc-chain) li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--text-2);
  line-height: 1.5;
  counter-increment: rcstep;
}
.ins-rc :deep(.rc-chain) li::before {
  content: counter(rcstep);
  display: grid;
  place-items: center;
  flex: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  font: 600 11px/1 var(--font-data);
  color: var(--rc-tone);
  background: color-mix(in srgb, var(--rc-tone) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--rc-tone) 30%, transparent);
}
.ins-rc :deep(.rc-chain) li:last-child {
  font-weight: 650;
  color: var(--text);
}
.ins-rc :deep(.rc-next) {
  margin: var(--space-3) 0 0;
  font-size: var(--fs-xs);
}
.ins-rc :deep(.rc-next) .app-icon {
  color: var(--rc-tone);
}
</style>
