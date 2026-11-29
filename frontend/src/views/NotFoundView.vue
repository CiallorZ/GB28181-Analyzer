<script setup>
import { useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <div class="not-found">
    <p class="code">404</p>
    <h1>这个页面不存在</h1>
    <p class="hint">
      链接可能输错了，或者页面已经移动。
      <span v-if="route.path" class="path mono">{{ route.path }}</span>
    </p>
    <router-link to="/" class="btn">返回工作台</router-link>
    <router-link to="/tasks" class="btn ghost-btn">查看历史任务</router-link>
  </div>
</template>

<style scoped>
.not-found {
  max-width: 560px; margin: 12vh auto 0; text-align: center;
  padding: var(--space-7, 40px) 24px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: var(--panel-shadow);
}
.code { font-size: 56px; font-weight: 700; color: var(--text-4); margin: 0; line-height: 1; font-variant-numeric: tabular-nums; }
h1 { font-size: var(--fs-title, 19px); margin: 16px 0 8px; }
.hint { color: var(--text-3); font-size: var(--fs-body, 13px); margin: 0 0 24px; }
.path { display: block; margin-top: 8px; font-size: var(--fs-sm, 12px); word-break: break-all; }
.btn {
  display: inline-block; padding: 8px 20px; border-radius: var(--radius-sm);
  background: var(--color-action-bg); color: #fff; font-size: 14px;
}
.btn:hover { text-decoration: none; }
.ghost-btn {
  background: var(--surface-2); color: var(--text-2);
  border: 1px solid var(--line-2); margin-left: 8px;
}
.ghost-btn:hover { color: var(--text); }
</style>
