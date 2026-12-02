<!--
  工作台结果瀑布 · 诊断区正文（R4-F-01 首屏预算补偿，第二块）

  与 WorkbenchCodecBody.vue 同一模式：只拆正文、不拆外壳。
  <section id="sec-diag"> 与折叠头仍留在 WorkbenchView.vue，
  滚动监听与章节跳转不受影响。诊断列表只取前 8 条（与原地一致），
  点“会话 #N →”经 go-session 事件回父组件跳页。
  严重度 / 证据等级映射表与父组件同值（父组件的优先排查区仍在用，
  故两边各留一份，不抽共享模块——省一次静态 import）。
-->
<script setup>
// 与 WorkbenchView.vue 的 SEV_CLS / SEV_LABEL / EV_CLS / EV 同值。
const SEV_CLS = { critical: 'critical', warning: 'warning', info: 'info', unknown: 'unknown' }
const SEV_LABEL = { critical: '严重', warning: '警告', info: '提示', unknown: '未知' }
const EV = { confirmed: '已确认', suspected: '疑似', insufficient: '证据不足' }
const EV_CLS = { confirmed: 'ok', suspected: 'warning', insufficient: 'unknown' }

defineProps({
  diagnostics: { type: Array, required: true }
})
defineEmits(['go-session'])
</script>

<template>
  <div v-if="diagnostics.length" class="diag-list">
    <div v-for="d in diagnostics.slice(0, 8)" :key="d.id"
         class="diag-item" :class="d.severity">
      <div class="di-head">
        <span class="badge" :class="SEV_CLS[d.severity]">{{ SEV_LABEL[d.severity] || d.severity }}</span>
        <span class="di-rule mono">{{ d.rule_id }}</span>
        <span class="di-title">{{ d.title }}</span>
        <span class="spacer"></span>
        <span class="badge" :class="EV_CLS[d.evidence_level]">
          {{ EV[d.evidence_level] }}
        </span>
      </div>
      <div class="di-desc">{{ d.description }}</div>
      <div class="di-foot">
        <span v-if="d.device_id" class="mono-sm">设备 {{ d.device_id }}</span>
        <span v-if="d.timestamp != null" class="mono-sm">{{ d.timestamp.toFixed(2) }}s</span>
        <span v-if="d.session_id" class="di-link" @click="$emit('go-session', d.session_id)">
          会话 #{{ d.session_id }} →
        </span>
      </div>
    </div>
  </div>
  <div v-else class="empty">
    未发现异常
    <div class="hint">规则引擎未在该任务中检测到问题</div>
  </div>
</template>

<style scoped>
/* 诊断（自 WorkbenchView.vue 的 <style scoped> 原样移入，类名不变） */
.diag-list { display: flex; flex-direction: column; gap: 10px; }
.diag-item {
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  padding: 13px 16px;
  transition: border-color var(--dur) var(--ease);
}
.diag-item:hover { border-color: var(--line-strong); }

.di-head {
  display: flex; align-items: center; gap: 9px;
  flex-wrap: wrap; margin-bottom: 6px;
}
.di-rule { font-size: 11px; color: var(--text-4); }
.di-title { font-size: 13px; font-weight: 600; color: var(--text); }
.di-desc {
  font-size: 12.5px; color: var(--text-2);
  line-height: 1.72;
}
.di-foot {
  display: flex; gap: 16px; flex-wrap: wrap;
  margin-top: 8px; align-items: center;
}
.di-link {
  font-size: 11.5px; color: var(--brand-lt);
  cursor: pointer; font-weight: 500;
}
.di-link:hover { text-decoration: underline; }
</style>
