<script setup>
/**
 * 自定义确认框：替代原生 confirm()，与深色主题一致。
 *
 * 用法（父组件用 v-if 控制显隐）：
 *   <ConfirmDialog v-if="dialog" :title="dialog.title" :body="dialog.body"
 *     danger confirm-label="确定删除" @confirm="onYes" @cancel="dialog = null" />
 * 也可以用 promise 式 askConfirm 包装（见 TasksView / SettingsView）。
 */
import { onMounted, onUnmounted, ref } from 'vue'

defineProps({
  title: { type: String, required: true },
  body: { type: String, default: '' },
  confirmLabel: { type: String, default: '确定' },
  cancelLabel: { type: String, default: '取消' },
  danger: { type: Boolean, default: false }
})
const emit = defineEmits(['confirm', 'cancel'])

const cancelBtn = ref(null)
onMounted(() => cancelBtn.value?.focus())
function onKey(e) {
  if (e.key === 'Escape') emit('cancel')
}
onMounted(() => window.addEventListener('keydown', onKey))
onUnmounted(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="cd-overlay" @click.self="$emit('cancel')">
    <div class="cd-dialog" role="alertdialog" aria-modal="true" :aria-label="title">
      <h2 class="cd-title">{{ title }}</h2>
      <p v-if="body" class="cd-body">{{ body }}</p>
      <div class="cd-actions">
        <button ref="cancelBtn" type="button" class="btn" @click="$emit('cancel')">{{ cancelLabel }}</button>
        <button type="button" class="btn" :class="danger ? 'danger' : 'primary'" @click="$emit('confirm')">{{ confirmLabel }}</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cd-overlay {
  position: fixed; inset: 0; z-index: 200;
  display: flex; align-items: center; justify-content: center;
  padding: 16px; background: rgba(0, 0, 0, .55);
}
.cd-dialog {
  width: min(440px, 100%);
  background: var(--surface); color: var(--text);
  border: 1px solid var(--line-strong); border-radius: var(--radius);
  padding: 18px 20px;
  box-shadow: 0 12px 40px rgba(0, 0, 0, .35);
}
.cd-title { font-size: 15px; margin: 0 0 8px; }
.cd-body { font-size: 13px; line-height: 1.75; color: var(--text-2); margin: 0; white-space: pre-line; }
.cd-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
</style>
