<script setup>
/**
 * 共享状态组件：props 与行为不变，视觉复用 theme.css 的共享类
 * .empty-state / .loading-state / .error-state（插画占位区
 * .state-illustration + 标题 .state-title + 说明 .state-detail +
 * 下一步操作 .state-actions）。其他页面不用本组件时可直接用那套类名。
 */
defineProps({
  kind: { type: String, default: 'empty' },
  title: { type: String, required: true },
  detail: { type: String, default: '' },
  icon: { type: String, default: 'file' }
})
const stateClass = { empty: 'empty-state', loading: 'loading-state', error: 'error-state' }
</script>

<template>
  <div class="interface-state" :class="stateClass[kind] || 'empty-state'" :role="kind === 'error' ? 'alert' : 'status'">
    <div v-if="kind === 'loading'" class="state-illustration" aria-hidden="true"><span class="spin" /></div>
    <span v-else class="state-illustration"><AppIcon :name="kind === 'error' ? 'warning' : icon" /></span>
    <div class="state-text">
      <strong class="state-title">{{ title }}</strong>
      <p v-if="detail" class="state-detail">{{ detail }}</p>
    </div>
    <div v-if="$slots.default" class="state-actions"><slot /></div>
  </div>
</template>

<style scoped>
/* Layout, illustration, title/detail/action come from the shared
   .empty-state/.loading-state/.error-state classes in theme.css.
   main 的 .state-icon / .state-action（单数）/ .state-skeleton 在合并后
   模板里已无对应元素（分别被 .state-illustration / .state-actions /
   loading 时 .state-illustration 内的 .spin 取代），属死规则，丢弃；
   main 的 .state-text strong/p 字号与颜色由 theme.css 的 .state-title /
   .state-detail 接管，不再局部重复。 */
.interface-state { gap: var(--space-3); }
.state-text { min-width: 0; max-width: 46ch; overflow-wrap: anywhere; }
.state-text strong { font-family: var(--font-heading); }
.state-text p { margin: 4px 0 0; }
/* main 的 reduced-motion 意图（commit e9e7478，停骨架屏呼吸动画）平移到
   合并后模板里真正会动的元素 .spin 上；theme.css 全局 reduced-motion
   规则同样会停掉它，这里是显式保留。 */
@media (prefers-reduced-motion: reduce) {
  .state-illustration .spin { animation: none; }
}
</style>
