<script setup>
/** 候选配对列表：默认不选中，工程师逐条确认后才传给对比快照。 */
import { computed } from 'vue'
import { candidateKey, confidenceLabel, isSelected, timeDeltaText } from '../utils/pairing'

const props = defineProps({
  items: { type: Array, default: () => [] },
  selected: { type: Array, default: () => [] },
  reason: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  windowSeconds: { type: Number, default: 3 }
})
const emit = defineEmits(['toggle'])

const rows = computed(() => props.items || [])
</script>

<template>
  <div class="compare-candidates">
    <div v-if="loading" class="cand-state" role="status">正在计算候选配对…</div>
    <div v-else-if="!rows.length" class="cand-state empty">
      <strong>没有可用的候选配对</strong>
      <p>{{ reason || `两侧抓包在 ±${windowSeconds} 秒内没有足够的共同信号。候选不会被自动绑定。` }}</p>
    </div>
    <ul v-else class="cand-list">
      <li v-for="item in rows" :key="candidateKey(item)" class="cand-row"
          :class="[item.confidence, { chosen: isSelected(selected, item) }]">
        <label class="cand-check">
          <input type="checkbox" :checked="isSelected(selected, item)"
                 @change="emit('toggle', candidateKey(item))" />
          <span class="sr-only">确认绑定会话 A#{{ item.session_a.id }} 与会话 B#{{ item.session_b.id }}</span>
        </label>
        <div class="cand-body">
          <div class="cand-pair">
            <span class="cand-side">
              <b>A#{{ item.session_a.id }}</b>
              <small>{{ item.session_a.device_id || '设备未知' }} · {{ item.session_a.call_ids?.[0] || '无 Call-ID' }}</small>
            </span>
            <span class="cand-arrow" aria-hidden="true">↔</span>
            <span class="cand-side">
              <b>B#{{ item.session_b.id }}</b>
              <small>{{ item.session_b.device_id || '设备未知' }} · {{ item.session_b.call_ids?.[0] || '无 Call-ID' }}</small>
            </span>
            <span class="cand-score">
              <span class="badge" :class="item.confidence === 'high' ? 'ok'
                : item.confidence === 'medium' ? 'warning' : 'unknown'">
                置信度 {{ confidenceLabel(item.confidence) }} · {{ item.score }}
              </span>
              <small>{{ timeDeltaText(item.time_delta) }}</small>
            </span>
          </div>
          <ul class="cand-evidence">
            <li v-for="evidence in item.evidence" :key="evidence.key" :title="evidence.detail">
              <span class="ev-key">{{ evidence.label }}</span>
              <code v-if="evidence.detail">{{ evidence.detail }}</code>
            </li>
          </ul>
        </div>
      </li>
    </ul>
    <p v-if="rows.length" class="cand-note">
      只有勾选并创建快照的配对才会进入对比结论；未勾选的候选不会自动绑定。
    </p>
  </div>
</template>

<style scoped>
.compare-candidates { display: grid; gap: var(--space-2); }
.cand-state {
  padding: var(--space-3) var(--space-4);
  border: 1px dashed var(--line-2); border-radius: var(--radius);
  font-size: var(--fs-sm); color: var(--text-3);
}
.cand-state.empty strong { display: block; color: var(--text-2); margin-bottom: 4px; }
.cand-list { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); }
.cand-row {
  display: grid; grid-template-columns: 24px minmax(0, 1fr);
  gap: var(--space-2); padding: var(--space-3);
  border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface);
}
.cand-row.high { border-left: 3px solid var(--ok); }
.cand-row.medium { border-left: 3px solid var(--warning); }
.cand-row.low { border-left: 3px solid var(--text-4); }
.cand-row.chosen { background: var(--bg-selected); }
.cand-check { display: grid; place-items: start center; padding-top: 4px; }
.cand-check input { width: 16px; height: 16px; accent-color: var(--color-data-primary); }
.cand-pair {
  display: flex; align-items: center; gap: var(--space-2);
  flex-wrap: wrap; font-size: var(--fs-sm);
}
.cand-side { display: grid; gap: 2px; min-width: 0; }
.cand-side b { color: var(--text); font-family: var(--font-data); font-size: var(--fs-xs); }
.cand-side small { color: var(--text-3); font-size: 10.5px; overflow-wrap: anywhere; }
.cand-arrow { color: var(--text-4); }
.cand-score { margin-left: auto; display: grid; gap: 2px; justify-items: end; }
.cand-score small { color: var(--text-4); font-size: 10.5px; }
.cand-evidence {
  list-style: none; margin: var(--space-2) 0 0; padding: 0;
  display: flex; flex-wrap: wrap; gap: 5px;
}
.cand-evidence li {
  display: inline-flex; align-items: baseline; gap: 4px;
  padding: 1px 6px; border-radius: var(--radius-xs);
  background: var(--surface-2); border: 1px solid var(--line);
  font-size: 10.5px; color: var(--text-3);
}
.ev-key { color: var(--text-2); font-weight: 600; }
.cand-evidence code { font-size: 10px; color: var(--text-4); }
.cand-note { margin: 0; font-size: var(--fs-xs); color: var(--text-4); }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); clip-path: inset(50%); white-space: nowrap;
}
</style>