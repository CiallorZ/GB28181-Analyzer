<script setup>
/**
 * 会诊状态芯片（轻量展示组件，不发起任何请求）
 *
 * 挂载方式（由结论面组接线，本组件不改 InsightView / WorkbenchView）：
 *   <AiConsultStatusChip :status="consultStatus" />
 * 其中 consultStatus 取自 src/utils/aiStages.js 的 resolveConsultStatus()，
 * 输入是面板已有的 running / report / error / hasKey 四个状态，例如：
 *   const consultStatus = computed(() => resolveConsultStatus({
 *     running: running.value,
 *     report: report.value,
 *     error: err.value,
 *     hasKey: cfg.value.has_key
 *   }))
 * 面板内已有现成挂载示例：AiPanel.vue 头部下方状态条。
 *
 * Props：
 * - status: 'idle' | 'running' | 'done' | 'failed' | 'no-key'（默认 'idle'）
 *   对应文案：未会诊 / 会诊中 / 已完成 / 失败可重试 / 未配置密钥，规则诊断可用
 * - label: 可选，覆盖默认文案（不传则用 CONSULT_STATUS_LABELS）
 * 文案口径：只陈述会诊本身的状态，不暗示 AI 结论替代规则诊断。
 */
import { computed } from 'vue'
import { AI_CONSULT_STATUSES, CONSULT_STATUS_LABELS } from '../utils/aiStages'

const props = defineProps({
  status: {
    type: String,
    default: 'idle',
    validator: (value) => AI_CONSULT_STATUSES.includes(value)
  },
  label: { type: String, default: '' }
})

const text = computed(() => props.label || CONSULT_STATUS_LABELS[props.status] || CONSULT_STATUS_LABELS.idle)
</script>

<template>
  <span class="ai-chip" :data-status="status" role="status">
    <i class="ai-chip-dot" aria-hidden="true"></i>
    <span>{{ text }}</span>
  </span>
</template>

<style scoped>
.ai-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 28px;
  padding: 3px 10px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--surface);
  color: var(--text-2);
  font-size: var(--fs-xs, 11px);
  font-weight: 600;
  line-height: 1.4;
  white-space: nowrap;
}
.ai-chip-dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-4);
}
.ai-chip[data-status="running"] {
  border-color: var(--status-ai);
  background: color-mix(in srgb, var(--status-ai) 12%, var(--surface));
  color: var(--status-ai);
}
.ai-chip[data-status="running"] .ai-chip-dot { background: var(--status-ai); }
.ai-chip[data-status="done"] {
  border-color: var(--ok);
  background: var(--ok-soft);
  color: var(--ok);
}
.ai-chip[data-status="done"] .ai-chip-dot { background: var(--ok); }
.ai-chip[data-status="failed"] {
  border-color: var(--critical);
  background: var(--critical-soft);
  color: var(--critical);
}
.ai-chip[data-status="failed"] .ai-chip-dot { background: var(--critical); }
.ai-chip[data-status="no-key"] {
  border-color: var(--warning);
  background: var(--warning-soft);
  color: var(--warning);
}
.ai-chip[data-status="no-key"] .ai-chip-dot { background: var(--warning); }
@media (prefers-reduced-motion: no-preference) {
  .ai-chip[data-status="running"] .ai-chip-dot { animation: ai-chip-pulse 1.2s ease-in-out infinite; }
  @keyframes ai-chip-pulse { 0%, 100% { opacity: .35; } 50% { opacity: 1; } }
}
</style>
