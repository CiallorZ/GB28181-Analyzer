<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api/client'
import PageNav from '../components/PageNav.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import { createConfirmSlot } from '../utils/confirmSlot'
import InterfaceState from '../components/InterfaceState.vue'
import { feedback } from '../stores/interface'
import { useTaskStore } from '../stores/task'
import { clearAll, clearTask } from '../utils/taskCache'
import { utcTime } from '../utils/time'

const router = useRouter()
const route = useRoute()
const store = useTaskStore()
const list = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = 20
const pageRevision = ref(0)
const keyword = ref('')
const statusFilter = ref('')
const loading = ref(true)
const err = ref('')
const storage = ref(null)
const purging = ref(false)
const purgeMsg = ref('')
// 任务不存在深链：路由同事经 ?task_error=<id> 传入，本页只负责展示横幅。
const taskErrorId = computed(() => {
  const v = route.query.task_error
  return v == null || v === '' ? null : String(v)
})
// 深链无 ?task：路由同事经 ?task_missing=1 传入，本页展示任务选择空态。
const taskMissing = computed(() => route.query.task_missing === '1')
// 保留策略数字一律取自 GET /storage/usage 的 policy，不再写死。
const keepTasks = computed(() => storage.value?.policy?.keep_tasks ?? 5)
// 后端同步在 usage 里加 purge_preview（下次清理会删的任务）；缺失即隐藏。
const purgePreview = computed(() => {
  const p = storage.value?.purge_preview
  return Array.isArray(p) ? p : []
})
const purgeNotice = ref(null) // 首次出现清理预告时弹一次的告知框内容
const PURGE_NOTICE_KEY = 'gb28181-purge-preview-noticed'
// 预告名单摘要（任务 id 集合）：名单不变时不再重复提示，新增将被清理的
// 任务导致摘要变化时再次提示。
function purgePreviewDigest() {
  return purgePreview.value.map(p => p.task_id).sort((a, b) => a - b).join(',')
}

/* ---- 自定义确认框（promise 式，替代原生 confirm()） ---- */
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

// 历史报文量趋势（走查第 6 项）：从首页移到历史页。只取最近 8 个任务
// 中的已完成任务，与首页旧实现同一口径；失败时显示重试，不挡任务列表。
const trendTasks = ref(null)
const trendError = ref(false)
const trendInspectedId = ref(null)
const trendPoints = computed(() => {
  const tasks = (trendTasks.value || []).filter(task => task.status === 'completed' && task.packet_count != null).slice().reverse()
  const max = Math.max(1, ...tasks.map(task => task.packet_count))
  return tasks.map((task, i) => ({
    task, x: tasks.length === 1 ? 250 : 16 + i * 468 / (tasks.length - 1),
    y: 101 - task.packet_count * 88 / max
  }))
})
const trendInspected = computed(() => trendPoints.value.find(p => p.task.id === trendInspectedId.value) || trendPoints.value.at(-1))
const trendLine = computed(() => trendPoints.value.map(p => p.x + ',' + p.y).join(' '))
const trendArea = computed(() => trendPoints.value.length ? trendPoints.value[0].x + ',108 ' + trendLine.value + ' ' + trendPoints.value.at(-1).x + ',108' : '')
async function loadTrend() {
  trendError.value = false
  trendTasks.value = null
  try {
    const page = await api.tasks({ page_size: 8 })
    trendTasks.value = page.items
  } catch {
    trendError.value = true
  }
}

async function loadStorage() {
  try {
    storage.value = await api.storageUsage()
    // 清理预告出现时提示一次；已提示过的预告名单摘要存在 localStorage，
    // 名单变化（新增将被清理的任务）时摘要不同，会再次提示。
    if (purgePreview.value.length) {
      const digest = purgePreviewDigest()
      let noticed = ''
      try { noticed = localStorage.getItem(PURGE_NOTICE_KEY) || '' } catch { noticed = '' }
      if (noticed !== digest) {
        try { localStorage.setItem(PURGE_NOTICE_KEY, digest) } catch { /* 忽略存储失败 */ }
        purgeNotice.value = {
          title: '自动清理将删除部分任务文件',
          body: '按当前保留策略，下次自动清理会删除以下任务的上传抓包、报文索引与重建视频（只保留任务记录与统计数据）：\n'
            + purgePreview.value.map(p => `任务 #${p.task_id}：${p.reason || '超出保留范围'}`).join('\n')
            + '\n如需保留，请到设置页调整保留策略。'
        }
      }
    }
  } catch { storage.value = null }
}

async function purge(keep) {
  const message = keep === 0
    ? '将删除所有已完成任务的上传抓包、报文索引和重建视频，只保留任务记录与统计数据；分析中的任务不受影响。此操作不可撤销，继续？'
    : `将按当前保留策略清理上传抓包、报文索引和重建视频，最多保留最近 ${keep} 个任务的这些文件，其他任务只保留记录与统计数据。此操作不可撤销，继续？`
  const ok = await askConfirm({ title: '清理任务文件', body: message, confirmLabel: '开始清理', danger: true })
  if (!ok) return
  purging.value = true
  purgeMsg.value = ''
  try {
    const r = await api.storagePurge(keep)
    const actions = r.actions || []
    for (const action of actions) clearTask(action.task_id)
    const currentPurged = actions.some(action => action.task_id === store.currentTaskId)
    const reloadCurrent = currentPurged
      ? store.loadTask(store.currentTaskId).catch(() => {})
      : Promise.resolve()
    purgeMsg.value = `已清理 ${actions.length} 个任务，当前占用 ${r.usage?.total_mb ?? 0} MB`
    await Promise.all([load(), loadStorage(), reloadCurrent])
  } catch (e) {
    purgeMsg.value = '清理失败：' + e.message
  } finally {
    purging.value = false
  }
}

async function purgeAll() {
  const ok = await askConfirm({
    title: '彻底清理',
    body: '将删除所有可清理任务的上传抓包、报文索引和重建视频，只保留任务记录与统计数据；分析中的任务不受影响。此操作不可撤销，继续？',
    confirmLabel: '彻底清理', danger: true
  })
  if (!ok) return
  purging.value = true
  purgeMsg.value = ''
  try {
    const r = await api.storagePurgeAll()
    clearAll()
    const reloadCurrent = store.currentTaskId
      ? store.loadTask(store.currentTaskId).catch(() => {})
      : Promise.resolve()
    purgeMsg.value = `已清空 ${r.tasks} 个任务的任务文件，释放 ${r.freed_mb} MB`
    await Promise.all([load(), loadStorage(), reloadCurrent])
  } catch (e) {
    purgeMsg.value = '清空失败：' + e.message
  } finally {
    purging.value = false
  }
}

const STATUS_LABEL = {
  pending: '待分析', analyzing: '分析中', completed: '已完成',
  failed: '失败', cancelled: '已取消'
}

let request = 0
async function load() {
  const seq = ++request
  err.value = ''
  loading.value = true
  try {
    const r = await api.tasks({
      page: page.value, page_size: pageSize,
      status: statusFilter.value || undefined,
      keyword: keyword.value || undefined
    })
    if (seq !== request) return
    list.value = r.items
    pageRevision.value++
    total.value = r.total
  } catch (e) { if (seq === request) err.value = e.message }
  finally { if (seq === request) loading.value = false }
}

async function openTask(t) {
  router.push(`/tasks/${t.id}`)
}

const reanalyzingIds = ref(new Set())
async function reanalyze(t) {
  if (reanalyzingIds.value.has(t.id)) return
  const ok = await askConfirm({
    title: '重新分析',
    body: `将重新分析任务「${t.name}」，旧的分析结果将被覆盖。此操作不可撤销，继续？`,
    confirmLabel: '重新分析', danger: true
  })
  if (!ok) return
  reanalyzingIds.value = new Set([...reanalyzingIds.value, t.id])
  try {
    await api.analyze(t.id)
    clearTask(t.id)          // 旧版本结果不会再被命中，直接释放
    feedback('confirm')
    await load()
  } catch (e) { feedback('error'); err.value = e.message }
  finally {
    const next = new Set(reanalyzingIds.value)
    next.delete(t.id)
    reanalyzingIds.value = next
  }
}

async function removeTask(t) {
  const ok = await askConfirm({
    title: '删除任务',
    body: `确定删除任务「${t.name}」？文件与分析结果都会删除。`,
    confirmLabel: '删除', danger: true
  })
  if (!ok) return
  try {
    await api.deleteTask(t.id)
    clearTask(t.id)
    if (store.currentTaskId === t.id) store.setCurrent(null)
    await load()
  } catch (e) { err.value = e.message }
}

function fmtSize(b) {
  if (!b) return '—'
  const u = ['B', 'KB', 'MB', 'GB']; let i = 0, n = b
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++ }
  return (i ? n.toFixed(1) : n) + ' ' + u[i]
}

async function filter(nextPage) {
  const query = { ...route.query, keyword: keyword.value || undefined,
    status: statusFilter.value || undefined, page: nextPage > 1 ? nextPage : undefined }
  if (router.resolve({ query }).fullPath === route.fullPath) await load()
  else await router.replace({ query })
}
watch(() => route.fullPath, () => {
  if (route.name !== 'tasks') return
  keyword.value = String(route.query.keyword || '')
  statusFilter.value = String(route.query.status || '')
  const n = Number(route.query.page)
  page.value = Number.isSafeInteger(n) && n > 0 ? n : 1
  load()
}, { immediate: true })
onMounted(() => { loadStorage(); loadTrend() })
</script>

<template>
  <div class="page">
    <PageNav
      title="分析任务"
      :sub="`共 ${total} 个任务`"
      :crumbs="[{label:'工作台', to:'/'}, {label:'分析任务'}]">
      <template #actions>
        <input v-model="keyword" class="inp sm" placeholder="搜索文件名" aria-label="搜索抓包文件名" @keyup.enter="filter(1)" />
        <select v-model="statusFilter" aria-label="任务状态" class="inp sm" @change="filter(1)">
          <option value="">全部状态</option>
          <option value="completed">已完成</option>
          <option value="analyzing">分析中</option>
          <option value="failed">失败</option>
          <option value="pending">待分析</option>
          <option value="cancelled">已取消</option>
        </select>
        <button class="btn sm" @click="filter(1)">刷新</button>
      </template>
    </PageNav>

    <InterfaceState v-if="taskErrorId" class="card task-error" kind="error" title="任务不存在或链接有误" :detail="`任务 #${taskErrorId} 不存在或链接有误，请检查链接或从历史任务中选择。`">
      <router-link to="/" class="btn sm">返回工作台</router-link>
    </InterfaceState>

    <InterfaceState v-if="taskMissing" class="card" title="请选择任务" detail="该页面需要指定一个任务，请从下方历史任务中选择，或先导入抓包开始分析。">
      <router-link to="/" class="btn sm">去工作台导入抓包</router-link>
    </InterfaceState>

    <InterfaceState v-if="err" class="card task-error" kind="error" title="任务请求失败" :detail="err">
      <button class="btn sm" type="button" @click="load">刷新列表</button>
    </InterfaceState>

    <!-- 下次自动清理预告：后端 usage.purge_preview 缺失时整个区域隐藏 -->
    <div v-if="purgePreview.length" class="purge-preview card" role="status">
      <div class="pp-title">将被清理 · 按当前保留策略，下次自动清理会删除以下任务的文件</div>
      <ul>
        <li v-for="p in purgePreview" :key="p.task_id">任务 #{{ p.task_id }}<span v-if="p.reason"> — {{ p.reason }}</span></li>
      </ul>
      <router-link to="/settings" class="btn sm">去设置页改策略</router-link>
    </div>

    <!-- 存储管理 -->
    <div v-if="storage" class="storage-card glass-panel">
      <div class="sc-left">
        <div class="sc-icon">
          <AppIcon name="storage" />
        </div>
        <div class="sc-info">
          <div class="sc-title">
            存储占用 <b>{{ storage.usage.total_mb }} MB</b>
          </div>
          <div class="sc-detail mono-sm">
            上传 {{ storage.usage.uploads_mb }} MB ·
            视频 {{ storage.usage.rebuilt_mb }} MB ·
            数据库 {{ storage.usage.db_mb }} MB
          </div>
          <meter v-if="storage.policy.disk_budget_mb > 0" class="storage-meter" min="0" :max="storage.policy.disk_budget_mb" :value="storage.usage.total_mb" aria-label="存储预算使用量"></meter>
          <div class="sc-policy">
            保留最近 <b>{{ storage.policy.keep_tasks }}</b> 个任务 ·
            <b>{{ storage.policy.keep_days }}</b> 天 ·
            上限 <b>{{ storage.policy.disk_budget_mb }}</b> MB
            <span v-if="'keep_uploads' in storage.policy"> · 原始抓包{{ storage.policy.keep_uploads ? '保留' : '不保留（清理时删除）' }}</span>
            <span v-if="storage.policy.keep_tasks === 0" class="badge warning"
                  style="margin-left:8px">不保留历史</span>
          </div>
        </div>
      </div>
      <div class="sc-acts">
        <button class="btn sm" :disabled="purging" @click="purge(keepTasks)">
          只留最近 {{ keepTasks }} 个
        </button>
        <button class="btn sm" :disabled="purging" @click="purge(0)">
          清空所有任务文件
        </button>
        <button class="btn sm danger" :disabled="purging" @click="purgeAll">
          彻底清理
        </button>
      </div>
      <div v-if="purgeMsg" class="sc-msg" role="status">{{ purgeMsg }}</div>
    </div>

    <!-- 报文量趋势：历史页专属（走查第 6 项），首页不再展示 -->
    <section class="card trend-card" aria-label="历史报文量趋势">
      <div class="card-head"><AppIcon name="wave" /> 报文量趋势<span class="spacer"></span><small>最近 8 个任务中的已完成任务</small></div>
      <div class="card-body">
        <div v-if="trendPoints.length" class="plot">
          <div v-if="trendInspected" class="plot-readout"><strong>{{ trendInspected.task.packet_count.toLocaleString() }} <small>个报文</small></strong><span>{{ trendInspected.task.name }}</span></div>
          <svg viewBox="0 0 500 114" preserveAspectRatio="none" role="img" aria-label="按任务创建顺序排列的报文量，详细数量见任务表">
            <defs><linearGradient id="volume-fill-history" x2="0%" y2="100%"><stop stop-color="var(--chart-primary)" stop-opacity=".25"/><stop offset="1" stop-color="var(--chart-primary)" stop-opacity="0"/></linearGradient></defs>
            <path d="M0 14H500 M0 45H500 M0 76H500 M0 107H500" stroke="var(--line)" fill="none" stroke-dasharray="3 4"/>
            <polygon :points="trendArea" fill="url(#volume-fill-history)"/>
            <polyline pathLength="1" :points="trendLine" stroke="var(--chart-primary)" fill="none" stroke-width="2" vector-effect="non-scaling-stroke"/>
            <line v-if="trendInspected" :x1="trendInspected.x" :x2="trendInspected.x" :y1="trendInspected.y" y2="108" stroke="var(--chart-primary)" stroke-dasharray="2 4" opacity=".55" />
            <circle v-for="p in trendPoints" :key="p.task.id" :cx="p.x" :cy="p.y" r="3" fill="var(--chart-primary)"><title>{{ p.task.name }} · {{ p.task.packet_count }} 个报文</title></circle>
          </svg>
          <div class="axis" aria-label="选择任务查看报文量"><button v-for="p in trendPoints" :key="p.task.id" :aria-label="'查看 '+p.task.name+' 的报文量'" :aria-pressed="trendInspected?.task.id === p.task.id" @click="trendInspectedId = p.task.id" @focus="trendInspectedId = p.task.id">#{{ p.task.id }}</button></div>
        </div>
        <InterfaceState v-else :kind="trendError ? 'error' : trendTasks === null ? 'loading' : 'empty'" :title="trendError ? '趋势读取失败' : trendTasks === null ? '读取任务中…' : '完成抓包分析后显示趋势'" icon="wave">
          <button v-if="trendError" class="btn sm" type="button" @click="loadTrend">重试</button>
        </InterfaceState>
      </div>
    </section>

    <div class="card task-list" :aria-busy="loading">
      <div v-if="list.length" class="table-scroll">
        <table class="tbl clickable" aria-label="分析任务">
          <thead>
            <tr>
              <th>ID</th><th>文件名</th><th>状态</th><th>报文</th>
              <th>大小</th><th>会话</th><th>异常</th><th>创建时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody :key="pageRevision" class="page-content-in">
            <tr v-for="t in list" :key="t.id" tabindex="0" @click="openTask(t)" @keydown.enter.self="openTask(t)" @keydown.space.prevent.self="openTask(t)">
              <td class="mono">#{{ t.id }}</td>
              <td class="task-name"><span class="task-file"><AppIcon name="file" /><span class="truncate" :title="t.name">{{ t.name }}</span></span></td>
              <td>
                <span class="badge" :class="{
                  ok: t.status === 'completed',
                  accent: t.status === 'analyzing',
                  critical: t.status === 'failed',
                  unknown: t.status === 'pending' || t.status === 'cancelled'
                }">{{ STATUS_LABEL[t.status] }}</span>
                <span v-if="t.status === 'analyzing'" class="mono-sm" style="margin-left:6px">{{ t.progress }}%</span>
              </td>
              <td class="num">{{ t.packet_count ?? '—' }}</td>
              <td class="num">{{ fmtSize(t.file_size) }}</td>
              <td class="num">{{ t.session_count ?? '—' }}</td>
              <td class="num" :class="t.diagnostic_count ? 'text-warning' : ''">
                {{ t.diagnostic_count ?? '—' }}
              </td>
              <!-- 架构-①：created_at 是 naive UTC 字符串，先按 UTC 解析再渲染， -->
              <!-- 不用 new Date(...).toLocaleString()（会按本地时区解析，差 8 小时）。 -->
              <td class="mono-sm">{{ utcTime(t.created_at) }}</td>
              <td @click.stop>
                <button class="btn-mini" :disabled="reanalyzingIds.has(t.id)" @click="reanalyze(t)">{{ reanalyzingIds.has(t.id) ? '重分析中…' : '重分析' }}</button>
                <button class="btn-mini danger" @click="removeTask(t)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <InterfaceState v-else-if="loading" kind="loading" title="正在读取分析任务…" />
      <InterfaceState v-else-if="!err" :title="keyword || statusFilter ? '没有匹配的任务' : '还没有分析任务'"
        :detail="keyword || statusFilter ? '清除筛选可以恢复全部任务。' : '选择抓包文件即可开始。'" icon="history">
        <button v-if="keyword || statusFilter" type="button" class="btn sm" @click="keyword = ''; statusFilter = ''; filter(1)">清除筛选</button>
        <router-link v-else to="/" class="btn primary sm">导入抓包</router-link>
      </InterfaceState>
    </div>

    <div class="row mt-16" style="justify-content:flex-end">
      <button class="btn" :disabled="page <= 1" @click="filter(page - 1)">上一页</button>
      <span class="mono-sm">{{ page }} / {{ Math.max(1, Math.ceil(total / pageSize)) }}</span>
      <button class="btn" :disabled="page >= Math.ceil(total / pageSize)" @click="filter(page + 1)">下一页</button>
    </div>

    <ConfirmDialog v-if="confirmState" :title="confirmState.title" :body="confirmState.body"
      :confirm-label="confirmState.confirmLabel" :danger="confirmState.danger"
      @confirm="resolveConfirm(true)" @cancel="resolveConfirm(false)" />
    <ConfirmDialog v-if="purgeNotice" :title="purgeNotice.title" :body="purgeNotice.body"
      confirm-label="知道了" cancel-label="知道了" @confirm="purgeNotice = null" @cancel="purgeNotice = null" />
  </div>
</template>

<style scoped>
.inp {
  height: 30px; padding: 0 10px; background: var(--bg-2);
  border: 1px solid var(--border); border-radius: var(--radius-sm);
  color: var(--text); font-size: 12.5px; font-family: inherit;
}
.inp:focus { outline: none; border-color: var(--accent); }
.storage-card {
  display: flex; align-items: center; gap: 16px;
  flex-wrap: wrap;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  box-shadow: var(--panel-shadow);
  padding: 14px 18px;
  margin-bottom: 16px;
}
.task-list { border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--panel-shadow); }
/* 历史报文量趋势（走查第 6 项）：与首页旧实现同一视觉口径。 */
.trend-card { margin-bottom: 16px; }
.trend-card .card-head small { color: var(--text-3); font-size: 12px; font-weight: 400; }
.trend-card .plot { display: flex; flex-direction: column; }
.trend-card .plot svg { width: 100%; min-height: 115px; flex: 1; }
.trend-card .plot-readout { display: flex; flex-wrap: wrap; align-items: baseline; gap: 9px; margin-bottom: 8px; }
.trend-card .plot-readout strong { font-size: 20px; font-variant-numeric: tabular-nums; }
.trend-card .plot-readout span { color: var(--text-3); font-size: 12px; overflow-wrap: anywhere; }
.trend-card .axis { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.trend-card .axis button { background: transparent; color: var(--text-3); border: 0; border-radius: 5px; padding: 4px 6px; font: 12px var(--font-mono); cursor: pointer; }
.trend-card .axis button[aria-pressed=true] { color: var(--brand-lt); background: var(--bg-selected); }
.purge-preview { border-radius: 12px; box-shadow: var(--panel-shadow); }
.sc-left { display:flex; align-items:center; gap:13px; flex:1 1 230px; min-width:0; }
.task-list .table-scroll { overflow:auto; overscroll-behavior:contain; }
.task-list table { min-width:690px; }
@media (max-width: 720px) {
  /* 窄屏任务表改堆叠卡片（与工作台事件列表同款做法）：表头隐藏，
     每行变一张卡，信息一列不少；min-width 随之取消，不再横向滚动。 */
  .task-list table { min-width:0; }
  .task-list .tbl thead { display:none; }
  .task-list .tbl, .task-list .tbl tbody, .task-list .tbl tbody tr { display:block; width:auto; }
  .task-list .tbl tbody tr { padding:8px 0; border-bottom:1px solid var(--line); }
  .task-list .tbl tbody td { display:block; width:auto; height:auto; padding:2px 12px; border-bottom:0; }
  .task-list .tbl tbody td:nth-child(1), .task-list .tbl tbody td:nth-child(3) { display:inline-block; }
  .task-list .tbl tbody td:nth-child(4), .task-list .tbl tbody td:nth-child(5),
  .task-list .tbl tbody td:nth-child(6), .task-list .tbl tbody td:nth-child(7) { display:inline-block; }
  .task-list .tbl tbody td:nth-child(4)::before { content:'报文 '; color:var(--text-4); }
  .task-list .tbl tbody td:nth-child(5)::before { content:'大小 '; color:var(--text-4); }
  .task-list .tbl tbody td:nth-child(6)::before { content:'会话 '; color:var(--text-4); }
  .task-list .tbl tbody td:nth-child(7)::before { content:'异常 '; color:var(--text-4); }
  .task-list .tbl tbody td:nth-child(8)::before { content:'创建 '; color:var(--text-4); }
  .task-list .tbl tbody td:nth-child(9) { padding-top:6px; }
}
.task-name { max-width:245px; }
.task-file { display:flex; align-items:center; gap:8px; min-width:0; font-weight:650; }
.task-file .app-icon { color:var(--brand-lt); }
.task-error { margin-bottom:var(--ui-gap); }
.purge-preview { margin-bottom: var(--ui-gap); border-color: var(--warning); }
.purge-preview .pp-title { font-size: 13px; font-weight: 600; color: var(--warning); margin-bottom: 6px; }
.purge-preview ul { margin: 0 0 10px; padding-left: 18px; font-size: 12.5px; color: var(--text-2); line-height: 1.7; }
.task-list tr:focus-visible { outline-offset:-2px; }
.sc-icon {
  width: 38px; height: 38px; flex: none;
  border-radius: 10px;
  background: var(--surface-2);
  border: 1px solid var(--line-2);
  display: flex; align-items: center; justify-content: center;
  color: var(--text-3);
}
.sc-icon svg { width: 17px; height: 17px; }
.sc-info { min-width: 0; }
.sc-title { font-size: var(--fs-body, 13px); color: var(--text-2); }
.sc-title b { color: var(--text); font-size: var(--fs-h, 15px); font-weight: 680; font-variant-numeric: tabular-nums; }
.sc-detail { margin-top: 3px; font-variant-numeric: tabular-nums; }
.sc-policy { font-size: var(--fs-sm, 12px); color: var(--text-4); margin-top: 4px; }
.sc-policy b { color: var(--text-3); font-weight: 600; font-variant-numeric: tabular-nums; }
.sc-acts { display: flex; gap: 7px; flex-wrap: wrap; }
.sc-msg {
  width: 100%; font-size: 12px; color: var(--ok);
  padding-top: 10px; border-top: 1px dashed var(--line);
}

 .task-list .tbl th { position:sticky; top:0; z-index:1; }
.task-list .tbl td { height:40px; padding-top:11px; padding-bottom:11px; }
.task-list .tbl td.num, .task-list .tbl td.mono, .task-list .tbl td.mono-sm { font-variant-numeric: tabular-nums; }
.task-list .tbl th { white-space:nowrap; }
.storage-meter { display:block; width:min(300px,100%); height:9px; margin:6px 0; }
.storage-meter::-webkit-meter-bar { background:var(--line); border:0; }
.storage-meter::-webkit-meter-optimum-value { background:var(--color-data-primary); border-radius:6px; }
</style>
