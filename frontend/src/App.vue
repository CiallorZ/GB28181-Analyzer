<script setup>
import { ref, onMounted, onUnmounted, computed, watch, provide, defineAsyncComponent, h } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from './api/client'
import { useTaskStore } from './stores/task'
import { useShortcuts } from './utils/useShortcuts'

// R4-F-01：ShortcutsHelp 只在按 ? / 点快捷键入口时才显示，改异步加载，
// 不占首屏静态体积；与 AiPanel 同口径配 errorComponent 与 10 秒超时。
// 不加 v-if：组件常驻挂载才能在关闭时走自身的 focus 恢复分支；
// chunk 仍在启动时后台并行拉取，不阻塞首屏渲染。

// D-07 预算补偿：AsyncLoadError 只在异步失败时用，改异步加载，不占首屏静态体积。
// R5-F-02：它本身是 AiPanel 与 ShortcutsHelp 的 errorComponent，却是裸
// defineAsyncComponent——无 errorComponent、无 timeout，它的 chunk 一旦失败，
// 两个面板的失败态全都渲染不出来。配一个内联的最小 errorComponent（纯文本，
// 不依赖外部 chunk；与 WorkbenchView 的 AsyncLoadErrorInline 同款三行定义，
// 不改回静态 import）与 10 秒超时。
const AsyncLoadErrorInline = {
  render: () => h('p', { class: 'async-loading', role: 'alert' }, '组件加载失败，请刷新页面重试。')
}
const AsyncLoadErrorComp = defineAsyncComponent({
  loader: () => import('./components/AsyncLoadError.vue'),
  errorComponent: AsyncLoadErrorInline, timeout: 10000
})

// M-10：AiPanel 是裸异步组件，chunk 失败时面板空白；补 errorComponent 与 10 秒超时。
const AiPanel = defineAsyncComponent({
  loader: () => import('./components/AiPanel.vue'),
  errorComponent: AsyncLoadErrorComp, timeout: 10000
})
const ShortcutsHelp = defineAsyncComponent({
  loader: () => import('./components/ShortcutsHelp.vue'),
  errorComponent: AsyncLoadErrorComp, timeout: 10000
})
const store = useTaskStore()
const route = useRoute()
const router = useRouter()
const aiPanelMounted = ref(store.aiPanelOpen)
watch(() => store.aiPanelOpen, (open) => {
  // 首次打开才下载会诊面板；之后保留组件，关闭抽屉不丢失报告和追问。
  if (open) aiPanelMounted.value = true
}, { immediate: true })
const aiFocusByPage = { sip: 'sip', media: 'media', packets: 'packet', diagnostics: 'field', insight: 'general', 'session-detail': 'sip' }
function openPageConsultation() {
  store.openAiPanel(aiFocusByPage[route.name] || 'general')
}

const savedAppearance = document.documentElement.dataset.appearance
const appearance = ref(['light', 'dark'].includes(savedAppearance) ? savedAppearance : 'system')
provide('workspaceAppearance', { appearance, chooseAppearance })
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)')
const compactNav = ref(false)
try { compactNav.value = localStorage.getItem('workspace-sidebar') === 'collapsed' } catch { /* 使用默认宽度。 */ }
function toggleSidebar() {
  compactNav.value = !compactNav.value
  try { localStorage.setItem('workspace-sidebar', compactNav.value ? 'collapsed' : 'expanded') } catch { /* 仍可在当前会话折叠。 */ }
}
const helpOpen = ref(false)
useShortcuts({
  router,
  store,
  onToggleSidebar: toggleSidebar,
  onToggleHelp: () => { helpOpen.value = !helpOpen.value },
  isHelpOpen: () => helpOpen.value
})
const taskLinks = [
  ['diagnostics', 'warning', '分析结论'],
  ['sip', 'signal', 'SIP 信令'],
  ['media', 'wave', '媒体分析'],
  ['packets', 'file', '原始报文']
]
const health = ref(null)
const healthError = ref(false)
// 运行依赖状态只读下发给首页导入区：导入前指引（走查第 2 项）用同一份
// /health 数据，不再让导入区另打一份健康检查；取不到时导入区自行补取。
provide('workspaceHealth', { health, healthError })

// 状态栏引擎状态点开是依赖详情浮层（F2），不是跳页。浮层只展示
// 健康检查已返回的数据；未返回时显示“尚未接线”占位，不编造数据。
const depPopoverOpen = ref(false)
const depDefs = [
  { key: 'tshark', label: 'TShark', role: '信令与报文解析' },
  { key: 'capinfos', label: 'Capinfos', role: '抓包概要统计' },
  { key: 'dumpcap', label: 'Dumpcap', role: '本机网卡实时采集' },
  { key: 'ffmpeg', label: 'FFmpeg', role: '视频重建与转码' },
  { key: 'ffprobe', label: 'FFprobe', role: '编码参数探测' }
]
function toggleDepPopover() { depPopoverOpen.value = !depPopoverOpen.value }
function closeDepPopoverOnEsc(event) {
  if (event.key === 'Escape') depPopoverOpen.value = false
}

function applyTheme() {
  const root = document.documentElement
  root.dataset.appearance = appearance.value
  const next = appearance.value === 'system' ? (systemTheme.matches ? 'dark' : 'light') : appearance.value
  if (root.dataset.theme === next) return
  root.classList.add('changing-appearance')
  root.dataset.theme = next
  // Commit the new palette before restoring hover and focus transitions.
  void root.offsetWidth
  root.classList.remove('changing-appearance')
  window.dispatchEvent(new CustomEvent('alma-theme-changed', { detail: next }))
}

function chooseAppearance() {
  try { localStorage.setItem('appearance', appearance.value) } catch { /* 存储不可用时仅在当前窗口应用。 */ }
  applyTheme()
}

const engine = computed(() => {
  if (healthError.value) return ['服务离线', 'bad']
  if (!health.value) return ['正在连接', 'waiting']
  const tools = health.value.dependencies || {}
  if (!tools.tshark) return ['缺少 TShark', 'bad']
  if (!tools.ffmpeg || !tools.ffprobe) return ['分析可用 · 无视频预览', 'partial']
  if (!tools.capinfos) return ['分析可用 · 缺少 Capinfos', 'partial']
  if (!tools.dumpcap) return ['分析可用 · 实时采集不可用', 'partial']
  return ['分析引擎就绪', 'ok']
})

const task = computed(() => store.task)
// 顶栏任务 chip 只在当前路由确认有任务上下文时显示：链接自带 ?task，
// 或是任务详情路由（/tasks/:id）。其他路由上 store 里残留的旧任务不显示，
// 避免用户误以为当前页属于那个任务。
const showTaskChip = computed(() =>
  Boolean(task.value) && (route.query.task != null || route.name === 'task'))
const globalBusy = computed(() => store.activeCount > 0 || store.isAnalyzing)

function setNativeBusy(busy) {
  window.nsh?.postMessage?.(busy ? 'analysis-busy' : 'analysis-idle')
}

watch(globalBusy, (active) => {
  document.title = active
    ? '分析中 · GB28181 Analyzer'
    : 'GB28181 Analyzer · 视联网分析工作台'
  setNativeBusy(active)
}, { immediate: true })

function guardUnload(event) {
  if (!globalBusy.value) return
  event.preventDefault()
  event.returnValue = ''
}

let healthRequest = 0
let appUnmounted = false
async function loadHealth() {
  const request = ++healthRequest
  try {
    const value = await api.health()
    if (request !== healthRequest || appUnmounted) return
    health.value = value
    healthError.value = false
  } catch {
    if (request === healthRequest && !appUnmounted) healthError.value = true
  }
}

watch(() => [route.name, store.currentTaskId], ([name, id]) => {
  if (name && id && !store.task && name !== 'task' && name !== 'session-detail') {
    store.loadTask(id).catch(() => {})
  }
}, { immediate: true })

let healthTimer = null
let activeTimer = null

async function pollHealth() {
  await loadHealth()
  if (!appUnmounted) healthTimer = setTimeout(pollHealth, 30000)
}

async function pollActive() {
  await store.refreshActive()
  if (!appUnmounted) activeTimer = setTimeout(pollActive, 5000)
}

onMounted(() => {
  systemTheme.addEventListener('change', applyTheme)
  window.addEventListener('beforeunload', guardUnload)
  window.addEventListener('keydown', closeDepPopoverOnEsc)
  applyTheme()
  // Schedule the next request only after the previous one settles. This avoids
  // overlapping slow requests and prevents older responses winning the race.
  pollHealth()
  pollActive()
})

onUnmounted(() => {
  appUnmounted = true
  healthRequest++
  systemTheme.removeEventListener('change', applyTheme)
  window.removeEventListener('beforeunload', guardUnload)
  window.removeEventListener('keydown', closeDepPopoverOnEsc)
  // 不清的话热更新会累积多个定时器，反复打健康检查
  if (healthTimer) { clearTimeout(healthTimer); healthTimer = null }
  if (activeTimer) { clearTimeout(activeTimer); activeTimer = null }
  setNativeBusy(false)
})
</script>

<template>
  <div class="app" :class="{ compact: compactNav }">
    <!-- 顶栏 -->
    <header class="bar">
      <div class="bar-in">
        <router-link to="/" class="brand" title="返回工作台">
          <img src="/brand/analyzer.svg" alt="" class="brand-logo" />
          <div class="brand-txt">
            <div class="brand-name">GB28181 Analyzer</div>
            <div class="brand-desc">视联网分析工作站</div>
          </div>
        </router-link>

        <router-link class="bar-task" v-if="showTaskChip" :to="{name: 'task', params: {id: task.id}}" title="打开当前任务">
          <span class="bt-id mono">#{{ task.id }}</span>
          <span class="badge" :class="{
            ok: task.status === 'completed',
            brand: task.status === 'analyzing',
            critical: task.status === 'failed',
            unknown: ['pending','cancelled'].includes(task.status)
          }">
            {{ { pending:'待分析', analyzing:'分析中', completed:'已完成',
                failed:'失败', cancelled:'已取消' }[task.status] }}
          </span>
          <span class="bt-name truncate">{{ task.file?.filename || task.name }}</span>
        </router-link>

        <div class="spacer"></div>

        <div class="bar-act">
          <select class="appearance" v-model="appearance" @change="chooseAppearance" aria-label="外观模式">
            <option value="system">跟随系统</option><option value="light">浅色</option><option value="dark">深色</option>
          </select>

          <router-link to="/settings" class="nav-setting" aria-label="设置" title="设置"><AppIcon name="settings" /></router-link>
        </div>
      </div>
    </header>

    <aside class="sidebar">
      <button class="sidebar-toggle" type="button" :aria-expanded="!compactNav" aria-controls="workspace-nav"
              :title="compactNav ? '展开导航' : '折叠导航'" @click="toggleSidebar">
        <AppIcon :name="compactNav ? 'forward' : 'back'" /><span>{{ compactNav ? '展开导航' : '折叠导航' }}</span>
      </button>
      <nav id="workspace-nav" aria-label="主导航">
        <div class="nav-group">
          <span class="nav-heading">工作空间</span>
          <router-link to="/" :class="{ current: route.name === 'task' }" title="工作台"><AppIcon name="home" /><span>工作台</span></router-link>
          <router-link to="/tasks" title="历史任务"><AppIcon name="history" /><span>历史任务</span></router-link>
        </div>
        <div class="nav-group">
          <span class="nav-heading">当前任务</span>
          <router-link v-if="store.currentTaskId" :to="{ name: 'insight', query: { task: store.currentTaskId } }"
                       :class="{ current: route.name === 'insight' }"
                       title="智能洞察" aria-label="智能洞察"><AppIcon name="codec" /><span>智能洞察</span></router-link>
          <span v-else class="nav-disabled" aria-disabled="true" title="智能洞察 · 请先选择分析任务">
            <AppIcon name="codec" /><span>智能洞察</span>
          </span>
          <template v-for="[name, icon, label] in taskLinks" :key="name">
            <router-link v-if="store.currentTaskId" :to="{ name, query: { task: store.currentTaskId } }"
                         :class="{ current: route.name === name || (name === 'sip' && route.name === 'session-detail') }"
                         :title="label" :aria-label="label"><AppIcon :name="icon" /><span>{{ label }}</span></router-link>
            <span v-else class="nav-disabled" aria-disabled="true" :title="label + ' · 请先选择分析任务'">
              <AppIcon :name="icon" /><span>{{ label }}</span>
            </span>
          </template>
        </div>
        <div class="nav-group">
          <span class="nav-heading">辅助分析</span>
          <router-link to="/compare" :class="{ current: route.path.startsWith('/compare/') }" title="双包对比"><AppIcon name="compare" /><span>双包对比</span></router-link>
          <button type="button" class="ai-nav" :class="{ current: store.aiPanelOpen }" title="DeepSeek 会诊（任务级：覆盖当前任务全部会话）"
                  :aria-expanded="store.aiPanelOpen" data-cue="confirm" @click="openPageConsultation">
            <img src="/brand/deepseek.svg" alt="" width="16" height="16"><span>DeepSeek 会诊</span>
          </button>
        </div>
      </nav>
    </aside>

    <main class="main">
      <router-view v-slot="{ Component }">
        <!--
          路由切换动画：不用 mode="out-in"。
          out-in 会串行等待离场动画的 transitionend，而标签页在后台时
          合成器被节流、transitionend 可能迟迟不触发，页面就停在离场态
          变成空白。默认的同时切换让新页面立即挂载，动画只作叠加效果。
        -->
        <transition name="route-slide">
          <div class="route-surface" :key="JSON.stringify([route.path, route.query.task])"><component :is="Component" /></div>
        </transition>
      </router-view>
    </main>

    <footer class="status-bar" aria-label="工作区状态">
      <div class="dep-popover-wrap">
        <button type="button" class="dep" :class="engine[1]" :aria-expanded="depPopoverOpen"
                aria-controls="dep-popover" :title="engine[0] + ' · 点击查看依赖详情'" @click="toggleDepPopover">
          <i></i>{{ engine[0] }}
        </button>
        <div v-if="depPopoverOpen" id="dep-popover" class="dep-popover" role="dialog" aria-label="运行依赖详情">
          <div class="dep-pop-head">
            <strong>运行依赖</strong>
            <span v-if="health?.status" class="badge" :class="health.status === 'ok' ? 'ok' : 'warning'">{{ health.status === 'ok' ? '正常' : '降级' }}</span>
            <button type="button" class="btn xs" @click="depPopoverOpen = false">关闭</button>
          </div>
          <ul v-if="health?.dependencies" class="dep-list">
            <li v-for="dep in depDefs" :key="dep.key">
              <span>{{ dep.label }}<small>{{ dep.role }}</small></span>
              <span class="badge" :class="health.dependencies[dep.key] ? 'ok' : 'critical'">{{ health.dependencies[dep.key] ? '可用' : '缺失' }}</span>
            </li>
          </ul>
          <p v-else class="dep-empty">依赖详情尚未接线——健康检查暂未返回数据，请稍候再试。</p>
          <p v-if="health?.version" class="dep-meta">版本 v{{ health.version }}<template v-if="health.disk_free_mb != null"> · 磁盘剩余 {{ health.disk_free_mb }} MB</template></p>
        </div>
      </div>
      <span v-if="health?.dependencies" class="tool-status">TShark {{ health.dependencies.tshark ? '可用' : '缺失' }} · FFmpeg {{ health.dependencies.ffmpeg ? '可用' : '缺失' }}</span>
      <span v-if="task" class="status-task">任务 #{{ task.id }}<template v-if="task.stage"> · {{ task.stage }}</template></span>
      <span class="spacer"></span>
      <span v-if="health?.version" class="version">v{{ health.version }}</span>
      <button type="button" class="shortcut-entry" :aria-expanded="helpOpen"
              title="键盘快捷键（?）" aria-label="打开键盘快捷键速查" @click="helpOpen = true">
        <kbd>?</kbd><span>快捷键</span>
      </button>
    </footer>

    <ShortcutsHelp v-model:open="helpOpen" />

    <AiPanel v-if="aiPanelMounted" :key="store.currentTaskId" :open="store.aiPanelOpen"
             @update:open="v => v ? store.openAiPanel() : store.closeAiPanel()" />
  </div>
</template>

<style scoped>
.app {
  --sidebar-width: 184px;
  min-height: 100dvh;
  background: var(--bg);
  display: grid;
  grid-template: var(--app-header-height) 1fr var(--status-height) / var(--sidebar-width) minmax(0, 1fr);
}
.app.compact { --sidebar-width: 56px; }
.bar, .status-bar { grid-column: 1 / -1; position: sticky; background: var(--bg-2); z-index: 100; }
.bar { top: 0; border-bottom: 1px solid var(--line); }
.bar-in, .brand, .bar-task, .bar-act, .status-bar { display: flex; align-items: center; }
.bar-in { height: 100%; padding-inline: var(--space-4); gap: var(--space-5); }
.brand, .bar-task, .bar-act { gap: var(--space-2); }
.brand { flex: none; color: var(--text); }
.brand-logo { width: 24px; height: 24px; }
.brand-name { font-weight: 600; font-size: var(--fs-h); }
.brand-txt { display: flex; align-items: baseline; gap: 14px; }
.brand-desc { font-size: var(--fs-xs); color: var(--text-3); }
.bar-task { min-width: 0; color: var(--text-2); font-size: var(--fs-sm); }
.bar-task .badge { white-space: nowrap; }
.spacer { margin-left: auto; }
.version { flex: none; }
.bar-act { flex: none; }
.appearance, .nav-setting {
  background: var(--bg-input); color: var(--text);
  border: 1px solid var(--line); border-radius: var(--radius-sm);
  padding: 4px 8px; height: 30px;
}
.nav-setting { display: grid; place-items: center; min-width: var(--control-height); }
.sidebar :is(a, button), .nav-setting {
  transition: background-color var(--dur) var(--ease), color var(--dur) var(--ease), border-color var(--dur) var(--ease);
}
.sidebar {
  grid-column: 1; grid-row: 2; position: sticky; top: var(--app-header-height);
  height: calc(100dvh - var(--app-header-height) - var(--status-height));
  background: var(--bg-2); border-right: 1px solid var(--line);
  overflow: auto; padding: var(--space-2);
}
.sidebar :is(a, button, .nav-disabled) {
  display: flex; align-items: center; gap: var(--space-2); min-height: 34px;
  width: 100%; padding: 4px 10px; border: 0; border-inline-start: 3px solid transparent;
  border-radius: var(--radius-sm); background: transparent; color: var(--text-2);
  text-align: start; font: inherit; font-size: var(--fs-body); white-space: nowrap;
}
/* 图标激活反馈：当前页图标描边加粗（字重 650 附近取 2px），不另出填充版；
   按下时图标缩到 0.96、150ms ease-out（.app-icon 自带 transition）。 */
.sidebar :is(.current, .router-link-exact-active) .app-icon { stroke-width: 2; }
.sidebar :is(a, button):active:not(:disabled) .app-icon { transform: scale(.96); }
.nav-setting:active:not(:disabled) { transform: scale(.96); }
.nav-setting { transition: background-color var(--dur) var(--ease), color var(--dur) var(--ease), border-color var(--dur) var(--ease), transform 150ms ease-out; }
.sidebar .app-icon { flex: none; width: 16px; height: 16px; }
.sidebar :is(a, button):hover { background: var(--surface-3); text-decoration: none; }
.sidebar :is(.current, .router-link-exact-active) { color: var(--brand-lt); background: var(--bg-selected); border-inline-start-color: var(--color-data-primary); }
.sidebar .nav-disabled { opacity: .55; }
.sidebar .ai-nav { color:var(--ds-lt); background:var(--ds-soft); }
.nav-group { padding-block: 8px; border-top: 1px solid var(--line); }
.nav-heading { display: block; padding: 4px 13px; color: var(--text-4); font-size: var(--fs-xs); }
.compact .sidebar :is(.nav-heading, a span, button span, .nav-disabled span) {
  position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
}
.compact .sidebar :is(a, button, .nav-disabled) { padding-inline: 8px; }
.main { grid-column: 2; grid-row: 2; min-width: 0; }
.status-bar { bottom: 0; min-width: 0; gap: var(--space-4); padding-inline: var(--space-4); border-top: 1px solid var(--line); font-size: var(--fs-xs); color: var(--text-3); overflow: visible; white-space: nowrap; }
.dep { display: flex; align-items: center; gap: 6px; color: var(--text-2); background: transparent; border: 0; font: inherit; font-size: inherit; min-height: 28px; padding: 0 4px; border-radius: var(--radius-xs); cursor: pointer; }
.dep i { width: 6px; height: 6px; border-radius: 50%; background: var(--unknown); flex: none; }
.dep.ok i { background: var(--ok); }
.dep.bad i { background: var(--critical); }
.dep.partial i { background: var(--warning); }
.dep-popover-wrap { position: relative; display: flex; align-items: center; }
.dep-popover {
  position: absolute; left: 0; bottom: calc(var(--status-height) + var(--space-2));
  width: min(320px, 90vw);
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lift); padding: var(--space-3) var(--space-4);
  z-index: 200; text-align: start; white-space: normal; line-height: 1.5; color: var(--text-2);
}
.dep-pop-head { display: flex; align-items: center; gap: var(--space-2); font-size: var(--fs-body); color: var(--text); }
.dep-pop-head .btn { margin-left: auto; }
.dep-list { list-style: none; margin-top: var(--space-2); }
.dep-list li { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); padding: 6px 0; border-top: 1px solid var(--line); font-size: var(--fs-body); }
.dep-list li small { display: block; font-size: var(--fs-xs); color: var(--text-3); }
.dep-empty, .dep-meta { margin-top: var(--space-2); font-size: var(--fs-sm); color: var(--text-3); }
.status-task { overflow: hidden; text-overflow: ellipsis; }
.shortcut-entry {
  display: inline-flex; align-items: center; gap: 5px; flex: none;
  height: 22px; padding: 0 7px; margin-left: 2px;
  border: 1px solid var(--line-2); border-radius: var(--radius-xs);
  background: var(--surface-2); color: var(--text-3);
  font: inherit; font-size: 10.5px; cursor: pointer;
}
.shortcut-entry:hover { color: var(--text); border-color: var(--line-strong); background: var(--surface-3); }
.shortcut-entry kbd {
  font-family: var(--font-mono); font-size: 10px; line-height: 1;
  padding: 1px 4px; border-radius: 3px;
  background: var(--surface); border: 1px solid var(--line);
}
@media (max-width: 720px) { .shortcut-entry span { display: none; } }
@media (max-width: 1100px) {
  .app { --sidebar-width: 56px; }
  .sidebar :is(.nav-heading, a span, button span, .nav-disabled span) {
    position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
  }
  .sidebar :is(a, button, .nav-disabled) { padding-inline: 8px; }
  .sidebar-toggle { display: none !important; }
  /* 窄屏下品牌副标保留显示：允许换行，短副标与英文名并排或上下排布 */
  .brand-txt { flex-wrap: wrap; gap: 2px 10px; }
}
@media (max-width: 900px) {
  /* 顶栏增高到 88px 后品牌区改上下两行，短副标保留显示，不只剩英文名 */
  .brand-txt { flex-direction: column; align-items: flex-start; gap: 0; }
  .brand-desc { display: block; }
}
@media (max-width: 640px) {
  .bar-in { padding-inline: 8px; gap: 8px; }
  .bar-task, .tool-status { display: none; }
}
.route-surface { min-width:0; }
/* 路由切换：进入 250ms ease-out（opacity + 4px blur + 8px 上移，页面过渡位移
   取 8px），退出 150ms、比进入短（opacity + 4px blur + 固定 -12px 上移）。
   只动 opacity / translate / filter，不用 transition: all。仍不同时等离场
   （不用 mode="out-in"，见模板注释：后台标签页 transitionend 可能被节流）。 */
.route-slide-enter-active { transition: opacity 250ms var(--ease-out), translate 250ms var(--ease-out), filter 250ms var(--ease-out); }
.route-slide-leave-active { transition: opacity 150ms var(--ease), translate 150ms var(--ease), filter 150ms var(--ease); }
.route-slide-enter-from { opacity: 0; translate: 0 8px; filter: blur(4px); }
.route-slide-leave-to { opacity: 0; translate: 0 -12px; filter: blur(4px); }
@media (prefers-reduced-motion: reduce) {
  .route-slide-enter-active, .route-slide-leave-active { transition: none; }
  .route-slide-enter-from, .route-slide-leave-to { filter: none; }
}
.sidebar { background: var(--bg-2); padding: 10px 8px; }
.nav-group { border-top:0; padding-block:9px; }
.nav-heading { font-weight:600; font-size:11px; padding-block:3px 8px; }
.sidebar :is(a,button,.nav-disabled) { min-height:36px; margin-bottom:2px; }
.sidebar :is(.current,.router-link-exact-active) { background:var(--bg-selected); color:var(--brand-lt); border-inline-start-color:var(--color-data-primary); font-weight:650; }
.brand-name { letter-spacing:-.03em; }.bar .brand-logo { width:28px;height:28px; }
.bar { box-shadow:0 1px 6px rgb(0 0 0 / 4%); }
</style>
