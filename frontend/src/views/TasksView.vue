<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api/client'
import PageNav from '../components/PageNav.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import InterfaceState from '../components/InterfaceState.vue'
import { feedback } from '../stores/interface'
import { useTaskStore } from '../stores/task'
import { clearAll, clearTask } from '../utils/taskCache'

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
onMounted(loadStorage)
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
              <td class="mono-sm">{{ new Date(t.created_at).toLocaleString('zh-CN') }}</td>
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
.purge-preview { border-radius: 12px; box-shadow: var(--panel-shadow); }
.sc-left { display:flex; align-items:center; gap:13px; flex:1 1 230px; min-width:0; }
.task-list .table-scroll { overflow:auto; }
.task-list table { min-width:690px; }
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
