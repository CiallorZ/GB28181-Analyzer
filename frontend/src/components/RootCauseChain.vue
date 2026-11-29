<script setup>
/**
 * 根因链（共享渲染）。
 *
 * 洞察页和工作台的链路判定都要展示"从信令到媒体的观察链"，
 * 之前两处各写一套 ol/li 结构与连接线样式，语义相同但呈现不同。
 * 这里抽出数据与结构，样式由调用方通过 class 决定，保留两种呈现方式。
 */
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  /** root_cause.chain：按发生顺序排列的观察步骤 */
  chain: { type: Array, default: () => [] },
  /** root_cause.next_check：下一步该做什么 */
  nextCheck: { type: String, default: '' },
  /** 置信度标签文案 */
  confidenceLabel: { type: String, default: '' },
  /** 置信度语义类名（confirmed / suspected / insufficient） */
  confidenceTone: { type: String, default: '' }
})

const steps = computed(() =>
  (props.chain || []).filter(s => typeof s === 'string' && s.trim()))
</script>

<template>
  <div class="rc-root">
    <ol v-if="steps.length" class="rc-chain">
      <li v-for="(step, i) in steps" :key="i" class="rc-step"
          :class="{ 'rc-step-break': i === steps.length - 1 && steps.length > 1 }">
        {{ step }}
      </li>
    </ol>
    <p v-else class="rc-empty">尚未形成根因链，需补充覆盖信令与媒体路径的抓包。</p>
    <p v-if="nextCheck" class="rc-next">
      <AppIcon name="forward" /> 下一步 · {{ nextCheck }}
    </p>
  </div>
</template>

<style scoped>
.rc-root { min-width: 0; }
.rc-empty {
  margin: 0;
  padding: 13px 14px;
  font-size: 12.5px;
  color: var(--text-4);
}
.rc-next {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--text-3);
}
.rc-next .app-icon { width: 13px; height: 13px; }
</style>
