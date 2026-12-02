<script setup>
/**
 * 点播链路判定：把 SIP→协商→媒体→编码 四环节的状态排在一条链上。
 *
 * 之前工作台是自上而下的"结果瀑布"，读者需要自己把散落在各段的结论
 * 拼成"卡在哪一环"。这里把判定链提到最前面：每个环节直接给出状态、
 * 一句话结论和对应规则，让问题在第一屏就暴露。
 *
 * 环节状态来自后端 verdict.stages（规则结论），缺失时退化为按汇总统计
 * 推导的概览，并明确标注"非规则结论"。
 */
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'
import { useTaskStore } from '../stores/task'
import { stageState } from '../utils/metrics'
import RootCauseChain from './RootCauseChain.vue'

const store = useTaskStore()

const props = defineProps({
  stages: { type: Array, default: () => [] },
  derived: { type: Boolean, default: false },
  rootCause: { type: Object, default: null },
  actions: { type: Array, default: () => [] }
})

const LINK_ORDER = ['signal', 'negotiation', 'media', 'codec']

const LINK_LABEL = {
  signal: '信令事务',
  negotiation: 'SDP 协商',
  media: '媒体链路',
  codec: '编码与画面'
}

const links = computed(() => {
  const list = props.stages || []
  const byKey = {}
  list.forEach(s => { if (s && s.key) byKey[s.key] = s })
  return LINK_ORDER.map(key => {
    const stage = byKey[key]
    const state = stageState(stage?.status)
    return {
      key,
      name: stage?.label || LINK_LABEL[key],
      state,
      summary: stage?.summary || '未观察到该环节数据',
      ruleIds: Array.isArray(stage?.rule_ids) ? stage.rule_ids.filter(Boolean) : [],
      derived: !stage
    }
  })
})

// 每个环节对应的证据页：点整张卡就能去看该环节的原始证据。
// 带上首个规则 ID，落到诊断页时直接过滤到该规则。
const STAGE_TARGET = {
  signal: { name: 'sip' },
  negotiation: { name: 'diagnostics' },
  media: { name: 'media' },
  codec: { name: 'media' }
}

function stageTarget(key, ruleIds) {
  const target = STAGE_TARGET[key]
  if (!target || !store.currentTaskId) return null
  const query = { task: store.currentTaskId }
  if (target.name === 'diagnostics' && ruleIds && ruleIds.length) query.rule = ruleIds[0]
  return { name: target.name, query }
}

const brokenCount = computed(() =>
  links.value.filter(l => l.state.tone === 'critical').length)
const attentionCount = computed(() =>
  links.value.filter(l => l.state.tone === 'warning').length)

const chain = computed(() =>
  Array.isArray(props.rootCause?.chain) ? props.rootCause.chain : [])

const actions = computed(() => {
  const list = props.actions
  return Array.isArray(list) ? list.filter(a => typeof a === 'string' && a.trim()).slice(0, 4) : []
})
// F-08：与洞察页 hero 同款截断——超限时补「还有 N 条，见诊断页」。
const actionsTotal = computed(() => Array.isArray(props.actions)
  ? props.actions.filter(a => typeof a === 'string' && a.trim()).length
  : 0)
const actionsOverflow = computed(() => Math.max(0, actionsTotal.value - actions.value.length))

const confidenceLabel = computed(() => ({
  confirmed: '已确认',
  suspected: '疑似 · 需复核',
  insufficient: '证据不足'
}[props.rootCause?.confidence] || '待复核'))
</script>

<template>
  <section class="chain-block" aria-labelledby="chain-title">
    <div class="chain-head">
      <h2 id="chain-title" class="chain-title">点播链路判定</h2>
      <span class="chain-note">
        <template v-if="derived">由任务汇总推导 · 非规则结论</template>
        <template v-else>逐环节核对 · 状态来自规则结论</template>
      </span>
      <span class="spacer"></span>
      <span v-if="brokenCount" class="chain-tally crit">{{ brokenCount }} 环节阻断</span>
      <span v-else-if="attentionCount" class="chain-tally warn">{{ attentionCount }} 环节需关注</span>
      <span v-else class="chain-tally ok">全链路正常</span>
    </div>

    <ol class="chain-links">
      <li v-for="(l, idx) in links" :key="l.key" class="chain-link"
          :class="l.state.tone" :style="{ '--stagger': (idx * 45) + 'ms' }">
        <component :is="stageTarget(l.key, l.ruleIds) ? 'router-link' : 'div'"
                   class="chain-link-body"
                   :to="stageTarget(l.key, l.ruleIds) || undefined"
                   :title="stageTarget(l.key, l.ruleIds) ? '查看' + l.name + '证据' : undefined">
          <div class="chain-link-top">
            <span class="chain-link-name">{{ l.name }}</span>
            <span class="chain-link-state">
              <AppIcon :name="l.state.icon" />{{ l.state.label }}
            </span>
          </div>
          <p class="chain-link-sum">{{ l.summary }}</p>
          <p v-if="l.ruleIds.length" class="chain-link-ev">
            <!-- 卡片本身已经是链接，内部不能再嵌套 <a>，规则 ID 作为可读线索展示 -->
            <span v-for="rid in l.ruleIds" :key="rid" class="chain-link-rule">{{ rid }}</span>
          </p>
          <p v-else class="chain-link-ev chain-link-none">—</p>
        </component>
      </li>
    </ol>

    <!-- 根因链与下一步检查：说明"为什么"和"接下来做什么" -->
    <div v-if="rootCause || actions.length" class="chain-detail">
      <section v-if="rootCause" class="chain-panel">
        <header class="chain-panel-head">
          <span class="chain-panel-title">根因链</span>
          <span class="chain-panel-tag" :class="rootCause.confidence">
            {{ confidenceLabel }}
          </span>
        </header>
        <RootCauseChain class="chain-rc" :chain="chain" :next-check="rootCause.next_check || ''" />
      </section>

      <section v-if="actions.length" class="chain-panel">
        <header class="chain-panel-head">
          <span class="chain-panel-title">下一步检查</span>
          <span class="chain-panel-tag">{{ actionsTotal }} 项</span>
        </header>
        <ol class="chain-actions">
          <li v-for="(action, i) in actions" :key="i">
            <b>{{ i + 1 }}</b><span>{{ action }}</span>
          </li>
          <li v-if="actionsOverflow" class="chain-more">
            还有 {{ actionsOverflow }} 条，见<router-link :to="{ name: 'diagnostics', query: { task: store.currentTaskId } }">诊断页</router-link>
          </li>
        </ol>
      </section>
    </div>
  </section>
</template>

<style scoped>
.chain-block { margin-bottom: 20px; }

.chain-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.chain-title {
  margin: 0;
  font-size: 13px;
  font-weight: 650;
  letter-spacing: .01em;
  color: var(--text);
}
.chain-note { font-size: 11.5px; color: var(--text-4); }
.chain-tally {
  font-family: var(--font-data);
  font-size: 11px;
  font-weight: 650;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-3);
  color: var(--text-3);
}
.chain-tally.crit { background: var(--critical-soft); color: var(--critical); }
.chain-tally.warn { background: var(--warning-soft); color: var(--warning); }
.chain-tally.ok { background: var(--ok-soft); color: var(--ok); }

.chain-links {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  list-style: none;
  margin: 0;
  padding: 0;
}

.chain-link {
  position: relative;
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 13px 14px 12px;
  overflow: hidden;
  transition: border-color var(--dur) var(--ease), transform var(--dur) var(--ease),
              box-shadow var(--dur) var(--ease);
  /* 逐环节错峰入场，强化"这是一条链路"的空间连续感 */
  animation: chain-in var(--dur-lg) var(--ease-out) backwards;
  animation-delay: var(--stagger, 0ms);
}
.chain-link-body {
  display: block;
  color: inherit;
  text-decoration: none;
}
.chain-link-body:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: -2px;
  border-radius: var(--radius-sm);
}
@keyframes chain-in {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
.chain-link::before {
  content: "";
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  background: var(--unknown);
}
.chain-link.ok::before { background: var(--ok); }
.chain-link.warning::before { background: var(--warning); }
.chain-link.critical::before { background: var(--critical); }
.chain-link:hover {
  transform: translateY(-1px);
  border-color: var(--line-2);
  box-shadow: 0 3px 12px -8px rgb(0 0 0 / 28%);
}

.chain-link-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.chain-link-name {
  font-size: 12.5px;
  font-weight: 650;
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.chain-link-state {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: .04em;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--surface-3);
  color: var(--text-3);
  white-space: nowrap;
}
.chain-link.ok .chain-link-state { background: var(--ok-soft); color: var(--ok); }
.chain-link.warning .chain-link-state { background: var(--warning-soft); color: var(--warning); }
.chain-link.critical .chain-link-state { background: var(--critical-soft); color: var(--critical); }
.chain-link.info .chain-link-state { background: var(--info-soft); color: var(--info); }

.chain-link-sum {
  margin: 7px 0 0;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--text-2);
  overflow-wrap: anywhere;
}
.chain-link-ev {
  margin: 8px 0 0;
  font-family: var(--font-data);
  font-size: 11px;
  color: var(--text-4);
  overflow-wrap: anywhere;
}
.chain-link-none { color: var(--text-4); }
.chain-link-rule {
  display: inline-block;
  margin-right: 8px;
  padding: 1px 6px;
  border-radius: 4px;
  font-family: var(--font-data);
  font-size: 11px;
  color: var(--brand-lt);
  background: var(--brand-soft);
}

/* ---------- 根因链与下一步检查 ---------- */
.chain-detail {
  margin-top: 10px;
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
  gap: 10px;
}
.chain-panel {
  min-width: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  overflow: hidden;
}
.chain-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 14px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
}
.chain-panel-title {
  font-size: 12px;
  font-weight: 650;
  color: var(--text);
}
.chain-panel-tag {
  font-size: 10.5px;
  font-weight: 650;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-3);
  color: var(--text-3);
  white-space: nowrap;
}
.chain-panel-tag.confirmed { background: var(--ok-soft); color: var(--ok); }
.chain-panel-tag.suspected { background: var(--warning-soft); color: var(--warning); }
.chain-panel-tag.insufficient { background: var(--surface-3); color: var(--text-3); }

.chain-rc :deep(.rc-chain) {
  list-style: none;
  margin: 0;
  padding: 13px 14px 13px 14px;
  counter-reset: cstep;
}
.chain-rc :deep(.rc-chain) li {
  position: relative;
  counter-increment: cstep;
  padding: 0 0 13px 30px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--text-2);
}
.chain-rc :deep(.rc-chain) li::before {
  content: counter(cstep);
  position: absolute;
  left: 0; top: 1px;
  width: 19px; height: 19px;
  border-radius: 50%;
  display: grid; place-items: center;
  font: 600 10.5px var(--font-data);
  background: var(--surface-3);
  color: var(--text-3);
  border: 1px solid var(--line);
}
.chain-rc :deep(.rc-chain) li::after {
  content: "";
  position: absolute;
  left: 9px; top: 22px; bottom: 1px;
  width: 1px;
  background: var(--line);
}
.chain-rc :deep(.rc-chain) li:last-child { padding-bottom: 0; }
.chain-rc :deep(.rc-chain) li:last-child::after { display: none; }
.chain-rc :deep(.rc-step-break) {
  color: var(--text) !important;
  font-weight: 550;
}
.chain-rc :deep(.rc-step-break)::before {
  background: var(--critical-soft);
  color: var(--critical);
  border-color: var(--critical);
}

.chain-rc :deep(.rc-next) {
  margin: 0;
  padding: 10px 14px 12px;
  font-size: 12px;
  color: var(--text-3);
  border-top: 1px solid var(--line);
}

.chain-actions {
  list-style: none;
  margin: 0;
  padding: 13px 14px;
  display: grid;
  gap: 9px;
}
.chain-actions li {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr);
  gap: 9px;
  align-items: start;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--text-2);
}
.chain-actions b {
  font: 600 10.5px var(--font-data);
  color: var(--brand-lt);
  background: var(--brand-soft);
  border-radius: 4px;
  width: 18px; height: 18px;
  display: grid; place-items: center;
  margin-top: 1px;
}
/* F-08：截断余数行——不编号，占满整行。 */
.chain-actions .chain-more {
  grid-template-columns: minmax(0, 1fr);
  font-size: 12px;
  color: var(--text-3);
}
.chain-more a { color: var(--color-data-primary); }

@media (max-width: 1100px) {
  .chain-links { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .chain-detail { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 560px) {
  .chain-links { grid-template-columns: minmax(0, 1fr); }
}
@media (prefers-reduced-motion: reduce) {
  .chain-link { transition: none; animation: none; }
  .chain-link:hover { transform: none; }
}
</style>
