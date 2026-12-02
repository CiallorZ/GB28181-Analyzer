<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { api } from '../api/client'
import PageNav from '../components/PageNav.vue'
import PacketDrawer from '../components/PacketDrawer.vue'

const props = defineProps({
  taskId: { type: [Number, String], default: null },
  sessionId: { type: String, default: '' },
})

const state = ref('')
const items = ref([])
const seq = ref(1)
const loading = ref(true)
const error = ref('')
const query = ref('')
const active = ref(null)
const activeOpen = ref(false)
const activePackets = ref([])
const activeLoading = ref(false)
const activeError = ref('')

const searchParams = computed(() => {
  const params = new URLSearchParams(location.search)
  return { query: params.get('q') || '', taskId: params.get('taskId'), sessionId: params.get('sessionId') }
})

const visibleItems = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return items.value
  return items.value.filter((it) => {
    const haystack = [
      it.method || '',
      it.from_user || '',
      it.to_user || '',
      it.call_id || '',
      it.status || '',
    ].join(' ').toLowerCase()
    return haystack.includes(q)
  })
})

const callStats = computed(() => {
  const stats = {}
  for (const item of items.value) {
    const key = item.call_id || item.from_user || 'unknown'
    if (!stats[key]) stats[key] = { call_id: key, count: 0, methods: new Set(), statuses: new Set() }
    stats[key].count += 1
    stats[key].methods.add(item.method)
    stats[key].statuses.add(item.status)
  }
  return Object.values(stats).map((s) => ({ call_id: s.call_id, count: s.count, methods: [...s.methods].join(', '), statuses: [...s.statuses].join(', ') }))
})

const methods = computed(() => {
  const m = new Set()
  for (const item of items.value) m.add(item.method)
  return [...m]
})

const filteredCount = computed(() => visibleItems.value.length)

const flowEvents = computed(() => {
  const flow = []
  const callGroups = new Map()
  for (const item of visibleItems.value) {
    const key = item.call_id || item.from_user || 'unknown'
    if (!callGroups.has(key)) {
      callGroups.set(key, { callId: key, parties: [], steps: [] })
    }
    const group = callGroups.get(key)
    group.parties.push(item.from_user || '—')
    group.parties.push(item.to_user || '—')
    group.steps.push({
      seq: item.seq,
      method: item.method,
      status: item.status,
      from: item.from_user || '—',
      to: item.to_user || '—',
      time: item.time || '',
    })
  }
  for (const group of callGroups.values()) {
    group.parties = [...new Set(group.parties)]
    group.steps.sort((a, b) => a.seq - b.seq)
    flow.push(group)
  }
  return flow
})

const selectedCallId = ref('')
const selectedCall = computed(() => flowEvents.value.find((g) => g.callId === selectedCallId.value) || null)

const ladder = computed(() => {
  const result = []
  const events = visibleItems.value
  if (!events.length) return result
  const senders = [...new Set(events.map((e) => e.from_user || '—'))]
  const receivers = [...new Set(events.map((e) => e.to_user || '—'))]
  const parties = [...new Set([...senders, ...receivers])]
  const maxSeq = Math.max(...events.map((e) => e.seq || 0))
  for (let i = 0; i < events.length; i++) {
    const e = events[i]
    const isResponse = /^[45]/.test(e.status || '')
    const isRequest = !isResponse
    const method = e.method || ''
    const isError = (e.status || '').startsWith('4') || (e.status || '').startsWith('5')
    const left = parties.indexOf(e.from_user || '—')
    const right = parties.indexOf(e.to_user || '—')
    const width = Math.abs(right - left) || 1
    const fromIndex = Math.min(left, right)
    result.push({
      seq: e.seq,
      method: method,
      status: e.status || '',
      from: e.from_user || '—',
      to: e.to_user || '—',
      time: e.time || '',
      direction: left < right ? 'right' : 'left',
      isResponse,
      isRequest,
      isError,
      left: fromIndex * 120 + 60,
      width: width * 120,
      top: 50 + i * 52,
    })
  }
  return { parties, events: result, maxSeq, height: 50 + events.length * 52 + 20 }
})

const sorted = computed(() => {
  return items.value.slice().sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0))
})

function loadPackets({ taskId, sessionId } = {}) {
  const params = new URLSearchParams()
  if (taskId) params.set('taskId', String(taskId))
  if (sessionId) params.set('sessionId', sessionId)
  params.set('limit', '500')
  return api.sipPackets(params)
}

function selectCall(id) {
  selectedCallId.value = id
  if (id) {
    items.value = items.value.filter((it) => (it.call_id || it.from_user || 'unknown') === id)
  } else {
    loadSession()
  }
}

async function loadSession() {
  loading.value = true
  error.value = ''
  state.value = ''
  try {
    const queryParams = { taskId: props.taskId, sessionId: props.sessionId }
    const res = await loadPackets(queryParams)
    items.value = res.items || res.packets || []
    state.value = res.state || 'done'
    seq.value = items.value.length + 1
    if (!items.value.length) error.value = '未找到 SIP 报文。'
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function openPackets(message) {
  active.value = message
  activeOpen.value = true
  activeLoading.value = true
  activeError.value = ''
  activePackets.value = []
  try {
    const res = await api.sipPackets({ taskId: props.taskId, sessionId: props.sessionId })
    activePackets.value = res.items || res.packets || []
  } catch (e) {
    activeError.value = e.message
  } finally {
    activeLoading.value = false
  }
}

function closePackets() {
  activeOpen.value = false
  active.value = null
}

onMounted(() => {
  const taskId = searchParams.value.taskId
  const sessionId = searchParams.value.sessionId
  if (taskId) loadSession({ taskId, sessionId })
  else if (sessionId) loadSession({ sessionId })
  else loadSession()
})
</script>

<template>
  <div class="page sip-page">
    <PageNav title="SIP 信令" :back="{ label: '返回工作台', to: '/' }">
      <template #description>
        <p class="muted">按 Call-ID 分组查看 INVITE / REGISTER / MESSAGE 等信令交互。</p>
      </template>
    </PageNav>

    <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>

    <div class="card sip-search">
      <div class="search-row">
        <label class="sr-only" for="sip-search">搜索 SIP 报文</label>
        <input id="sip-search" v-model="query" type="search" placeholder="搜索方法、主叫、被叫、Call-ID、状态…" autocomplete="off" spellcheck="false" />
        <span class="muted">{{ filteredCount }} / {{ items.length }} 条</span>
      </div>
      <p class="muted sip-hint">在表格行上按回车打开报文详情；按 Esc 关闭。</p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>SIP 消息</h2>
        <span v-if="loading" class="muted">加载中…</span>
      </div>
      <table class="tbl sip-tbl">
        <thead>
          <tr><th scope="col" style="width: 64px">#</th><th scope="col" style="width: 120px">方法</th><th scope="col" style="width: 160px">主叫</th><th scope="col" style="width: 160px">被叫</th><th scope="col">Call-ID</th><th scope="col" style="width: 90px">状态</th><th scope="col" style="width: 180px">时间</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in visibleItems" :key="item.seq + '-' + item.method" tabindex="0" @click="openPackets(item)" @keydown.enter="openPackets(item)">
            <td>{{ item.seq }}</td>
            <td><span class="method-badge" :class="'m-' + item.method?.toLowerCase()">{{ item.method }}</span></td>
            <td>{{ item.from_user }}</td>
            <td>{{ item.to_user }}</td>
            <td class="call-id">{{ item.call_id }}</td>
            <td><span class="status-badge" :class="{ err: (item.status || '').startsWith('4') || (item.status || '').startsWith('5') }">{{ item.status }}</span></td>
            <td>{{ item.time }}</td>
          </tr>
          <tr v-if="!loading && !visibleItems.length">
            <td colspan="7" class="empty">未找到匹配的 SIP 报文。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="card sip-flow">
      <div class="card-head">
        <h2>呼叫流程</h2>
        <span class="muted">{{ flowEvents.length }} 个呼叫</span>
      </div>
      <div class="flow-groups">
        <div v-for="group in flowEvents" :key="group.callId" class="flow-group">
          <div class="flow-head">
            <span class="flow-call">呼叫 {{ group.callId }}</span>
            <span class="muted">{{ group.steps.length }} 步 · {{ group.parties.join(' ↔ ') }}</span>
          </div>
          <div class="flow-steps">
            <div v-for="step in group.steps" :key="step.seq" class="flow-step">
              <span class="flow-seq">{{ step.seq }}</span>
              <span class="flow-method">{{ step.method }}</span>
              <span class="flow-arrow" aria-hidden="true">{{ step.from === step.to ? '↺' : '→' }}</span>
              <span class="flow-party">{{ step.from }} → {{ step.to }}</span>
              <span class="flow-status">{{ step.status }}</span>
              <span class="flow-time muted">{{ step.time }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="card sip-ladder">
      <div class="card-head">
        <h2>信令时序图</h2>
        <span class="muted">{{ ladder.parties.length }} 方 · {{ ladder.events.length }} 条消息</span>
      </div>
      <div class="ladder" :style="{ height: ladder.height + 'px' }">
        <div class="ladder-head">
          <div v-for="(party, idx) in ladder.parties" :key="party" class="ladder-party" :style="{ left: (idx * 120 + 60) + 'px' }">
            <span class="ladder-party-label">{{ party }}</span>
            <span class="ladder-line" />
          </div>
        </div>
        <div class="ladder-body">
          <div v-for="evt in ladder.events" :key="evt.seq + '-' + evt.method" class="ladder-event" :class="{ response: evt.isResponse, error: evt.isError }" :style="{ top: evt.top + 'px', left: evt.left + 'px', width: evt.width + 'px' }">
            <span class="ladder-arrow" :class="evt.direction">{{ evt.isResponse ? evt.status + ' ' + evt.method : evt.method }}</span>
            <span class="ladder-time">{{ evt.time }}</span>
          </div>
        </div>
      </div>
      <p class="muted sip-hint">响应消息以反向箭头标示；4xx / 5xx 以红色高亮。</p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>按呼叫统计</h2>
        <span class="badge">{{ callStats.length }} 个呼叫</span>
      </div>
      <table class="tbl">
        <thead>
          <tr><th scope="col">Call-ID</th><th scope="col" style="width: 80px">消息数</th><th scope="col" style="width: 200px">方法</th><th scope="col" style="width: 200px">状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="stat in callStats" :key="stat.call_id" class="stat-row" tabindex="0" @click="selectCall(stat.call_id)" @keydown.enter="selectCall(stat.call_id)">
            <td class="call-id">{{ stat.call_id }}</td>
            <td>{{ stat.count }}</td>
            <td>{{ stat.methods }}</td>
            <td>{{ stat.statuses }}</td>
          </tr>
          <tr v-if="!loading && !callStats.length">
            <td colspan="4" class="empty">暂无呼叫统计。</td>
          </tr>
        </tbody>
      </table>
      <p v-if="selectedCall" class="muted">已筛选呼叫 {{ selectedCall.call_id }}，共 {{ selectedCall.count }} 条消息。<button type="button" class="linklike" @click="selectCall('')">清除筛选</button></p>
    </div>

    <PacketDrawer v-if="activeOpen" :message="active" :packets="activePackets" :loading="activeLoading" :error="activeError" @close="closePackets" />
  </div>
</template>

<style scoped>
.sip-page { display: flex; flex-direction: column; gap: 16px; }
.sip-search { display: flex; flex-direction: column; gap: 8px; padding: 12px; }
.search-row { display: flex; align-items: center; gap: 12px; }
.search-row input { flex: 1; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); color: var(--text); }
.sip-hint { font-size: 12px; }
.sip-tbl td { vertical-align: middle; }
.call-id { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; word-break: break-all; }
.method-badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; background: var(--chip-bg); color: var(--chip-text); }
.method-badge.m-invite { background: var(--accent); color: #fff; }
.method-badge.m-register { background: var(--ok-bg); color: var(--ok-text); }
.method-badge.m-message { background: var(--warn-bg); color: var(--warn-text); }
.method-badge.m-bye { background: var(--border); color: var(--text); }
.status-badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; background: var(--ok-bg); color: var(--ok-text); }
.status-badge.err { background: var(--danger-bg); color: var(--danger-text); }
.sip-flow { display: flex; flex-direction: column; gap: 12px; }
.flow-groups { display: flex; flex-direction: column; gap: 12px; }
.flow-group { border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; display: flex; flex-direction: column; gap: 8px; }
.flow-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.flow-call { font-weight: 600; font-size: 13px; }
.flow-steps { display: flex; flex-direction: column; gap: 4px; }
.flow-step { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.flow-seq { min-width: 28px; text-align: right; color: var(--muted); }
.flow-method { min-width: 80px; font-weight: 600; }
.flow-arrow { color: var(--muted); }
.flow-party { color: var(--muted); }
.flow-status { font-weight: 600; }
.flow-time { font-size: 12px; }
.sip-ladder { display: flex; flex-direction: column; gap: 12px; }
.ladder { position: relative; width: 100%; overflow-x: auto; }
.ladder-head { position: relative; height: 48px; }
.ladder-party { position: absolute; top: 0; display: flex; flex-direction: column; align-items: center; gap: 4px; transform: translateX(-50%); }
.ladder-party-label { font-size: 12px; font-weight: 600; white-space: nowrap; }
.ladder-line { width: 1px; height: 40px; background: var(--border); }
.ladder-body { position: relative; }
.ladder-event { position: absolute; display: flex; align-items: center; gap: 6px; height: 32px; }
.ladder-arrow { display: inline-flex; align-items: center; gap: 6px; padding: 2px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); font-size: 12px; white-space: nowrap; }
.ladder-arrow.right::after { content: '→'; margin-left: 2px; }
.ladder-arrow.left::after { content: '←'; margin-left: 2px; }
.ladder-arrow.left { flex-direction: row-reverse; }
.ladder-event.response .ladder-arrow { border-style: dashed; }
.ladder-event.error .ladder-arrow { border-color: var(--danger-text); color: var(--danger-text); }
.ladder-time { font-size: 11px; color: var(--muted); white-space: nowrap; }
.stat-row { cursor: pointer; }
</style>
