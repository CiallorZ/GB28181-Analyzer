<template>
  <div class="page onboarding">
    <header class="ob-head">
      <h1>欢迎使用 GB28181 Analyzer</h1>
      <p class="ob-sub">导入现场抓包，复核点播信令、媒体流与诊断证据。本机离线分析，抓包不上传；DeepSeek 会诊可选联网。</p>
    </header>

    <ol class="ob-steps" aria-label="新手引导步骤">
      <li v-for="s in steps" :key="s.key" :class="{ on: step === s.key, done: step > s.key }" :aria-current="step === s.key ? 'step' : null">
        <span class="ob-step-num">{{ s.key }}</span>{{ s.label }}
      </li>
    </ol>

    <!-- 第 1 步：欢迎 -->
    <section v-if="step === 1" class="card ob-card">
      <div class="card-head">开始之前</div>
      <div class="card-body">
        <ul class="ob-points">
          <li><strong>本机离线分析</strong>——抓包文件只在本机处理，不上传到任何服务器。</li>
          <li><strong>先查依赖</strong>——下一步会检查 TShark 与 FFmpeg 是否就绪，缺失可一键安装或手动配置。</li>
          <li><strong>随时可跳过</strong>——跳过后直接进入工作台，之后可在设置页重新显示本引导。</li>
        </ul>
        <div class="ob-actions">
          <button class="btn primary" type="button" @click="step = 2">开始检查</button>
          <button class="btn ghost" type="button" @click="skip">跳过引导，直接进入工作台</button>
        </div>
      </div>
    </section>

    <!-- 第 2 步：依赖检查 -->
    <section v-if="step === 2" class="card ob-card">
      <div class="card-head">运行依赖检查</div>
      <div class="card-body">
        <p v-if="depsLoading" class="ob-muted" role="status">正在检查依赖…</p>
        <p v-else-if="depsErr" class="tool-error" role="alert">{{ depsErr }}</p>
        <ul v-else class="ob-deps">
          <li v-for="dep in dependencies" :key="dep.key" class="ob-dep">
            <span class="ob-dep-name">{{ dep.label }}</span>
            <span class="ob-dep-role">{{ dep.role }}</span>
            <span class="badge" :class="dep.state === 'ok' ? 'ok' : 'critical'">{{ dep.stateLabel }}</span>
            <span v-if="dep.path" class="mono-sm ob-dep-path">{{ dep.path }}</span>
          </li>
        </ul>

        <div v-if="guidance?.blocking" class="ob-warn critical" role="alert">
          <strong>缺少 TShark，导入的抓包无法完成信令与报文分析。</strong>
          <span>先在下方安装或配置 TShark，再导入；已经导入的文件配置完成后可直接分析，不用重新导入。</span>
        </div>
        <div v-else-if="guidance?.videoBlocked" class="ob-warn warning" role="status">
          <strong>视频预览不可用（缺少 FFmpeg）。</strong>
          <span>信令、报文与诊断分析不受影响；视频重建处会再提示一次。稍后在设置里配置也行。</span>
        </div>
        <p v-else-if="guidance" class="ob-ok" role="status">依赖全部就绪：抓包分析、视频预览与实时采集均可用。</p>

        <div v-if="guidance?.blocking && nativeDesktop" class="ob-actions">
          <button class="btn primary" type="button" :disabled="installing" @click="install">
            {{ installing ? '正在安装依赖…' : '一键安装缺失依赖' }}
          </button>
          <span class="ob-muted">通过 WinGet 联网安装，并接受对应软件包协议。</span>
        </div>
        <div v-if="guidance?.blocking && !nativeDesktop" class="ob-manual">
          <p>当前不是桌面版，一键安装不可用，请手动安装后在设置页指定路径：</p>
          <ul>
            <li><a href="https://www.wireshark.org/download.html" target="_blank" rel="noreferrer">Wireshark x64</a>（勾选 TShark）</li>
            <li><a href="https://www.gyan.dev/ffmpeg/builds/" target="_blank" rel="noreferrer">FFmpeg</a>（含 ffmpeg.exe、ffprobe.exe）</li>
          </ul>
          <router-link class="btn sm" to="/settings?tab=dependencies">去设置 · 运行依赖 手动指定路径</router-link>
        </div>
        <p v-if="installMsg" class="tool-ok" role="status">{{ installMsg }}</p>
        <p v-if="installErr" class="tool-error" role="alert">{{ installErr }}</p>

        <div class="ob-actions">
          <button class="btn ghost" type="button" @click="loadDeps" :disabled="depsLoading">重新检查</button>
          <button class="btn primary" type="button" @click="step = 3">下一步：试跑示例</button>
          <button class="btn ghost" type="button" @click="skip">跳过引导</button>
        </div>
      </div>
    </section>

    <!-- 第 3 步：试跑示例抓包 -->
    <section v-if="step === 3" class="card ob-card">
      <div class="card-head">试跑示例抓包</div>
      <div class="card-body">
        <p>示例包是一次 SIP 点播加 RTP 媒体的抓包，导入后会跑一次完整分析，带你看一遍结论长什么样。</p>
        <p v-if="sampleErr" class="tool-error" role="alert">{{ sampleErr }}</p>
        <div class="ob-actions">
          <button class="btn primary" type="button" :disabled="sampleRunning" @click="runSample">
            {{ sampleRunning ? '正在分析示例…' : '导入示例抓包并分析' }}
          </button>
          <button class="btn ghost" type="button" @click="step = 4">跳过试跑</button>
        </div>
      </div>
    </section>

    <!-- 第 4 步：完成 -->
    <section v-if="step === 4" class="card ob-card">
      <div class="card-head">就绪</div>
      <div class="card-body">
        <ul class="ob-points">
          <li>{{ depsSummary }}</li>
          <li>{{ sampleTaskId ? '示例任务已就绪，去查看结论。' : '随时从工作台导入抓包开始分析。' }}</li>
          <li>按 <kbd>?</kbd> 打开快捷键速查。</li>
        </ul>
        <div class="ob-actions">
          <button v-if="sampleTaskId" class="btn primary" type="button" @click="goSampleTask">查看示例任务结论</button>
          <button class="btn primary" type="button" @click="finish">进入工作台</button>
        </div>
      </div>
    </section>

    <ConfirmDialog v-if="confirmState" :title="confirmState.title" :body="confirmState.body"
      :confirm-label="confirmState.confirmLabel" :danger="confirmState.danger"
      @confirm="resolveConfirm(true)" @cancel="resolveConfirm(false)" />
  </div>
</template>

<script setup>
/**
 * 首跑向导（WinUI 3 路线 c）：4 步懒加载路由。
 *
 * 复用现有能力，不新增后端接口：/health + /settings/tools 查依赖，
 * POST /settings/tools/install 一键安装（WinGet），utils/sample.js 试跑示例。
 * 完成标记只存 localStorage（键名与 WorkbenchView 首跑门、SettingsView
 * 重置入口共用，见三处注释）；换数据目录不重弹。
 * 健康状态直接调 api.health() 取当下值，不复用 App.vue 30 秒轮询的旧值。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { missingDependencyGuidance } from '../router/taskNavigation'
import { createConfirmSlot } from '../utils/confirmSlot'
import { startSampleAnalysis } from '../utils/sample.js'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const ONBOARDING_KEY = 'gb28181-onboarding'
const ONBOARDING_VERSION = '1.8.0'
const router = useRouter()
const nativeDesktop = Boolean(window.nsh)

const steps = [
  { key: 1, label: '欢迎' },
  { key: 2, label: '依赖检查' },
  { key: 3, label: '试跑示例' },
  { key: 4, label: '完成' }
]
const step = ref(1)

const health = ref(null)
const tools = ref(null)
const depsLoading = ref(false)
const depsErr = ref('')
const installing = ref(false)
const installMsg = ref('')
const installErr = ref('')
const sampleRunning = ref(false)
const sampleErr = ref('')
const sampleTaskId = ref(null)

const depDefs = [
  { key: 'tshark', label: 'TShark', role: '信令与报文解析' },
  { key: 'capinfos', label: 'Capinfos', role: '抓包概要统计' },
  { key: 'dumpcap', label: 'Dumpcap', role: '本机网卡实时采集' },
  { key: 'ffmpeg', label: 'FFmpeg', role: '视频重建与转码' },
  { key: 'ffprobe', label: 'FFprobe', role: '编码参数探测' }
]
const dependencies = computed(() => depDefs.map(dep => {
  const tool = tools.value?.tools?.[dep.key]
  const ok = Boolean(health.value?.dependencies?.[dep.key])
  const state = tool?.configured_missing ? 'manual-missing' : (ok ? 'ok' : 'missing')
  return {
    ...dep,
    ok,
    state,
    stateLabel: state === 'ok' ? '可用' : (state === 'manual-missing' ? '手动路径不可用' : '缺失'),
    path: tool?.path || ''
  }
}))
const guidance = computed(() =>
  missingDependencyGuidance(health.value?.dependencies))
const depsSummary = computed(() => {
  if (!guidance.value) return '依赖状态尚未检查，可在设置 · 运行依赖里查看。'
  if (guidance.value.blocking) return 'TShark 仍缺失：抓包分析不可用，可在设置 · 运行依赖里补。'
  if (guidance.value.videoBlocked) return '依赖基本就绪：仅视频预览受影响（缺 FFmpeg），可在设置里补。'
  return '依赖全部就绪。'
})

function markDone() {
  try {
    localStorage.setItem(ONBOARDING_KEY, JSON.stringify({
      done: true, version: ONBOARDING_VERSION,
      skippedAt: new Date().toISOString()
    }))
  } catch { /* 存储不可用时不拦截 */ }
}
function skip() {
  markDone()
  router.replace('/')
}
function finish() {
  markDone()
  router.replace('/')
}
function goSampleTask() {
  markDone()
  router.push({ name: 'task', params: { id: sampleTaskId.value } })
}

async function loadDeps() {
  depsLoading.value = true
  depsErr.value = ''
  try {
    const [h, t] = await Promise.all([
      api.health(),
      api.tools().catch(() => null)
    ])
    health.value = h
    tools.value = t
  } catch (e) {
    depsErr.value = e.message || '依赖状态读取失败'
  } finally {
    depsLoading.value = false
  }
}

/* ---- 自定义确认框（promise 式，复用 SettingsView 的安装确认文案） ---- */
// R4-F-08：与 WorkbenchView 同款单槽位守卫（R3-P2-04 同类）：第二次并发
// 调用直接按取消结算，不覆盖第一次的 resolve。
const confirmState = ref(null)
const confirmSlot = createConfirmSlot()
function askConfirm({ title, body = '', confirmLabel = '确定', danger = false }) {
  if (confirmSlot.hasPending) return Promise.resolve(false)
  confirmState.value = { title, body, confirmLabel, danger }
  return confirmSlot.ask()
}
function resolveConfirm(ok) {
  confirmState.value = null
  confirmSlot.settle(ok)
}

async function install() {
  const ok = await askConfirm({
    title: '一键安装缺失依赖',
    body: '将通过 WinGet 联网安装缺少的 Wireshark 或 FFmpeg，并接受对应软件包协议。继续安装？',
    confirmLabel: '开始安装', danger: true
  })
  if (!ok) return
  installing.value = true
  installMsg.value = ''
  installErr.value = ''
  window.nsh?.postMessage?.('install-busy')
  try {
    tools.value = await api.installTools()
    await loadDeps()
    installMsg.value = Object.values(tools.value?.tools || {})
      .every(t => t.available) ? '分析工具已全部就绪' : '请检查尚未识别的工具路径'
  } catch (e) {
    installErr.value = e.response?.data?.detail || e.message || '安装失败'
  } finally {
    window.nsh?.postMessage?.('install-idle')
    installing.value = false
  }
}

async function runSample() {
  if (sampleRunning.value) return
  sampleRunning.value = true
  sampleErr.value = ''
  try {
    sampleTaskId.value = await startSampleAnalysis()
    markDone()
    router.push({ name: 'task', params: { id: sampleTaskId.value } })
  } catch (e) {
    sampleErr.value = e.message || '示例分析失败'
  } finally {
    sampleRunning.value = false
  }
}

onMounted(() => { loadDeps() })
</script>

<style scoped>
.onboarding { max-width: 760px; }
.ob-head h1 { font-size: 20px; margin: 4px 0 6px; }
.ob-sub { color: var(--text-3); margin: 0 0 16px; }
.ob-steps { display: flex; gap: 8px; list-style: none; margin: 0 0 16px; padding: 0; }
.ob-steps li { flex: 1; display: flex; align-items: center; gap: 8px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; color: var(--text-3); font-size: 12px; background: var(--surface); }
.ob-steps li.on { color: var(--text); border-color: var(--color-data-primary); font-weight: 600; }
.ob-steps li.done { color: var(--text-2); }
.ob-step-num { display: grid; place-items: center; width: 20px; height: 20px; border-radius: 50%; background: var(--surface-2); font-size: 11px; flex: none; }
.ob-steps li.on .ob-step-num { background: var(--color-data-primary); color: #fff; }
.ob-card { margin-bottom: 16px; }
.ob-points { margin: 0 0 16px; padding-left: 18px; display: grid; gap: 8px; line-height: 1.6; }
.ob-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 16px; }
.ob-muted { color: var(--text-3); font-size: 12px; }
.ob-deps { list-style: none; margin: 0 0 12px; padding: 0; display: grid; gap: 8px; }
.ob-dep { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px; }
.ob-dep-name { font-weight: 600; min-width: 64px; }
.ob-dep-role { color: var(--text-3); font-size: 12px; flex: 1; }
.ob-dep-path { color: var(--text-3); width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ob-warn { border: 1px solid var(--line-2); border-left-width: 3px; border-radius: 8px; padding: 10px 12px; margin: 12px 0; display: grid; gap: 4px; line-height: 1.6; }
.ob-warn.critical { border-left-color: var(--critical); }
.ob-warn.warning { border-left-color: var(--warning); }
.ob-ok { color: var(--ok); }
.ob-manual ul { margin: 8px 0; padding-left: 18px; display: grid; gap: 4px; }
</style>
