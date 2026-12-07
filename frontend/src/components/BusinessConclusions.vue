<script setup>
import { computed } from 'vue'

// 业务结论列表：verdict.business_conclusions 的直呈。
// 每项 { title, summary, kind }，summary 是后端按解析出的报文内容
// 生成的一句话结论（只陈述已解析事实，缺失时写“未观察到”）。
// 无结论时不渲染任何内容，由调用方用 v-if 控制。
const props = defineProps({
  conclusions: { type: Array, default: () => [] }
})

const items = computed(() =>
  (props.conclusions || []).filter(
    (c) => c && typeof c.summary === 'string' && c.summary.trim()
  )
)
</script>

<template>
  <section v-if="items.length" class="biz-conclusions" aria-labelledby="biz-conclusions-title">
    <div class="biz-head">
      <h2 id="biz-conclusions-title" class="biz-title">业务结论</h2>
      <p class="biz-sub">报文内容解析结果 · 先看结论，明细在下面</p>
    </div>
    <ul class="biz-list">
      <li v-for="(c, i) in items" :key="i" class="biz-item">
        <strong v-if="c.title" class="biz-item-title">{{ c.title }}</strong>
        <p class="biz-item-summary">{{ c.summary }}</p>
      </li>
    </ul>
  </section>
</template>

<style scoped>
/* 结论列表：单层表面 + 行间分隔线，不套嵌套卡片；
   外圆角、边框、阴影沿用既有 panel 语义 token。 */
.biz-conclusions {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  box-shadow: var(--panel-shadow);
  padding: var(--space-4);
}

.biz-head {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
}

.biz-title {
  margin: 0;
  font-size: var(--fs-md, 15px);
  font-weight: 700;
  color: var(--text);
}

.biz-sub {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--text-3);
}

.biz-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.biz-item {
  padding-block: var(--space-3);
}

.biz-item + .biz-item {
  border-top: 1px solid var(--line);
}

.biz-item-title {
  display: block;
  font-size: var(--fs-sm);
  font-weight: 700;
  color: var(--text);
  margin-bottom: 2px;
}

.biz-item-summary {
  margin: 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-2);
  overflow-wrap: anywhere;
}
</style>
