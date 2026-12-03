<script setup>
import { computed, inject, onMounted, ref } from 'vue'
import { api } from '../api/client'
import { missingDependencyGuidance } from '../router/taskNavigation'
import MetricCard from './MetricCard.vue'
import InterfaceState from './InterfaceState.vue'

import { useTaskStore } from '../stores/task'

const store = useTaskStore()
const props = defineProps({
  busy: Boolean,
  progress: { type: Number, default: 0 },
  // 哈希阶段独立进度（null = 不显示；仅当 client.js 支持 onHashProgress 回调时赋值）
  hashProgress: { type: Number, default: null },
  error: { type: String, default: '' }
})
const emit = defineEmits(['file', 'sample', 'recorded'])
const adapters = ref([])
const selectedAdapter = ref(null)
const seconds = ref(15)
const recording = ref(false)
const recordMsg = ref('')
async function loadAdapters() {
  try {
    const res = await fetch('/api/v1/intake/interfaces')
    const data = await res.json()
    if (!res.ok) throw Error(data.detail || '无法读取网卡')
    adapters.value = data
    selectedAdapter.value = data[0]?.id
    recordMsg.value = data.length ? '' : '未发现可采集网卡'
  } catch(e) { recordMsg.value = e.message }
}
async function record() {
  recording.value = true
  recordMsg.value = '正在采集，达到时长或 64 MiB 后自动结束。'
  try {
    const res = await fetch('/api/v1/intake/record', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({interface:selectedAdapter.value,seconds:seconds.value})})
    const data = await res.json()
    if(!res.ok) throw Error(data.detail || '采集失败')
    await api.analyze(data.task_id)
    emit('recorded', data.task_id)
  } catch(e) { recordMsg.value = e.message }
  finally {recording.value = false}
}
const picker = ref(null)
const dragging = ref(false)
const history = ref(null)
const historyError = ref(false)
const status = {
  pending: ['待分析', 'unknown'], analyzing: ['分析中', 'info'],
  completed: ['已完成', 'ok'], failed: ['失败', 'critical'], cancelled: ['已取消', 'unknown']
}
const date = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
function localDate(value) {
  if (!value) return '—'
  const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + 'Z'
  return date.format(new Date(normalized))
}
const demoPaused = ref(false)
const selectedStep = ref(null)
const exchange = [
  { name: 'INVITE', detail: '发起点播 · SDP offer', direction: 'request' },
  { name: '100 Trying', detail: '正在处理请求', direction: 'response', provisional: true },
  { name: '200 OK', detail: '接受请求 · SDP answer', direction: 'response' },
  { name: 'ACK', detail: '确认会话', direction: 'request' },
  { name: 'RTP', detail: '发送媒体', direction: 'media' },
  { name: 'BYE', detail: '结束会话', direction: 'request' },
  { name: '200 OK', detail: '确认结束', direction: 'response' }
]
const latest = computed(() => history.value?.find(task => task.status === 'completed'))
// 导入进度：哈希与上传各一段文案，不只转圈——哈希是本地算 SHA-256，
// 上传是往本机服务传文件，两段的百分比各自独立。
const progressStage = computed(() => {
  if (props.hashProgress != null) {
    return {
      label: '正在计算文件校验和',
      pct: props.hashProgress,
      note: '先算 SHA-256，算完才开始上传；大文件请稍等，算校验和不花流量。',
      running: props.hashProgress < 100
    }
  }
  if (props.busy) {
    return {
      label: '正在导入抓包',
      pct: props.progress,
      note: props.progress > 0 ? `已上传约 ${props.progress}%，请勿关闭页面。` : '正在准备文件…',
      running: true
    }
  }
  return null
})
const total = ref(null)
const metrics = computed(() => {
  const completed = (history.value || []).filter(task => task.status === 'completed').reverse()
  return [
    { label: '任务总数', value: total.value, icon: 'history' },
    ...[['最近完成任务 · 报文', 'packet_count', 'file'], ['业务会话', 'session_count', 'signal'], ['诊断事件', 'diagnostic_count', 'warning']].map(([label, key, icon]) => ({
      label, icon, value: latest.value?.[key], samples: completed.map(task => task[key])
    }))
  ]
})
// 运行依赖指引（走查第 2 项）：状态来自 App.vue 下发的 /health，
// 未下发时（独立挂载）自行补取一次；取不到不编造、不挡导入。
// TShark 缺失是导入前必须处理的阻断项；FFmpeg 缺失只影响视频重建，
// 这里只留一行说明，详细提示放在视频重建处（工作台 / 媒体页）。
const providedHealth = inject('workspaceHealth', null)
const localHealth = ref(null)
const healthChecked = ref(false)
async function refreshHealth() {
  try {
    localHealth.value = await api.health()
  } catch {
    localHealth.value = null
  } finally {
    healthChecked.value = true
  }
}
const depGuidance = computed(() => {
  const deps = providedHealth?.health?.value?.dependencies
    ?? localHealth.value?.dependencies
  return missingDependencyGuidance(deps)
})
const healthUnknown = computed(() =>
  !providedHealth && healthChecked.value && !localHealth.value)
async function loadHistory() {
  historyError.value = false
  total.value = null
  history.value = null
  try {
    const page = await api.tasks({ page_size: 8 })
    total.value = page.total
    history.value = page.items
  } catch {
    historyError.value = true
  }
}
onMounted(() => {
  loadHistory()
  if (!providedHealth) refreshHealth()
  else healthChecked.value = true
})

function pick(event) {
  if (event.target.files[0]) emit('file', event.target.files[0])
  event.target.value = ''
}

function drop(event) {
  dragging.value = false
  if (props.busy) return
  if (event.dataTransfer.files[0]) emit('file', event.dataTransfer.files[0])
}
</script>

<template>
  <div class="capture-home page-content-in" :class="{ dragging }" @dragover.prevent="dragging = true" @dragleave.self.prevent="dragging = false" @drop.prevent="drop">
    <header class="mast">
      <div class="intake-intro">
        <div>
          <h1>工作台</h1>
          <p>导入现场抓包，复核点播信令、媒体流与诊断证据。</p>
          <button class="btn brand" :disabled="busy" @click="picker.click()"><AppIcon name="upload"/>{{ busy ? '正在导入 '+progress+'%' : dragging ? '松开以导入' : '导入抓包' }}</button>
          <input ref="picker" type="file" accept=".pcap,.pcapng,.cap" hidden @change="pick">
          <div class="intake-secondary">
            <button class="btn" :disabled="busy" @click="emit('sample')"><AppIcon name="file"/>导入示例抓包</button>
            <button class="btn ai-entry" title="任务级会诊：覆盖当前任务全部会话" @click="store.openAiPanel()"><img src="/brand/deepseek.svg" alt="" width="18">DeepSeek 专家会诊</button>
          </div>
          <!-- 运行依赖指引（走查第 2 项）：放在导入按钮附近，不再只留在底部状态栏。
               TShark 缺失会挡住信令与报文分析，导入前先处理；FFmpeg 缺失只影响
               视频重建，这里只留一行，详细提示在视频重建处。配置完成后点
               “重新检查”，已导入的文件可继续使用，不用重新导入。 -->
          <div v-if="depGuidance?.blocking" class="dep-banner" role="alert">
            <strong>缺少 TShark，导入的抓包无法完成信令与报文分析</strong>
            <p>先在设置里配置 TShark 路径或一键安装，再导入；已经导入的文件配置完成后可直接分析，不用重新导入。</p>
            <div class="dep-banner-acts">
              <router-link class="btn sm primary" to="/settings?tab=dependencies">去设置 · 运行依赖 配置 TShark</router-link>
              <button class="btn sm" type="button" @click="refreshHealth">重新检查</button>
            </div>
          </div>
          <div v-else-if="depGuidance?.videoBlocked" class="dep-banner soft" role="status">
            <strong>视频预览不可用（缺少 {{ depGuidance.ffmpeg ? 'FFmpeg' : 'FFprobe' }}）</strong>
            <p>信令、报文与诊断分析不受影响；视频重建处会再提示一次。</p>
            <div class="dep-banner-acts">
              <router-link class="btn sm" to="/settings?tab=dependencies">去设置 · 运行依赖 配置</router-link>
              <button class="btn sm" type="button" @click="refreshHealth">重新检查</button>
            </div>
          </div>
          <div v-else-if="healthUnknown" class="dep-banner soft" role="status">
            <strong>暂时读不到运行依赖状态</strong>
            <p>导入不受影响；如分析失败，再检查服务是否正常。</p>
            <div class="dep-banner-acts">
              <button class="btn sm" type="button" @click="refreshHealth">重新检查</button>
            </div>
          </div>
        </div>
      <figure class="exchange" :class="{ paused: demoPaused || selectedStep !== null }" aria-labelledby="exchange-title">
        <figcaption class="exchange-head">
          <div><h2 id="exchange-title"><AppIcon name="signal" /> 点播信令交互</h2><p>协议流程演示 · SIP / SDP / RTP</p></div>
          <button class="motion-toggle" type="button" @click="demoPaused = !(demoPaused || selectedStep !== null); selectedStep = null">
            <AppIcon :name="demoPaused ? 'play' : 'pause'" />
            {{ demoPaused || selectedStep !== null ? '继续演示' : '暂停演示' }}
          </button>
        </figcaption>
        <div class="endpoints">
          <span><AppIcon name="monitor" />点播平台</span>
          <span><AppIcon name="codec" />前端设备</span>
        </div>
        <ol class="exchange-rows">
          <li v-for="(message, i) in exchange" :key="i" :class="[message.direction, { provisional: message.provisional, selected: selectedStep === i }]" :style="{ '--delay': i * 1.55 + 's' }">
            <button class="message" type="button" :aria-pressed="selectedStep === i" @click="selectedStep = selectedStep === i ? null : i">
              <b>{{ message.name }}</b><span>{{ message.detail }}</span>
            </button>
            <span class="sr-only">{{ message.direction === 'request' ? '平台发往设备' : '设备发往平台' }}</span>
            <div class="wire" aria-hidden="true"><span></span></div>
          </li>
        </ol>
      </figure>
      </div>
      <div class="metrics" aria-label="任务总数与最近完成任务指标">
        <MetricCard v-for="metric in metrics" :key="metric.label" v-bind="metric" />
      </div>
      <small v-if="latest">近期任务中最近完成 · {{ latest.name }}</small>
    </header>
    <section class="panel recent">
      <header><h2><AppIcon name="history" /> 最近任务</h2><router-link to="/tasks">全部任务 →</router-link></header>
      <InterfaceState v-if="historyError" kind="error" title="无法读取任务"><button class="btn" @click="loadHistory">重试</button></InterfaceState>
      <InterfaceState v-else-if="!history" kind="loading" title="正在读取历史任务…"/>
      <InterfaceState v-else-if="!history.length" title="还没有分析任务" detail="拖入 PCAP、PCAPNG 或 CAP 文件开始分析。" icon="history"/>
      <div v-else class="table-scroll"><table class="tbl"><thead><tr><th>任务名称</th><th>报文数</th><th>会话</th><th>创建时间</th><th>状态</th></tr></thead>
        <tbody><tr v-for="task in history" :key="task.id"><td><router-link :to="{name:'task',params:{id:task.id}}">{{ task.name }}</router-link></td><td>{{ task.packet_count?.toLocaleString() ?? '—' }}</td><td>{{ task.session_count ?? '—' }}</td><td>{{ localDate(task.created_at) }}</td><td><span class="badge" :class="status[task.status]?.[1]">{{ status[task.status]?.[0] || task.status }}</span></td></tr></tbody>
      </table></div>
    </section>
    <!-- 上传空状态：还没有任务时给一句不呆板的话 + 插画，两个动作一步可达 -->
    <section v-if="history && !history.length" class="panel intake-empty" aria-labelledby="intake-empty-title">
      <div class="intake-empty-art" aria-hidden="true">
        <svg viewBox="0 0 220 120" width="220" height="120">
          <rect x="52" y="14" width="86" height="96" rx="10" fill="var(--surface-2)" stroke="var(--line-2)" />
          <path d="M122 14h6a10 10 0 0 1 10 10v6z" fill="var(--surface-3)" stroke="var(--line-2)" />
          <text x="95" y="58" text-anchor="middle" font-size="15" font-weight="700" fill="var(--brand-lt)" font-family="monospace">PCAP</text>
          <polyline points="62,84 74,84 80,72 88,94 96,78 104,84 128,84" fill="none" stroke="var(--info)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
          <circle cx="168" cy="86" r="20" fill="var(--ok-soft)" stroke="var(--ok)" />
          <polyline points="159,86 166,93 178,79" fill="none" stroke="var(--ok)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />
          <path d="M138 30h34" stroke="var(--line-strong)" stroke-width="2" stroke-linecap="round" stroke-dasharray="1 7" />
        </svg>
      </div>
      <div class="intake-empty-copy">
        <h2 id="intake-empty-title">还没有抓包进来</h2>
        <p>把现场的 .pcap 拖进来，信令、媒体、诊断一次看清——不用先想好查什么，结论会自己排好队。</p>
        <div class="intake-empty-actions">
          <button class="btn primary" :disabled="busy" @click="picker.click()"><AppIcon name="upload" />导入抓包</button>
          <button class="btn" :disabled="busy" @click="emit('sample')"><AppIcon name="file" />导入示例抓包</button>
        </div>
        <small>也可以直接把文件拖到页面任意位置；抓包只在本机分析，不上传。</small>
      </div>
    </section>
    <div class="dashboard">
      <section class="panel actions">
        <h2><AppIcon name="settings" /> 快捷操作</h2>
        <router-link class="btn" to="/compare"><AppIcon name="compare"/>双包对比</router-link>
        <details class="live"><summary>从本机网卡采集</summary><button class="btn" @click="loadAdapters" :disabled="recording">读取网卡</button>
          <template v-if="adapters.length"><select v-model="selectedAdapter" aria-label="采集网卡"><option v-for="a in adapters" :key="a.id" :value="a.id">{{a.name}}</option></select><label>时长（秒）<input type="number" v-model.number="seconds" min="1" max="120"></label><button class="btn" @click="record" :disabled="recording || busy">开始采集</button></template>
          <p role="status">{{recordMsg}}</p></details>

        <div v-if="progressStage" class="intake-progress" role="status">
          <div class="intake-progress-head">
            <span class="intake-progress-dot" :class="{ running: progressStage.running }" aria-hidden="true"></span>
            <strong>{{ progressStage.label }}</strong>
            <span class="intake-progress-pct">{{ progressStage.pct }}%</span>
          </div>
          <div class="intake-progress-track" role="progressbar" :aria-valuenow="progressStage.pct" aria-valuemin="0" aria-valuemax="100" :aria-label="progressStage.label">
            <div class="intake-progress-fill" :style="{ width: progressStage.pct + '%' }"></div>
          </div>
          <p class="intake-progress-note">{{ progressStage.note }}</p>
        </div>
        <p v-if="error" role="alert" class="err-box">{{ error }}</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.capture-home { display:grid; gap:14px; padding-block:4px 24px; }
.capture-home.dragging { outline:2px dashed var(--color-data-primary); outline-offset:4px; }
.mast { padding:20px; border-radius:var(--radius-lg); background:var(--card); border:1px solid var(--line); }
.mast h1 { margin:0 0 14px; }
.metrics { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; max-width:86%; }
.mast small { display:block; margin-top:9px; overflow-wrap:anywhere; }
.dashboard { display:grid; gap:14px; }
/* 运行依赖指引（走查第 2 项）：紧贴导入按钮，阻断项用红左边轨，
// 仅视频受影响时用弱化样式，不挡导入与示例入口。 */
.dep-banner { margin-top:12px; padding:12px 14px; background:var(--critical-soft); border:1px solid color-mix(in srgb, var(--critical) 30%, transparent); border-left:3px solid var(--critical); border-radius:var(--radius); }
.dep-banner.soft { background:var(--surface-2); border-color:var(--line); border-left-color:var(--warning); }
.dep-banner strong { display:block; font-size:13px; color:var(--text); }
.dep-banner.soft strong { color:var(--text-2); }
.dep-banner p { margin:5px 0 0; font-size:12px; line-height:1.65; color:var(--text-2); }
.dep-banner-acts { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
.panel { min-width:0; padding:16px; border:1px solid var(--line); border-radius:var(--radius); background:var(--surface); }
.panel header { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.panel h2 { font-size:15px; margin:0; }
.panel header a { font-size:12px; color:var(--brand-lt); }
.actions { display:grid; align-content:start; gap:7px; }
/* 上传空状态：插画 + 一句人话 + 两个一步可达的动作。 */
.intake-empty {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: var(--space-5);
  padding: var(--space-5) var(--space-6);
  border-radius: var(--radius-lg);
  box-shadow: var(--panel-shadow);
}
.intake-empty-art { flex: none; }
.intake-empty-art svg { display: block; max-width: 100%; height: auto; }
.intake-empty-copy h2 { font-size: var(--fs-title); font-weight: 700; letter-spacing: -.01em; }
.intake-empty-copy p { margin: 6px 0 0; font-size: var(--fs-body); line-height: 1.7; color: var(--text-2); }
.intake-empty-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.intake-empty-actions .btn { min-height: 28px; }
.intake-empty-copy small { display: block; margin-top: 10px; }
/* 导入进度：阶段文案 + 百分比 + 确定性进度条，跑没跑一眼分清。 */
.intake-progress { padding: 10px 12px; background: var(--surface-2); border: 1px solid var(--line); border-radius: var(--radius); }
.intake-progress-head { display: flex; align-items: center; gap: 8px; font-size: var(--fs-sm); }
.intake-progress-head strong { font-weight: 650; color: var(--text); }
.intake-progress-pct { margin-left: auto; font-family: var(--font-data); font-weight: 650; color: var(--text); font-variant-numeric: tabular-nums; }
.intake-progress-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--ok); }
.intake-progress-dot.running { background: var(--info); animation: intake-pulse 1.4s ease-in-out infinite; }
.intake-progress-track { height: 6px; margin-top: 8px; background: var(--surface-4); border-radius: 99px; overflow: hidden; }
.intake-progress-fill { height: 100%; background: var(--info); border-radius: 99px; transition: width var(--dur-lg) var(--ease-out); }
.intake-progress-note { margin: 8px 0 0; font-size: var(--fs-sm); line-height: 1.6; color: var(--text-3); }
@keyframes intake-pulse {
  0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--info) 45%, transparent); }
  50% { box-shadow: 0 0 0 4px color-mix(in srgb, var(--info) 12%, transparent); }
}
.actions .btn { width:100%; justify-content:center; }
.intake-secondary { display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }
.intake-secondary .ai-entry { color:var(--ds-lt); background:var(--ds-soft); border-color:var(--ds-line); }
.live { font-size:12px; color:var(--text-2); }
.live[open] > * { margin-block:5px; max-width:100%; }
summary { cursor:pointer; }
.table-scroll { overflow:auto; margin-top:12px; }
.tbl td:first-child a { color:var(--text); font-weight:600; }
.tbl td:first-child a:hover { color:var(--brand-lt); }
.exchange { margin:0; min-width:0; padding:16px 20px; border:1px solid var(--line); border-radius:var(--radius); background:var(--surface); }
.exchange-head h2 { margin:0; font-size:var(--fs-title); }
.exchange-head h2, .panel h2, .endpoints > span { display:flex; align-items:center; gap:8px; }
.exchange-head h2 svg, .panel h2 svg { color:var(--brand-lt); flex:none; }
.endpoints > span { background:var(--surface-2); border:1px solid var(--line); border-radius:var(--radius-xs); padding:4px 8px; }
.exchange-head p { margin:4px 0 0; color:var(--text-2); font-size:var(--fs-sm); }
.exchange-rows .selected { background:var(--surface-2); border-radius:var(--radius-xs); }
.exchange-rows .selected .wire { height:10px; }
.exchange-head,.endpoints,.message { display:flex; align-items:center; justify-content:space-between; gap:10px; }
.endpoints { margin-top:14px; }
.exchange-rows { list-style:none; padding:0; }
.motion-toggle { color:var(--text); background:var(--surface-2); border:1px solid var(--line); border-radius:var(--radius-sm); padding:6px; }
@media(max-width:800px){.metrics{max-width:100%;grid-template-columns:repeat(2,minmax(0,1fr))}.dashboard{grid-template-columns:1fr}.mast{padding:14px}}
@media(max-width:720px){.intake-empty{grid-template-columns:1fr;gap:var(--space-3)}.intake-empty-art svg{width:180px}}
@media(prefers-reduced-motion:reduce){.exchange .wire span{animation:none}.motion-toggle{display:none}.intake-progress-dot.running{animation:none}}
.exchange-rows li { position:relative; --signal:var(--info); }
.exchange-rows .response { --signal:var(--color-data-primary); }
.exchange-rows .provisional { --signal:var(--text-4); }
.exchange-rows .media { --signal:var(--brand-lt); }
.message { width:100%; padding:4px 8px; border:0; background:none; color:inherit; font:inherit; font-size:12px; text-align:left; cursor:pointer; }
.message:hover { background:var(--surface-2); }
@media (prefers-reduced-motion:no-preference) {
  .message { transition:background-color var(--dur) var(--ease); }
  .exchange-rows .selected .wire { animation:step-selected .28s var(--ease-out); }
  @keyframes step-selected { from { opacity:.35; } to { opacity:1; } }
}
.message b { font:650 12px var(--font-mono); color:var(--signal); }
.message span { color:var(--text-2); text-align:right; }
.wire {
  position:relative;
  margin:0 4px;
  height:8px;
  background:linear-gradient(90deg,var(--signal),var(--signal)) center / 100% 1px no-repeat;
}
.response .wire,.media .wire { transform:scaleX(-1); }
.wire::after {
  content:'';
  position:absolute;
  top:1px;
  right:0;
  width:6px;
  height:6px;
  border-top:1px solid var(--signal);
  border-right:1px solid var(--signal);
  transform:rotate(45deg);
}
.wire span {
  position:absolute;
  top:1px;
  width:21px;
  max-width:12%;
  height:6px;
  border-radius:12px;
  background:linear-gradient(90deg,transparent,var(--signal));
  box-shadow:0 0 9px color-mix(in srgb,var(--signal) 55%,transparent);
  left:0;
  opacity:0;
  animation:signal-pulse 7s linear infinite var(--delay);
}
@keyframes signal-pulse {
  0% { opacity:0; left:0; }
  3% { opacity:1; }
  18% { opacity:1; }
  21%,100% { opacity:0; left:94%; }
}
.paused .wire span { animation-play-state:paused; }
.sr-only { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
.capture-home .mast { position:relative; isolation:isolate; overflow:hidden; background:linear-gradient(105deg,var(--mast-start) 18%,var(--mast-end)); border:1px solid var(--mast-line); padding:clamp(18px,2vw,30px); }
.capture-home .mast h1 { color:var(--text); font-size:clamp(24px,2.1vw,32px); font-weight:700; margin-bottom:15px; }
.mast .metrics { gap:8px; max-width:89%; }
.mast small { color:var(--text-2); }
@media(max-width:800px){.mast .metrics{max-width:100%}}

.intake-intro { display:grid; grid-template-columns:minmax(245px, .82fr) minmax(0, 1.18fr); align-items:center; gap:24px; margin-bottom:20px; }
.intake-intro > div > p { margin:8px 0 20px; max-width:30em; color:var(--text-2); }
.intake-intro > div { align-self:start; padding-top:18px; }
.intake-intro h1 { font-size:clamp(26px, 3vw, 42px); line-height:1.2; }
.intake-intro .primary { min-height:40px; }
.motion-toggle { flex:none; }
.message:focus-visible, .motion-toggle:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px; }
@media(max-width:720px) { .intake-intro { grid-template-columns:1fr; } }
</style>
