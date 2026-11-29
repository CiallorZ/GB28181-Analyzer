<script setup>
import { useTaskStore } from '../stores/task'

// Props 与调用约定保持不变（SipView / MediaView / DiagnosticsView 三处正在复用）：
// focus 仍为必填，决定打开面板时建议的会诊视角；label 仍可传，
// 不传时默认文案为“用 AI 复核本页结论”。点击仍走 store.openAiPanel(focus)。
// 无 Key 时按钮同样可点：是否配密钥由面板内判断，点开后面板会提示配置，不卡人。
defineProps({
  focus: { type: String, required: true },
  label: { type: String, default: '用 AI 复核本页结论' }
})
const store = useTaskStore()
</script>

<template>
  <button v-if="store.task?.status === 'completed'" type="button" class="ai-focus"
          data-cue="confirm" :title="label" @click="store.openAiPanel(focus)">
    <span class="ai-focus-mark" aria-hidden="true"><img src="/brand/deepseek.svg" alt="" width="18" height="18"></span>
    <span class="ai-focus-copy">
      <span class="ai-focus-eyebrow">请专家看一眼</span>
      <span class="ai-focus-label">{{ label }}</span>
    </span>
    <span class="ai-focus-arrow" aria-hidden="true">→</span>
  </button>
</template>

<style scoped>
.ai-focus {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-height: 44px;
  padding: 6px 14px 6px 8px;
  border: 1px solid var(--status-ai);
  border-radius: 12px;
  background: var(--status-ai);
  color: var(--bg);
  font: inherit;
  text-align: left;
  cursor: pointer;
  box-shadow: var(--shadow-lift, var(--panel-shadow));
  transition: filter var(--dur) var(--ease), box-shadow var(--dur) var(--ease), translate var(--dur) var(--ease-out);
}
.ai-focus:hover { filter: brightness(1.08); translate: 0 -1px; }
.ai-focus:active { translate: 0; }
.ai-focus:focus-visible { outline: 2px solid var(--status-ai); outline-offset: 2px; }
.ai-focus-mark {
  flex: none;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: color-mix(in srgb, var(--bg) 88%, transparent);
}
.ai-focus-mark img { object-fit: contain; }
.ai-focus-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; line-height: 1.35; }
.ai-focus-eyebrow {
  font-size: var(--fs-xs, 11px);
  font-weight: 600;
  opacity: .82;
}
.ai-focus-label {
  font-size: var(--fs-body, 13px);
  font-weight: 650;
  white-space: nowrap;
}
.ai-focus-arrow { margin-left: 2px; font-size: var(--fs-h, 15px); font-weight: 600; }
</style>
