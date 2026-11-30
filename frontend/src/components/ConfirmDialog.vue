<script setup>
/**
 * 自定义确认框：替代原生 confirm()，与深色主题一致。
 *
 * 用法（父组件用 v-if 控制显隐）：
 *   <ConfirmDialog v-if="dialog" :title="dialog.title" :body="dialog.body"
 *     danger confirm-label="确定删除" @confirm="onYes" @cancel="dialog = null" />
 * 也可以用 promise 式 askConfirm 包装（见 TasksView / SettingsView）。
 *
 * 键盘行为：挂载时聚焦取消按钮；Tab 在两个按钮间循环（焦点陷阱），
 * 关闭后焦点回到打开对话框前聚焦的触发元素；ESC 只取消最上层对话框
 * （多个框同时存在时，后挂载的在栈顶，先响应）。
 */
import { onMounted, onUnmounted, ref, useId } from 'vue'
import { confirmDialogStack as openDialogs } from '../utils/confirmStack'

defineProps({
  title: { type: String, required: true },
  body: { type: String, default: '' },
  confirmLabel: { type: String, default: '确定' },
  cancelLabel: { type: String, default: '取消' },
  danger: { type: Boolean, default: false }
})
const emit = defineEmits(['confirm', 'cancel'])

const cancelBtn = ref(null)
const confirmBtn = ref(null)
const dialogEl = ref(null)
const bodyId = useId()
const titleId = useId()

// 打开的对话框栈（confirmStack.js 的模块级单例，所有实例共享）：
// 只有栈顶响应 ESC 与 Tab 陷阱，避免 TasksView 里 purgeNotice 与 confirmState
// 同时存在时 ESC 一起取消。
const token = {}

let triggerEl = null
function focusables() {
  if (!dialogEl.value) return []
  return [...dialogEl.value.querySelectorAll('button')].filter(b => !b.disabled)
}

function onKey(e) {
  // 不是最上层时不响应：背后对话框的 Tab/ESC 交给栈顶处理。
  if (openDialogs[openDialogs.length - 1] !== token) return
  if (e.key === 'Escape') {
    emit('cancel')
    return
  }
  if (e.key !== 'Tab') return
  const buttons = focusables()
  if (buttons.length < 2) return
  const first = buttons[0]
  const last = buttons[buttons.length - 1]
  const active = document.activeElement
  if (e.shiftKey && (active === first || !dialogEl.value.contains(active))) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && (active === last || !dialogEl.value.contains(active))) {
    e.preventDefault()
    first.focus()
  }
}

onMounted(() => {
  // 打开前聚焦的元素（通常是触发按钮），关闭后把焦点还给它。
  triggerEl = document.activeElement instanceof HTMLElement ? document.activeElement : null
  openDialogs.push(token)
  window.addEventListener('keydown', onKey)
  cancelBtn.value?.focus()
})
onUnmounted(() => {
  const index = openDialogs.indexOf(token)
  if (index !== -1) openDialogs.splice(index, 1)
  window.removeEventListener('keydown', onKey)
  if (triggerEl?.isConnected) triggerEl.focus()
})
</script>

<template>
  <div class="cd-overlay" @click.self="$emit('cancel')">
    <div ref="dialogEl" class="cd-dialog" role="dialog" aria-modal="true"
         :aria-labelledby="titleId" :aria-describedby="body ? bodyId : undefined">
      <h2 :id="titleId" class="cd-title">{{ title }}</h2>
      <p v-if="body" :id="bodyId" class="cd-body">{{ body }}</p>
      <div class="cd-actions">
        <button ref="cancelBtn" type="button" class="btn" @click="$emit('cancel')">{{ cancelLabel }}</button>
        <button ref="confirmBtn" type="button" class="btn" :class="danger ? 'danger' : 'primary'" @click="$emit('confirm')">{{ confirmLabel }}</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.cd-overlay {
  position: fixed; inset: 0; z-index: 5000;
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
