<script setup>
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api/client'
import { useTaskStore } from '../stores/task'
import SipLadder from '../components/SipLadder.vue'
import PaneDivider from '../components/PaneDivider.vue'
import AiFocusButton from '../components/AiFocusButton.vue'
import PageNav from '../components/PageNav.vue'
import { inviteLatency } from '../utils/sipPhases'

const router = useRouter()
const store = useTaskStore()

const sessionWidth = ref(228)
const sessions = ref([])
const sessionTotal = ref(0)
const sessionPage = ref(0)
const sessionsLoading = ref(false)
const selected = ref(null)
const sip = ref([])
const filterMethod = ref('')
const filterCallId = ref('')
const err = ref('')
// 过滤预设：全部 / 只看失败响应 / 只看 INVITE 事务 / 按会话折叠（同一 Call-ID
// 内同一 CSeq 的事务只保留首条）。超大抓包仍是分页渲染，未做完整虚拟化：后续方案见 SipLadder
// 顶部的注释（按滚动位置只渲染可见窗口行 + 保留分页）。
const sipPreset = ref('all')
const selectedMsg = ref(null)
const ladderPageSize = 120
const loading = ref(false)
let selectionRequest = 0
onUnmounted(() => {
  selectionRequest++
  window.removeEventListener('workspace-shortcut-enter', onShortcutEnter)
})

async function loadSessions() {
  if (!store.currentTaskId || sessionsLoading.value) return
  sessionsLoading.value = true
  const page = sessionPage.value + 1
  try {
    const r = await api.sessions(store.currentTaskId, { page, page_size: 50 })
    sessions.value = page === 1 ? r.items : [...sessions.value, ...r.items]
    sessionTotal.value = r.total
    sessionPage.value = page
    if (page === 1 && r.items.length) await selectSession(r.items[0].id)
  } catch (e) { err.value = e.message }
  finally { sessionsLoading.value = false }
}

async function selectSession(id) {
  const request = ++selectionRequest
  selected.value = id
  loading.value = true
  err.value = ''
  sip.value = []
  selectedMsg.value = null
  try {
    // R3-P1-09：会话 SIP 按 review-3 约定取 page/page_size（上限 500），
    // 后端未落地分页时忽略参数、仍返全量，前端按 total 有无自动适配。
    const r = await api.sessionSip(id, { page: 1, page_size: 500 })
    if (request === selectionRequest) {
      sip.value = r.items || []
      sipTotal.value = r.total ?? sip.value.length
    }
  } catch (e) {
    if (request === selectionRequest) err.value = '加载会话信令失败：' + e.message
  } finally {
    if (request === selectionRequest) loading.value = false
  }
}

const methods = computed(() => {
  const s = new Set()
  sip.value.forEach(m => s.add(m.method || String(m.status_code)))
  return [...s].sort()
})

const MESSAGE_ROW_LIMIT = 500
const sipTotal = ref(0) // R3-P1-09：会话 SIP 总数（分页接口返回 total 时才有）
const sipTruncated = computed(() => sipTotal.value > sip.value.length)
const messageRows = computed(() => filtered.value.slice(0, MESSAGE_ROW_LIMIT))

const filtered = computed(() => {
  let a = sip.value
  if (sipPreset.value === 'failures') {
    a = a.filter(m => !m.is_request && Number(m.status_code) >= 400)
  } else if (sipPreset.value === 'invite') {
    a = a.filter(m => m.method === 'INVITE' || (m.cseq || '').includes('INVITE'))
  } else if (sipPreset.value === 'folded') {
    const seen = new Set()
    a = a.filter(m => {
      // 同一 CSeq 可能出现在不同 Call-ID 的对话里（都从 1 INVITE 开始），
      // 只用 cseq 去重会跨会话误删首条，key 必须带上 call_id。
      const key = (m.call_id || '') + '|' + (m.cseq || m.id)
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
  }
  if (filterMethod.value) {
    a = a.filter(m => (m.method || String(m.status_code)) === filterMethod.value)
  }
  if (filterCallId.value) {
    a = a.filter(m => (m.call_id || '').includes(filterCallId.value))
  }
  return a
})

/* ---- 关键阶段识别 ---- */
const phases = computed(() => {
  const out = []
  const find = (pred) => sip.value.find(pred)
  const invite = find(m => m.method === 'INVITE' && m.is_request)
  const trying = find(m => m.status_code === 100)
  const ringing = find(m => m.status_code === 180)
  const ok = find(m => m.status_code === 200 && m.cseq?.includes('INVITE'))
  const ack = find(m => m.method === 'ACK' && m.is_request)
  const bye = find(m => m.method === 'BYE' && m.is_request)
  const byeOk = find(m => m.status_code === 200 && m.cseq?.includes('BYE'))

  const add = (label, obj, cls) => {
    if (obj) out.push({
      label, t: obj.timestamp, cls,
      pkt: obj.packet_id, delta: 0
    })
  }
  add('INVITE', invite, 'info')
  add('100 Trying', trying, 'prov')
  add('180 Ringing', ringing, 'prov')
  add('200 OK', ok, 'ok')
  if (ok) out[out.length - 1].inviteResponse = true
  add('ACK', ack, 'ok')
  add('BYE', bye, 'prov')
  add('200 OK', byeOk, 'ok')

  // 计算相邻间隔
  for (let i = 1; i < out.length; i++) {
    out[i].delta = +(out[i].t - out[i - 1].t).toFixed(3)
  }
  return out
})

const latency = computed(() => inviteLatency(phases.value))

function onPick(m) { selectedMsg.value = m }

function goPacket(id) {
  if (!id) return
  router.push({ name: 'packets', query: { task: store.currentTaskId, number: id } })
}

// Enter on a packet row or SIP ladder node jumps straight to the raw frame.
function onShortcutEnter() {
  if (selectedMsg.value?.packet_id) goPacket(selectedMsg.value.packet_id)
}

onMounted(() => {
  loadSessions()
  window.addEventListener('workspace-shortcut-enter', onShortcutEnter)
})
</script>

<template>
  <div class="page">
    <PageNav
      title="SIP 信令分析"
      :sub="`任务 #${store.currentTaskId || '未选择'} · ${sip.length} 条消息 · ${sessionTotal} 个会话`"
      :crumbs="[{label:'工作台', to:'/'}, {label:'SIP 信令分析'}]">
      <template #actions>
        <AiFocusButton focus="sip" label="用 AI 复核本页结论" />
        <div class="preset-group seg" role="group" aria-label="信令过滤预设">
          <button v-for="p in [
            { k: 'all', l: '全部' },
            { k: 'failures', l: '只看失败响应' },
            { k: 'invite', l: '只看 INVITE 事务' },
            { k: 'folded', l: '按会话折叠' }
          ]" :key="p.k" :class="{ on: sipPreset === p.k }"
                  :aria-pressed="sipPreset === p.k" :title="p.k === 'folded' ? '同一会话内同一 CSeq 的事务只保留首条' : ''"
                  @click="sipPreset = p.k">{{ p.l }}</button>
        </div>
        <select v-model="filterMethod" class="inp sm" style="width:132px">
          <option value="">全部方法</option>
          <option v-for="m in methods" :key="m" :value="m">{{ m }}</option>
        </select>
        <input v-model="filterCallId" class="inp sm" data-shortcut-search style="width:190px"
               placeholder="Call-ID 过滤" />
      </template>
    </PageNav>

    <div v-if="err" class="error-state mb-20" role="alert">
      <div class="state-illustration" aria-hidden="true"><AppIcon name="warning" /></div>
      <p class="state-title">信令加载失败</p>
      <p class="state-detail">{{ err }}</p>
      <div class="state-actions"><button class="btn sm" type="button" @click="selected ? selectSession(selected) : loadSessions()">重试</button></div>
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

    <div v-else class="layout" :style="{ '--session-width': sessionWidth + 'px' }">
      <!-- 会话列表 -->
      <aside class="side">
        <div class="side-head">
          会话
          <span class="cnt">{{ sessionTotal }}</span>
        </div>
        <div class="side-body" data-shortcut-list data-shortcut-native-enter>
          <div v-for="s in sessions" :key="s.id"
               class="sess" :class="{ on: selected === s.id }"
               data-shortcut-row
               role="button" tabindex="0" :aria-pressed="selected === s.id"
               @click="selectSession(s.id)" @keydown.enter.prevent="selectSession(s.id)" @keydown.space.prevent="selectSession(s.id)">
            <div class="se-top">
              <span class="mono-sm">#{{ s.id }}</span>
              <span class="badge" :class="s.signal_status === 'success' ? 'ok'
                : (s.signal_status === 'failed' ? 'critical' : 'warning')">
                {{ { success:'成功', failed:'失败', incomplete:'不完整', unknown:'未知' }[s.signal_status] }}
              </span>
            </div>
            <div class="se-dev mono truncate">{{ s.device_id || '—' }}</div>
            <div class="se-meta mono-sm">
              {{ s.start_time?.toFixed(2) }}s
              <template v-if="s.total_duration"> · {{ s.total_duration.toFixed(2) }}s</template>
            </div>
          </div>
          <button v-if="sessions.length < sessionTotal" class="btn sm" :disabled="sessionsLoading" @click="loadSessions">
            {{ sessionsLoading ? '加载中…' : '加载更多会话' }}
          </button>
          <div v-if="!sessions.length && !sessionsLoading && !err" class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="signal" /></div>
            <p class="state-title">无会话</p>
            <p class="state-detail">该任务未解析出业务会话，可返回工作台重新分析。</p>
            <div class="state-actions"><router-link to="/" class="btn sm">返回工作台</router-link></div>
          </div>
        </div>
      </aside>

      <PaneDivider v-model="sessionWidth" class="sip-divider" label="调整会话列表宽度" :min="170" :max="330" />
      <!-- 主区 -->
      <div class="col" style="gap:16px;min-width:0">
        <!-- 阶段条 -->
        <div class="sec" v-if="phases.length">
          <div class="sec-head">
            <span class="sec-num"><AppIcon name="wave" /></span>
            <span class="sec-title">信令关键阶段</span>
            <span class="spacer"></span>
            <span v-if="latency != null" class="lat-chip">
              INVITE → 200 OK <b>{{ latency }}s</b>
            </span>
          </div>
          <div class="sec-body tight">
            <div class="phase-strip">
              <div v-for="(p, i) in phases" :key="i" class="ph" :class="p.cls">
                <div class="ph-node">
                  <span class="ph-dot"></span>
                  <span v-if="i < phases.length - 1" class="ph-line"></span>
                </div>
                <div class="ph-label">{{ p.label }}</div>
                <div class="ph-time mono-sm">{{ p.t?.toFixed(3) }}s</div>
                <div v-if="i > 0" class="ph-delta mono-sm">+{{ p.delta }}s</div>
              </div>
            </div>
          </div>
        </div>

        <!-- 梯形图 -->
        <div class="sec">
          <div class="sec-head">
            <span class="sec-num"><AppIcon name="signal" /></span>
            <span class="sec-title">信令交互时序</span>
            <span class="sec-sub">{{ filtered.length }} 条</span>
            <span class="spacer"></span>
            <span class="legend">
              <i style="background:var(--info)"></i>请求
              <i style="background:var(--color-data-primary)"></i>2xx
              <i style="background:var(--text-4)"></i>1xx
              <i style="background:var(--critical)"></i>错误
            </span>
          </div>
          <div class="sec-body tight">
            <div v-if="loading" class="loading-state" role="status">
              <div class="state-illustration" aria-hidden="true"><span class="spin"></span></div>
              <p class="state-title">正在加载会话信令…</p>
            </div>
            <SipLadder v-else :key="selected || 0" :messages="filtered" :page-size="ladderPageSize" @select="onPick" />
          </div>
        </div>

        <!-- 消息详情 -->
        <div v-panel-change="selectedMsg?.id" class="sec sip-message-panel">
          <div class="sec-head">
            <span class="sec-num"><AppIcon name="file" /></span>
            <span class="sec-title">消息详情</span>
            <span v-if="selectedMsg" class="sec-sub">#{{ selectedMsg.packet_id }}</span>
            <span class="spacer"></span>
            <button v-if="selectedMsg" class="btn-mini" @click="goPacket(selectedMsg.packet_id)">
              查看原始报文 <AppIcon name="forward" />
            </button>
            <button v-if="selectedMsg" class="btn-mini" @click="selectedMsg = null">清除选择</button>
          </div>
          <div v-if="selectedMsg" class="sec-body">
            <div class="msg-grid">
              <div><span>方法 / 响应</span>
                <b class="mono">{{ selectedMsg.method || selectedMsg.status_code }}</b></div>
              <div><span>时间</span>
                <b class="mono">{{ selectedMsg.timestamp?.toFixed(6) }}s</b></div>
              <div><span>源</span>
                <b class="mono">{{ selectedMsg.source_ip }}:{{ selectedMsg.source_port }}</b></div>
              <div><span>目的</span>
                <b class="mono">{{ selectedMsg.destination_ip }}:{{ selectedMsg.destination_port }}</b></div>
              <div class="wide"><span>Call-ID</span>
                <b class="mono">{{ selectedMsg.call_id || '—' }}</b></div>
              <div><span>From Tag</span>
                <b class="mono">{{ selectedMsg.from_tag || '—' }}</b></div>
              <div><span>To Tag</span>
                <b class="mono">{{ selectedMsg.to_tag || '—' }}</b></div>
              <div><span>CSeq</span>
                <b class="mono">{{ selectedMsg.cseq || '—' }}</b></div>
              <div><span>国标命令</span>
                <b>{{ selectedMsg.gb_command || '—' }}</b></div>
            </div>

            <div v-if="selectedMsg.sdp" class="sdp-block">
              <div class="blk-title">SDP 协商</div>
              <div class="msg-grid">
                <div><span>连接地址</span>
                  <b class="mono">{{ selectedMsg.sdp.connection_address || '—' }}</b></div>
                <div><span>媒体</span>
                  <b class="mono">
                    {{ (selectedMsg.sdp.media || []).map(m => `${m.type}/${m.port}/${m.protocol}`).join(', ') || '—' }}
                  </b></div>
                <div><span>setup</span>
                  <b class="mono">{{ selectedMsg.sdp.setup || '—' }}</b></div>
                <div><span>y= SSRC</span>
                  <b class="mono">{{ selectedMsg.sdp.y_ssrc || '—' }}</b></div>
                <div><span>方向</span>
                  <b>{{ selectedMsg.sdp.stream_mode || '—' }}</b></div>
                <div><span>TCP</span>
                  <b>{{ selectedMsg.sdp.is_tcp ? '是' : '否' }}</b></div>
              </div>
            </div>

            <div v-if="selectedMsg.body_preview" class="sdp-block">
              <div class="blk-title">正文</div>
              <pre class="body-pre">{{ selectedMsg.body_preview }}</pre>
            </div>
          </div>
          <div v-else class="empty-state bare">
            <div class="state-illustration" aria-hidden="true"><AppIcon name="signal" /></div>
            <p class="state-title">从时序图或消息表选择一条消息</p>
            <p class="state-detail">点击时序图中的一行，或用方向键浏览后按 Enter 选中。</p>
          </div>
        </div>

        <!-- 消息表 -->
        <div class="sec">
          <div class="sec-head">
            <span class="sec-num">≡</span>
            <span class="sec-title">消息明细</span>
            <span class="sec-sub">{{ filtered.length }} 条</span>
          </div>
          <div class="sec-body flush" style="max-height:340px;overflow:auto">
            <table class="tbl compact">
              <thead>
                <tr>
                  <th>时间</th><th>方法/响应</th><th>源 → 目的</th>
                  <th>CSeq</th><th>国标</th><th>报文</th>
                </tr>
              </thead>
              <tbody data-shortcut-list>
                <tr v-for="m in messageRows" :key="m.id"
                    data-shortcut-row
                    :class="{ active: selectedMsg?.id === m.id }"
                    tabindex="0" :aria-selected="selectedMsg?.id === m.id"
                    @click="onPick(m)" @keydown.enter.prevent="onPick(m)" @keydown.space.prevent="onPick(m)">
                  <td class="mono-sm">{{ m.timestamp.toFixed(3) }}</td>
                  <td>
                    <span class="method" :class="!m.is_request && /^[45]/.test(String(m.status_code)) ? 'bad' : ''">
                      {{ m.is_request ? m.method : m.status_code }}
                    </span>
                    <span v-if="!m.is_request && /^[45]/.test(String(m.status_code))" class="badge critical fail-tag">失败</span>
                  </td>
                  <td class="mono-sm truncate" style="max-width:240px">
                    {{ m.source_ip }} → {{ m.destination_ip }}
                  </td>
                  <td class="mono-sm">{{ m.cseq || '—' }}</td>
                  <td>
                    <span v-if="m.gb_command" class="badge brand">{{ m.gb_command }}</span>
                    <span v-else class="text-na">—</span>
                  </td>
                  <td class="mono-sm">{{ m.packet_id ? '#' + m.packet_id : '—' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-if="sipTruncated" class="message-limit">
              会话 SIP 消息仅加载前 {{ sip.value.length }} 条（共 {{ sipTotal }} 条）；请用方法或 Call-ID 过滤缩小范围。
            </p>
            <p v-else-if="filtered.length > MESSAGE_ROW_LIMIT" class="message-limit">
              仅显示前 {{ MESSAGE_ROW_LIMIT }} / {{ filtered.length }} 条；请用方法或 Call-ID 过滤缩小范围。
            </p>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 内容区卡片化：1px 线框、12px 圆角、面板阴影；数字等宽。 */
.sec { border: 1px solid var(--line); border-radius: 12px; box-shadow: var(--panel-shadow); }
.num, .mono, .mono-sm { font-variant-numeric: tabular-nums; }
.tbl tbody td { padding-top: 11px; padding-bottom: 11px; }

/* 共享状态类由 theme.css 全局定义；嵌在卡片/面板内的空态用 .bare 变体去框线。 */

/* 过滤预设做成显眼的分段控件：沿用全站 .seg，分段按钮提到 28px。 */
.preset-group { display: inline-flex; gap: 4px; flex-wrap: wrap; }
.preset-group.seg > button { height: 28px; font-size: var(--fs-sm, 12px); }
.fail-tag { margin-left: 6px; }
.layout {
  display: grid;
  grid-template-columns: var(--session-width) 16px minmax(0, 1fr);
  column-gap: 0;
  align-items: start;
}
.sip-divider { align-self:stretch; }
@media (max-width: 860px) {
  .layout { grid-template-columns: 1fr; row-gap:16px; }
  .sip-divider { display:none; }
}

.side {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  position: sticky; top: 78px;
  box-shadow: var(--panel-shadow);
}
.side-head {
  padding: 14px;
  background: var(--surface);
  border-bottom: 1px solid var(--line);
  font-size: 12px; font-weight: 600;
  display: flex; align-items: center; gap: 8px;
}
.cnt {
  font-size: 11.5px; padding: 0 6px;
  border-radius: 99px; background: var(--surface-3);
  color: var(--text-3); font-weight: 400;
}
.side-body { max-height: calc(100vh - 180px); overflow-y: auto; }

.sess {
  padding: 10px 13px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  transition: background-color 130ms ease;
}
.sess:hover { background: var(--surface-2); }
.sess.on {
  background: var(--brand-soft);
  border-left: 2px solid var(--color-data-primary);
  padding-left: 11px;
}
.sess:focus-visible { outline:2px solid var(--focus-ring); outline-offset:-2px; }
.se-top {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 3px;
}
.se-dev { font-size: 12px; color: var(--text-2); }
.se-meta { color: var(--text-4); font-size: 11.5px; margin-top: 2px; }

/* 阶段条 */
.lat-chip {
  font-size: 12px; color: var(--text-3);
}
.lat-chip b { color: var(--text-2); font-family: var(--font-mono); font-variant-numeric: tabular-nums; }

.phase-strip {
  display: flex; gap: 0;
  overflow-x: auto; padding: 16px 8px 12px;
}
/* 窄屏阶段条：6 个阶段横排在 390px 下放不下，改纵向时间线——
   每行“圆点 + 名称 + 时间 + 间隔”，不横向滚动。
   选择器带 .phase-strip 前缀，优先级高于后面的基础规则。 */
@media (max-width: 680px) {
  .phase-strip { flex-direction: column; overflow-x: visible; padding: 12px 14px; }
  .phase-strip .ph { flex-direction: row; align-items: baseline; min-width: 0; gap: 8px; padding: 2px 0; }
  .phase-strip .ph-node { width: 14px; flex: none; height: auto; align-self: stretch; align-items: flex-start; }
  .phase-strip .ph-dot { margin-top: 3px; }
  .phase-strip .ph-line { top: 13px; left: 50%; width: 1.5px; height: calc(100% - 11px); margin-left: -0.75px; }
  .phase-strip .ph-time { margin-left: auto; }
}
.ph {
  flex: 1; min-width: 88px;
  display: flex; flex-direction: column;
  align-items: center; gap: 3px;
  position: relative;
}
.ph-node {
  width: 100%; height: 14px;
  display: flex; align-items: center; justify-content: center;
  position: relative;
}
.ph-dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--text-4);
  border: 2px solid var(--surface);
  box-shadow: 0 0 0 1.5px var(--text-4);
  z-index: 2;
  transition: background-color 200ms ease, box-shadow 200ms ease;
}
.ph.info .ph-dot { background: var(--info); box-shadow: 0 0 0 1.5px var(--info); }
.ph.ok .ph-dot { background: var(--color-data-primary); box-shadow: 0 0 0 1.5px var(--color-data-primary); }
.ph.warn .ph-dot { background: var(--warning); box-shadow: 0 0 0 1.5px var(--warning); }
.ph.prov .ph-dot { background: var(--text-3); box-shadow: 0 0 0 1.5px var(--text-3); }

.ph-line {
  position: absolute; top: 50%;
  left: 50%; width: 100%; height: 1.5px;
  background: var(--line-strong);
  z-index: 1;
}
.ph-label {
  font-size: 12px; color: var(--text-2);
  white-space: nowrap; font-weight: 500;
}
.ph-time { font-size: 11px; color: var(--text-4); }
.ph-delta {
  font-size: 10.5px; color: var(--text-3);
  font-family: var(--font-mono); font-variant-numeric: tabular-nums;
}

.legend {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 11.5px; color: var(--text-4);
}
.legend i {
  width: 7px; height: 7px; border-radius: 2px;
  display: inline-block; margin-left: 7px;
}

/* 消息详情 */
.msg-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 0 24px;
  border-top: 1px solid var(--line);
}
.msg-grid > div {
  display: flex; flex-direction: column; gap: 3px;
  padding: 9px 0; border-bottom: 1px solid var(--line);
}
.msg-grid > div.wide { grid-column: 1 / -1; }
.msg-grid span { color: var(--text-4); font-size: 11.5px; }
.msg-grid b { color: var(--text); font-weight: 500; font-size: 12.5px; word-break: break-all; }

.sdp-block { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--line); }
.blk-title {
  font-size: 11.5px; color: var(--text-4);
  margin-bottom: 6px;
}
.method {
  font-family: var(--font-mono); font-size: 11.5px; color: var(--text-2);
  letter-spacing: .01em;
}
.method.bad { color: var(--critical); }
.message-limit { padding: 8px 12px; color: var(--text-4); font-size: var(--fs-xs); border-top: 1px solid var(--line); }
.body-pre {
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  padding: 12px 14px;
  font-family: var(--font-mono); font-size: 12px;
  color: var(--text-2); max-height: 280px;
  overflow: auto; white-space: pre-wrap;
  word-break: break-all; line-height: 1.7;
}
@media (min-width: 1300px) {
  .layout > .col { display:grid; grid-template-columns:minmax(0, 1.5fr) minmax(245px, 1fr); align-items:start; }
  .layout > .col > .sec { grid-column:1; min-width:0; }
  .layout > .col > .sip-message-panel {
    grid-column:2; grid-row:1 / span 3;
    max-height:calc(100dvh - var(--app-header-height) - 170px);
    overflow:auto;
  }
}
</style>
