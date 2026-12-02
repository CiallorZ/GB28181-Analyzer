<template>
  <div class="err-box" role="alert">
    <p>组件加载失败，可能是旧版缓存或部署中途刷新导致。请刷新页面重试。</p>
    <button type="button" @click="reload">刷新页面</button>
  </div>
</template>

<script setup>
defineProps({ error: { type: Error, default: null } })

function reload() { window.location.reload() }
</script>

<style scoped>
.err-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: flex-start;
}
.err-box button {
  cursor: pointer;
}
</style>
