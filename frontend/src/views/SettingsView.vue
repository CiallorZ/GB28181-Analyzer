<script setup>
import InterfacePreferences from '../components/InterfacePreferences.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import { inject, ref, computed, nextTick, onMounted } from 'vue'
import { api } from '../api/client'
import PageNav from '../components/PageNav.vue'

const health = ref(null)
const rules = ref([])
const err = ref('')
// 对外监听警告：后端同步在 /health 加 external_listen 与 security_warning，缺失即隐藏。
const externalListen = computed(() => Boolean(health.value?.external_listen))
const securityWarning = computed(() => health.value?.security_warning || '')
const storagePolicy = ref(null)
const auditEntries = ref(null) // null = 审计区尚未加载出数据（加载失败时显示错误文案，不静默隐藏）
const auditError = ref(false) // 审计接口不可用时为 true，审计区显示明确错误文案

/* ---- 自定义确认框（promise 式，替代原生 confirm()） ---- */
const confirmState = ref(null)
let confirmResolve = null
function askConfirm({ title, body = '', confirmLabel = '确定', danger = false }) {
  return new Promise((resolve) => {
    confirmResolve = resolve
    confirmState.value = { title, body, confirmLabel, danger }
  })
}
function resolveConfirm(ok) {
  confirmState.value = null
  confirmResolve?.(ok)
  confirmResolve = null
}

async function loadStoragePolicy() {
  try {
    const usage = await api.storageUsage()
    storagePolicy.value = usage?.policy || null
  } catch { storagePolicy.value = null }
}

async function loadAudit() {
  // 审计接口真实路径是 /api/v1/tasks/storage/audit（tasks 路由前缀 /tasks），
  // 走 client.js 的统一 axios 实例，失败时按统一错误体翻译，不静默隐藏。
  auditError.value = false
  try {
    const data = await api.storageAudit()
    const items = Array.isArray(data) ? data : (data.items || data.entries || data.audit || [])
    auditEntries.value = Array.isArray(items) ? items : []
  } catch (e) {
    console.warn('审计接口不可用', e)
    auditEntries.value = null
    auditError.value = true
  }
}

function fmtAuditTime(e) {
  const v = e.time || e.timestamp || e.created_at
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString('zh-CN')
}

function fmtAuditAction(e) {
  // 审计条目形如 {time, trigger: auto/manual/delete-all, task_id, reason, removed, freed_mb}
  const trigger = { auto: '自动清理', manual: '手动清理', 'delete-all': '清空全部存储' }[e.trigger] || e.trigger || '清理'
  const parts = [trigger]
  if (e.task_id) parts.push('任务 #' + e.task_id)
  if (e.reason) parts.push(e.reason)
  if (e.removed !== undefined && e.removed !== null) parts.push('清理 ' + e.removed + ' 项')
  if (e.freed_mb) parts.push('释放 ' + e.freed_mb + ' MB')
  return parts.join(' · ')
}

const usageStats = computed(() => {
  const u = storagePolicy.value?.usage
  if (!u) return { total: null, db: null, logs: null, media: null, max_mb: null }
  return { total: u.total_mb ?? null, db: u.database_mb ?? null, logs: u.logs_mb ?? null, media: u.media_mb ?? null, max_mb: u.max_mb ?? null }
})
const maxStorageMB = computed(() => storagePolicy.value?.max_mb ?? usageStats.value.max_mb ?? 2048)

const usagePct = computed(() => {
  if (usageStats.value.total === null || usageStats.value.total === undefined) return 0
  return Math.min(100, Math.round((usageStats.value.total / maxStorageMB.value) * 100))
})
const usageState = computed(() => (usagePct.value >= 85 ? 'warn' : 'ok'))

const showStorage = computed(() => {
  const p = storagePolicy.value
  if (p) return true
  return usageStats.value.total !== null && usageStats.value.total !== undefined
})
const showAudit = computed(() => Array.isArray(auditEntries.value) && auditEntries.value.length > 0)

const autoCleanup = computed(() => ({
  enabled: storagePolicy.value?.auto_cleanup_enabled ?? false,
  days: storagePolicy.value?.retention_days ?? null,
  deleteAll: storagePolicy.value?.delete_all ?? false,
}))

const purging = ref(false)
const purgeNotice = ref('')
const purgeNoticeState = ref('')
const clearingAll = ref(false)

async function purgeStorage() {
  purgeNotice.value = ''
  purgeNoticeState.value = ''
  if (purging.value) return
  purging.value = true
  try {
    const res = await api.purgeStorage({})
    purgeNotice.value = '已清理 ' + (res?.removed ?? 0) + ' 项，释放 ' + (res?.freed_mb ?? 0) + ' MB。'
    purgeNoticeState.value = 'ok'
    loadStoragePolicy()
    loadAudit()
  } catch (e) {
    purgeNotice.value = '清理失败：' + (e?.message || '未知错误')
    purgeNoticeState.value = 'err'
  } finally {
    purging.value = false
  }
}

async function clearAllStorage() {
  const ok = await askConfirm({
    title: '清空全部存储',
    body: '将删除全部任务数据与存储文件（不可恢复）。继续吗？',
    confirmLabel: '清空全部',
    danger: true,
  })
  if (!ok) return
  purgeNotice.value = ''
  purgeNoticeState.value = ''
  clearingAll.value = true
  try {
    const res = await api.clearAllStorage({})
    purgeNotice.value = '已清空全部存储：删除 ' + (res?.removed ?? 0) + ' 项，释放 ' + (res?.freed_mb ?? 0) + ' MB。'
    purgeNoticeState.value = 'ok'
    loadStoragePolicy()
    loadAudit()
  } catch (e) {
    purgeNotice.value = '清空失败：' + (e?.message || '未知错误')
    purgeNoticeState.value = 'err'
  } finally {
    clearingAll.value = false
  }
}

async function loadHealth() {
  try {
    health.value = await api.health()
  } catch (e) {
    err.value = e.message
  }
}
async function loadRules() {
  try {
    rules.value = await api.rules()
  } catch (e) {
    err.value = e.message
  }
}

const tabs = [
  { key: 'general', label: '常规', icon: 'gear' },
  { key: 'analysis', label: '解析规则', icon: 'rules' },
  { key: 'paths', label: '工具路径', icon: 'tools' },
  { key: 'storage', label: '存储', icon: 'storage' },
  { key: 'advanced', label: '高级', icon: 'advanced' },
]

const activeTab = ref('general')
const showAllRules = ref(false)

const installedRules = computed(() => rules.value.filter(r => r.implemented))
const pendingRules = computed(() => rules.value.filter(r => !r.implemented))
const visibleRules = computed(() => showAllRules.value ? rules.value : rules.value.slice(0, 8))
const hasMoreRules = computed(() => rules.value.length > 8)

const storageMode = computed(() => ({
  database: storagePolicy.value?.database ?? 'sqlserver',
  media: storagePolicy.value?.media ?? 'filesystem',
}))

const { appearance, chooseAppearance } = inject('workspaceAppearance')

const tools = ref([])
const toolProbe = ref({})
const missingDeps = computed(() => tools.value.filter(t => !toolProbe.value[t.key]?.ok))
const probing = ref(false)
const probeError = ref('')
const configuringTool = ref(null)
const configureError = ref('')
const installing = ref(false)
const installNotice = ref('')
const installNoticeState = ref('')

async function loadTools() {
  try {
    tools.value = await api.toolPaths()
  } catch (e) {
    probeError.value = e.message
    tools.value = []
  }
}

async function probeTools() {
  probing.value = true
  probeError.value = ''
  try {
    toolProbe.value = await api.toolProbe()
  } catch (e) {
    probeError.value = e.message
  } finally {
    probing.value = false
  }
}

async function installMissingDeps() {
  installing.value = true
  installNotice.value = ''
  installNoticeState.value = ''
  try {
    const res = await api.installDeps()
    installNotice.value = '已开始后台安装（任务 #' + res.task_id + '），请稍后在任务列表查看安装进度。'
    installNoticeState.value = 'ok'
  } catch (e) {
    installNotice.value = '安装请求失败：' + (e?.message || '未知错误')
    installNoticeState.value = 'err'
  } finally {
    installing.value = false
  }
}

function openToolConfigure(key) {
  configuringTool.value = key
  configureError.value = ''
}

async function saveToolPath(item) {
  configureError.value = ''
  try {
    await api.setToolPath(item.key, { path: item.path })
    configuringTool.value = null
    await probeTools()
  } catch (e) {
    configureError.value = e.message
  }
}

async function clearToolPath(item) {
  configureError.value = ''
  try {
    await api.setToolPath(item.key, { path: '' })
    item.path = ''
    configuringTool.value = null
    await probeTools()
  } catch (e) {
    configureError.value = e.message
  }
}

const taskErrorId = ref(null)
const taskError = ref('')

onMounted(async () => {
  await Promise.all([loadHealth(), loadRules(), loadTools(), probeTools(), loadStoragePolicy(), loadAudit()])
  const params = new URLSearchParams(location.search)
  const q = params.get('taskError')
  if (q) {
    taskErrorId.value = q
    taskError.value = '任务 #' + q + ' 未找到，请检查任务链接或重新从历史任务中选择。'
  }
})
</script>

<template>
  <div class="page settings-page">
    <PageNav title="设置" :back="{ label: '返回工作台', to: '/' }">
      <template #description>
        <p class="muted">解析规则、外部工具与存储策略都在这里配置。</p>
      </template>
    </PageNav>

    <div v-if="taskError" class="alert alert-error" role="alert">
      <strong>任务未找到。</strong>
      <span :detail="`任务 #${taskErrorId} 不存在或链接有误，请检查链接或从历史任务中选择。`">{{ taskError }}</span>
    </div>

    <div v-if="err" class="alert alert-error" role="alert">{{ err }}</div>

    <div class="settings-layout">
      <nav class="settings-tabs" aria-label="设置分类">
        <button v-for="tab in tabs" :key="tab.key" type="button" class="settings-tab" :class="{ active: activeTab === tab.key }" :aria-selected="activeTab === tab.key" :aria-controls="'settings-panel-' + tab.key" @click="activeTab = tab.key">
          <span class="settings-tab-icon" aria-hidden="true">{{ tab.icon === 'gear' ? '⚙' : tab.icon === 'rules' ? '§' : tab.icon === 'tools' ? '⌘' : tab.icon === 'storage' ? '▣' : '✦' }}</span>
          <span class="settings-tab-label">{{ tab.label }}</span>
        </button>
      </nav>

      <div class="settings-panels">
        <section v-if="activeTab === 'general'" class="card settings-panel" role="tabpanel" id="settings-panel-general" aria-label="常规">
          <h2>常规</h2>
          <InterfacePreferences :appearance="appearance" @choose-appearance="chooseAppearance" />
          <div class="settings-block">
            <h3>服务状态</h3>
            <dl v-if="health" class="kv">
              <dt>版本</dt>
              <dd>{{ health.version }}</dd>
              <dt>数据库</dt>
              <dd>{{ health.database }}</dd>
              <dt>日志目录</dt>
              <dd>{{ health.log_path || '—' }}</dd>
            </dl>
            <p v-else class="muted">正在加载服务状态…</p>
          </div>
          <div v-if="externalListen" class="alert alert-warn" role="alert">
            <strong>对外监听已启用。</strong>
            <span>{{ securityWarning || '后端正在对外监听，局域网内其他设备可访问。请确认这是有意为之。' }}</span>
          </div>
        </section>

        <section v-if="activeTab === 'analysis'" class="card settings-panel" role="tabpanel" id="settings-panel-analysis" aria-label="解析规则">
          <h2>解析规则</h2>
          <p class="muted">规则版本决定 SIP / RTP / 媒体解析行为。当前规则库由后端维护，内置规则与版本随版本更新。</p>
          <div class="card-head">
            <h3>规则清单</h3>
            <span class="badge">{{ rules.filter(r => r.implemented).length }} / {{ rules.length }} 已接入</span>
          </div>
          <ul class="rules">
            <li v-for="r in visibleRules" :key="r.id" class="rule">
              <span class="rule-name">{{ r.name }}</span>
              <span :class="['rule-badge', r.implemented ? 'implemented' : 'pending']">
                {{ r.implemented ? '已接入' : '待接入' }}
              </span>
            </li>
          </ul>
          <button v-if="hasMoreRules" type="button" class="linklike" @click="showAllRules = !showAllRules">
            {{ showAllRules ? '收起' : '展开全部 ' + rules.length + ' 条规则' }}
          </button>
        </section>

        <section v-if="activeTab === 'paths'" class="card settings-panel" role="tabpanel" id="settings-panel-paths" aria-label="工具路径">
          <h2>工具路径</h2>
          <p class="muted">按需启用：未检测到的工具不会阻塞已可用的功能，仅影响依赖它的能力。</p>
          <p v-if="missingDeps.length" class="deps-hint" role="status">
            {{ missingDeps.length ? '缺少 ' + missingDeps.map(dep => dep.label).join('、') + '，相关功能受限，可在下方手动指定路径。也可以点“一键安装缺失依赖”通过 WinGet 安装（需要联网）。' : '依赖全部就绪：抓包分析、视频预览与实时采集均可用。' }}
          </p>
          <div class="tool-actions">
            <button type="button" class="btn btn-primary" :disabled="probing" @click="probeTools">
              {{ probing ? '正在检测…' : '重新检测' }}
            </button>
            <button v-if="missingDeps.length" type="button" class="btn" :disabled="installing" @click="installMissingDeps">
              {{ installing ? '正在安装…' : '一键安装缺失依赖' }}
            </button>
          </div>
          <p v-if="probeError" class="alert alert-error" role="alert">{{ probeError }}</p>
          <p v-if="installNotice" class="alert" :class="installNoticeState === 'err' ? 'alert-error' : 'alert-ok'" role="status">{{ installNotice }}</p>
          <ul class="tools">
            <li v-for="item in tools" :key="item.key" class="tool">
              <div class="tool-head">
                <h3>{{ item.label }}</h3>
                <span class="badge" :class="toolProbe[item.key]?.ok ? 'ok' : 'missing'">{{ toolProbe[item.key]?.ok ? '可用' : '缺失' }}</span>
              </div>
              <p class="muted">{{ item.description }}</p>
              <p class="tool-status">
                {{ toolProbe[item.key].ok ? '可用 · ' + (toolProbe[item.key].version || '版本未返回') : '不可用 · ' + toolProbe[item.key].error }}
              </p>
              <p v-if="toolProbe[item.key]?.path" class="tool-path"><span class="label">路径</span> {{ toolProbe[item.key].path }}</p>
              <div class="tool-actions">
                <button type="button" class="btn btn-small" @click="openToolConfigure(item.key)">配置路径</button>
              </div>
              <div v-if="configuringTool === item.key" class="tool-configure">
                <label :for="'tool-path-' + item.key">可执行文件路径</label>
                <input :id="'tool-path-' + item.key" v-model="item.path" type="text" placeholder="例如 C:\Program Files\Wireshark\tshark.exe" autocomplete="off" spellcheck="false" />
                <p v-if="configureError" class="alert alert-error" role="alert">{{ configureError }}</p>
                <div class="tool-configure-actions">
                  <button type="button" class="btn btn-primary btn-small" @click="saveToolPath(item)">保存</button>
                  <button type="button" class="btn btn-small" @click="clearToolPath(item)">清除</button>
                  <button type="button" class="btn btn-small" @click="configuringTool = null">取消</button>
                </div>
              </div>
            </li>
          </ul>
          <p class="tool-help">优先级：手动配置 &gt; 环境变量 &gt; PATH / 打包内置。</p>
        </section>

        <section v-if="activeTab === 'storage'" class="card settings-panel" role="tabpanel" id="settings-panel-storage" aria-label="存储">
          <h2>存储</h2>
          <p class="muted">任务数据与媒体文件均保留在本地；自动清理可按保留天数删除过期任务。</p>
          <div class="settings-block">
            <h3>存储模式</h3>
            <dl class="kv">
              <dt>数据库</dt>
              <dd>{{ storageMode.database }}</dd>
              <dt>媒体</dt>
              <dd>{{ storageMode.media }}</dd>
            </dl>
          </div>
          <div v-if="showStorage" class="settings-block">
            <h3>磁盘占用</h3>
            <div v-if="usageStats.total !== null" class="usage">
              <div class="usage-bar" role="progressbar" :aria-valuenow="usagePct" aria-valuemin="0" aria-valuemax="100">
                <div class="usage-fill" :class="usageState" :style="{ width: usagePct + '%' }" />
              </div>
              <p class="usage-text">{{ usageStats.total }} MB / {{ maxStorageMB }} MB（{{ usagePct }}%）</p>
              <dl class="kv">
                <dt>数据库</dt>
                <dd>{{ usageStats.db ?? '—' }} MB</dd>
                <dt>日志</dt>
                <dd>{{ usageStats.logs ?? '—' }} MB</dd>
                <dt>媒体</dt>
                <dd>{{ usageStats.media ?? '—' }} MB</dd>
              </dl>
            </div>
            <p v-else class="muted">暂无占用数据。</p>
          </div>
          <div class="settings-block">
            <h3>自动清理</h3>
            <p v-if="autoCleanup.enabled" class="muted">已启用：保留最近 {{ autoCleanup.days ?? '—' }} 天任务。</p>
            <p v-else class="muted">未启用自动清理；任务将一直保留，直到手动清理。</p>
          </div>
          <div class="settings-block">
            <h3>清理存储</h3>
            <p class="muted">立即删除过期任务与孤儿文件，释放磁盘空间。</p>
            <div class="tool-actions">
              <button type="button" class="btn btn-primary" :disabled="purging" @click="purgeStorage">
                {{ purging ? '正在清理…' : '立即清理' }}
              </button>
              <button type="button" class="btn btn-danger" :disabled="clearingAll" @click="clearAllStorage">
                {{ clearingAll ? '正在清空…' : '清空全部存储' }}
              </button>
            </div>
            <p v-if="purgeNotice" class="alert" :class="purgeNoticeState === 'err' ? 'alert-error' : 'alert-ok'" role="status">{{ purgeNotice }}</p>
          </div>
          <div v-if="showAudit || auditError" class="settings-block">
            <h3>清理记录</h3>
            <p v-if="auditError" class="alert alert-error" role="alert">审计接口不可用，无法加载清理记录。</p>
            <ul v-else-if="showAudit" class="audit-list">
              <li v-for="(entry, idx) in auditEntries" :key="idx" class="audit-item">
                <span class="audit-time">{{ fmtAuditTime(entry) }}</span>
                <span class="audit-action">{{ fmtAuditAction(entry) }}</span>
              </li>
            </ul>
          </div>
        </section>

        <section v-if="activeTab === 'advanced'" class="card settings-panel" role="tabpanel" id="settings-panel-advanced" aria-label="高级">
          <h2>高级</h2>
          <p class="muted">谨慎操作：以下设置影响全部任务与本地数据。</p>
        </section>
      </div>
    </div>

    <ConfirmDialog :open="!!confirmState" :title="confirmState?.title || ''" :body="confirmState?.body || ''" :confirm-label="confirmState?.confirmLabel || '确定'" :danger="confirmState?.danger || false" @confirm="resolveConfirm(true)" @cancel="resolveConfirm(false)" />
  </div>
</template>

<style scoped>
.settings-page { display: flex; flex-direction: column; gap: 16px; }
.settings-tabs { display: flex; gap: 8px; flex-wrap: wrap; }
.settings-tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
}
.settings-tab.active { border-color: var(--accent); color: var(--accent); background: color-mix(in srgb, var(--accent) 10%, transparent); }
.settings-tab-icon { font-size: 15px; }
.settings-tab-label { font-size: 13px; }
.settings-panel { display: flex; flex-direction: column; gap: 16px; }
.settings-block { display: flex; flex-direction: column; gap: 8px; }
.rules { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.rule { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; }
.rule-name { font-size: 13px; }
.rule-badge { font-size: 12px; padding: 2px 8px; border-radius: 999px; }
.rule-badge.implemented { background: var(--ok-bg); color: var(--ok-text); }
.rule-badge.pending { background: var(--warn-bg); color: var(--warn-text); }
.kv { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; margin: 0; }
.kv dt { color: var(--muted); font-size: 13px; }
.kv dd { margin: 0; font-size: 13px; }
.tools { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 12px; }
.tool { display: flex; flex-direction: column; gap: 8px; padding: 12px; border: 1px solid var(--border); border-radius: 10px; }
.tool-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.tool-head h3 { margin: 0; }
.tool-status { margin: 0; font-size: 13px; }
.tool-path { margin: 0; font-size: 13px; }
.tool-path .label { color: var(--muted); }
.tool-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.tool-configure { display: flex; flex-direction: column; gap: 8px; padding: 10px; border: 1px dashed var(--border); border-radius: 8px; }
.tool-configure label { font-size: 13px; }
.tool-configure input { width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); color: var(--text); }
.tool-configure-actions { display: flex; gap: 8px; }
.tool-help { font-size: 12px; color: var(--muted); }
.deps-hint { font-size: 13px; }
.usage-bar { height: 8px; border-radius: 999px; background: var(--border); overflow: hidden; }
.usage-fill { height: 100%; background: var(--accent); }
.usage-fill.warn { background: var(--warn-text); }
.usage-text { font-size: 13px; color: var(--muted); }
.audit-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.audit-item { display: flex; gap: 12px; font-size: 13px; }
.audit-time { color: var(--muted); }
.settings-layout { display: grid; grid-template-columns: 180px 1fr; gap: 16px; align-items: start; }
.settings-tabs { flex-direction: column; align-items: stretch; gap: 4px; }
.settings-tab { display: flex; align-items: center; gap: 9px; min-height: 38px; }
.settings-tab svg { width: 15px; }
</style>
