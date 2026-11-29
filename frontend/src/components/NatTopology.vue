<script setup>
/**
 * NAT / SDP 端口偏差拓扑。
 *
 * 只渲染后端 /tasks/:id/nat-topology 给出的声明与实际地址；没有 SDP 或
 * 没有 RTP 时不画对应连线，不伪造流向。实线 = 抓包实际，虚线 = SDP 声明。
 */
import { computed, ref } from 'vue'

const props = defineProps({
  sessions: { type: Array, default: () => [] },
  compact: { type: Boolean, default: false }
})

const active = ref(null)

const toneClass = (item) => {
  const mismatch = (item.mismatches || []).some(m => ['ip', 'port'].includes(m.kind))
  return mismatch ? 'error' : 'primary'
}

function nodeMap(item) {
  const map = {}
  for (const node of item.nodes || []) map[node.kind] = node
  return map
}

const ordered = computed(() => props.sessions || [])

function detailOf(item) {
  const parts = []
  if (item.nat) parts.push(`NAT 出口 ${item.nat.public_ip}${item.nat.public_port != null ? ':' + item.nat.public_port : ''}（${item.nat.basis}，推断/疑似）`)
  for (const edge of item.edges || []) {
    if (['actual', 'inferred', 'declared', 'control'].includes(edge.kind)) {
      parts.push(`${edge.label}（${evidenceLabel(edge)}）：${edge.detail}`)
    }
  }
  for (const mismatch of item.mismatches || []) parts.push(mismatch.message)
  return parts.join('；')
}

function edgeOf(item, kind) {
  return (item.edges || []).find(edge => edge.kind === kind)
}

function evidenceLabel(edge) {
  return { confirmed: '已观测', suspected: '推断/疑似', declared: '声明' }[
    edge?.evidence] || '未分级'
}

function activate(key) {
  active.value = active.value === key ? null : key
}
</script>

<template>
  <div class="nat-topology">
    <div v-if="!ordered.length" class="topo-empty">
      <strong>没有可用于拓扑核对的会话</strong>
      <p>后端只使用已解析的 SDP 与 RTP 五元组；两者都没有时不会推断流向。</p>
    </div>

    <article v-for="item in ordered" :key="item.session_id" class="topo-card"
             :class="toneClass(item)">
      <header class="topo-head">
        <div>
          <h3>会话 #{{ item.session_id }} · {{ item.device_id || '未知设备' }}</h3>
          <p>{{ item.summary }}</p>
        </div>
        <span class="topo-confidence" :class="item.confidence">{{ {
          confirmed: '已确认', suspected: '疑似', insufficient: '证据不足'
        }[item.confidence] || '待复核' }}</span>
      </header>

      <svg class="topo-svg" viewBox="0 0 640 148" role="group"
           :aria-label="`${item.device_id || '设备'} 到媒体接收端的拓扑。${item.summary}`">
        <defs>
          <marker id="nat-arrow" viewBox="0 0 10 10" refX="8" refY="5"
                  markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="var(--color-data-primary)" />
          </marker>
          <marker id="nat-arrow-error" viewBox="0 0 10 10" refX="8" refY="5"
                  markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="var(--color-status-error)" />
          </marker>
        </defs>
        <g class="topo-edge control" tabindex="0" role="button"
           :aria-label="`SIP 控制路径（声明）：${edgeOf(item, 'control')?.detail || ''}`"
           @click="activate('control-' + item.session_id, item)"
           @keydown.enter.prevent="activate('control-' + item.session_id, item)"
           @keydown.space.prevent="activate('control-' + item.session_id, item)">
          <line x1="438" y1="34" x2="86" y2="34" stroke-dasharray="3 4" />
          <text x="262" y="26">SIP 控制（声明）</text>
        </g>

        <g v-if="item.actual && !nodeMap(item).nat" class="topo-edge actual" :class="{ mismatch: toneClass(item) === 'error' }"
           tabindex="0" role="button"
           :aria-label="`RTP 实际流向（${evidenceLabel(edgeOf(item, 'actual'))}）：${edgeOf(item, 'actual')?.detail || ''}`"
           @click="activate('actual-' + item.session_id, item)"
           @keydown.enter.prevent="activate('actual-' + item.session_id, item)"
           @keydown.space.prevent="activate('actual-' + item.session_id, item)">
          <line x1="105" y1="104" x2="535" y2="104"
             :marker-end="toneClass(item) === 'error' ? 'url(#nat-arrow-error)' : 'url(#nat-arrow)'" />
          <text x="320" y="96">RTP 实际（五元组）</text>
        </g>
        <template v-else-if="item.actual">
          <!-- 设备 → NAT 是推断映射，只能画虚线；实线只保留实际五元组段。 -->
          <g class="topo-edge inferred" tabindex="0" role="button"
             :aria-label="`推断 NAT 映射（${evidenceLabel(edgeOf(item, 'inferred'))}）：${edgeOf(item, 'inferred')?.detail || ''}`"
             @click="activate('inferred-' + item.session_id, item)"
             @keydown.enter.prevent="activate('inferred-' + item.session_id, item)"
             @keydown.space.prevent="activate('inferred-' + item.session_id, item)">
            <line x1="105" y1="104" x2="180" y2="104" stroke-dasharray="5 5" />
            <text x="142" y="96">推断 NAT</text>
          </g>
          <g class="topo-edge actual" :class="{ mismatch: toneClass(item) === 'error' }"
             tabindex="0" role="button"
             :aria-label="`RTP 实际流向（${evidenceLabel(edgeOf(item, 'actual'))}）：${edgeOf(item, 'actual')?.detail || ''}`"
             @click="activate('actual-' + item.session_id, item)"
             @keydown.enter.prevent="activate('actual-' + item.session_id, item)"
             @keydown.space.prevent="activate('actual-' + item.session_id, item)">
            <line x1="270" y1="104" x2="535" y2="104"
               :marker-end="toneClass(item) === 'error' ? 'url(#nat-arrow-error)' : 'url(#nat-arrow)'" />
            <text x="410" y="96">RTP 实际（五元组）</text>
          </g>
        </template>

        <g v-if="item.declared" class="topo-edge declared" :class="{ mismatch: toneClass(item) === 'error' }"
           tabindex="0" role="button"
           :aria-label="`SDP 声明路径（${evidenceLabel(edgeOf(item, 'declared'))}）：${edgeOf(item, 'declared')?.detail || ''}`"
           @click="activate('declared-' + item.session_id, item)"
           @keydown.enter.prevent="activate('declared-' + item.session_id, item)"
           @keydown.space.prevent="activate('declared-' + item.session_id, item)">
          <line x1="105" y1="70" x2="535" y2="70" stroke-dasharray="5 5"
             :marker-end="toneClass(item) === 'error' ? 'url(#nat-arrow-error)' : 'url(#nat-arrow)'" />
          <text x="330" y="62">SDP 声明（虚线）</text>
        </g>

        <g v-for="node in item.nodes" :key="node.id" class="topo-node"
           :class="[node.kind, node.tone]"
           :transform="`translate(${
             node.kind === 'device' ? 60 :
             node.kind === 'nat' ? 225 :
             node.kind === 'platform' ? 390 : 580
           }, ${node.kind === 'platform' ? 34 : 92})`"
           tabindex="0" role="button"
           :aria-label="`${node.label}，地址 ${node.address}`"
           @click="activate(node.id, item)"
           @keydown.enter.prevent="activate(node.id, item)"
           @keydown.space.prevent="activate(node.id, item)">
          <rect x="-45" y="-16" width="90" height="34" rx="7" />
          <text class="node-label" y="-2">{{ node.label }}</text>
          <text class="node-addr mono" y="13">{{ node.address }}</text>
          <title>{{ node.label }} · {{ node.address }}</title>
        </g>

        <g v-if="nodeMap(item).nat" class="topo-mismatch-badge" transform="translate(225, 126)">
          <rect x="-36" y="-9" width="72" height="17" rx="8" />
          <text y="3">地址不一致</text>
        </g>
      </svg>

      <div class="topo-legend" aria-hidden="true">
        <span><i class="solid" />实线：实际五元组（已观测）</span>
        <span><i class="dashed" />虚线：SDP 声明 / NAT 推断</span>
        <span>点击或 Tab + Enter 查看说明与证据等级</span>
      </div>

      <p v-if="active && String(active).endsWith(String(item.session_id))" class="topo-detail" role="status">
        {{ detailOf(item) }}
      </p>

      <ul v-if="(item.mismatches || []).length" class="topo-mismatches">
        <li v-for="(mismatch, i) in item.mismatches" :key="i" :class="mismatch.kind">
          <span class="mismatch-kind">{{ {
            ip: 'IP 不一致', port: '端口不一致',
            sdp_missing: '缺少 SDP', media_missing: '未捕获 RTP'
          }[mismatch.kind] || mismatch.kind }}</span>
          <span>{{ mismatch.message }}</span>
        </li>
      </ul>

      <details class="topo-text">
        <summary>纯文本拓扑摘要</summary>
        <p>{{ detailOf(item) }}</p>
        <ul>
          <li v-for="node in item.nodes" :key="node.id">{{ node.label }}：{{ node.address }}</li>
        </ul>
      </details>
    </article>
  </div>
</template>

<style scoped>
.nat-topology { display: grid; gap: var(--space-3); }
.topo-empty {
  padding: var(--space-4);
  border: 1px dashed var(--line-2);
  border-radius: var(--radius);
  color: var(--text-3);
  font-size: var(--fs-sm);
}
.topo-empty strong { display: block; color: var(--text-2); margin-bottom: 4px; }
.topo-card {
  border: 1px solid var(--line);
  border-left: 3px solid var(--color-data-primary);
  border-radius: var(--radius);
  padding: var(--space-3) var(--space-4) var(--space-4);
  background: var(--surface);
}
.topo-card.error { border-left-color: var(--color-status-error); }
.topo-head {
  display: flex; align-items: flex-start; justify-content: space-between;
  gap: var(--space-3); margin-bottom: var(--space-2);
}
.topo-head h3 { margin: 0; font-size: var(--fs-body); font-weight: 650; color: var(--text); }
.topo-head p { margin: 3px 0 0; font-size: var(--fs-xs); color: var(--text-3); }
.topo-confidence {
  flex: none; padding: 2px 8px; border-radius: 999px;
  font-size: 10.5px; font-weight: 650; white-space: nowrap;
  background: var(--surface-3); color: var(--text-3);
}
.topo-confidence.confirmed { background: var(--ok-soft); color: var(--ok); }
.topo-confidence.suspected { background: var(--warning-soft); color: var(--warning); }
.topo-svg { width: 100%; height: auto; color: var(--color-data-primary); }
.topo-edge line { stroke: currentColor; stroke-width: 2; }
.topo-edge text { fill: var(--text-3); font-size: 10.5px; text-anchor: middle; }
.topo-edge.declared line { color: var(--color-data-primary); opacity: .8; }
.topo-edge.actual line { color: var(--color-data-primary); }
.topo-edge.mismatch line { color: var(--color-status-error); }
.topo-edge:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 3px; }
.topo-node rect { fill: var(--surface-2); stroke: var(--line-2); stroke-width: 1; }
.topo-node .node-label { fill: var(--text); font-size: 11px; font-weight: 650; text-anchor: middle; }
.topo-node .node-addr { fill: var(--text-3); font-size: 8.5px; text-anchor: middle; }
.topo-node.media rect,
.topo-node.nat rect { stroke: var(--color-data-primary); }
.topo-node.nat rect { stroke: var(--warning); }
.topo-node.error rect { stroke: var(--color-status-error); }
.topo-node:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
.topo-mismatch-badge rect { fill: var(--critical-soft); stroke: var(--color-status-error); }
.topo-mismatch-badge text { fill: var(--critical); font-size: 9.5px; font-weight: 650; text-anchor: middle; }
.topo-legend {
  display: flex; flex-wrap: wrap; gap: var(--space-3);
  font-size: 10.5px; color: var(--text-4); margin-top: 4px;
}
.topo-legend span { display: inline-flex; align-items: center; gap: 5px; }
.topo-legend i { width: 18px; height: 0; border-top: 2px solid var(--color-data-primary); }
.topo-legend i.dashed { border-top-style: dashed; }
.topo-detail {
  margin: var(--space-2) 0 0; padding: 8px 10px;
  border-radius: var(--radius-xs); background: var(--surface-2);
  font-size: var(--fs-xs); line-height: 1.6; color: var(--text-2);
}
.topo-mismatches { list-style: none; margin: var(--space-3) 0 0; padding: 0; display: grid; gap: 5px; }
.topo-mismatches li {
  display: grid; grid-template-columns: max-content minmax(0, 1fr);
  gap: 8px; font-size: var(--fs-xs); color: var(--text-2);
  padding-left: 8px; border-left: 2px solid var(--warning);
}
.topo-mismatches li.ip,
.topo-mismatches li.port { border-left-color: var(--color-status-error); }
.mismatch-kind { color: var(--warning); font-weight: 650; }
.topo-mismatches li.ip .mismatch-kind,
.topo-mismatches li.port .mismatch-kind { color: var(--critical); }
.topo-text { margin-top: var(--space-2); font-size: var(--fs-xs); color: var(--text-3); }
.topo-text summary { cursor: pointer; }
.topo-text ul { margin: 6px 0 0; padding-left: 16px; line-height: 1.7; }
@media (max-width: 620px) {
  .topo-head { flex-wrap: wrap; }
}
</style>