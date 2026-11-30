<script setup>
import { nextTick, onUnmounted, ref, watch } from 'vue'
import { registerModal } from '../utils/modalStack'

const props = defineProps({ open: { type: Boolean, default: false } })
const emit = defineEmits(['update:open'])

const panel = ref(null)
const closeButton = ref(null)
let restoreFocus = null
let unregister = null

const groups = [
  {
    title: '全局与面板',
    items: [
      ['Esc', '逐层关闭确认框 → AI 会诊抽屉 → 快捷键浮层'],
      ['[ / ]', '折叠 / 展开左侧导航栏'],
      ['Ctrl + 1~5', '总览 · SIP · 媒体 · 原始报文 · 双包对比'],
      ['?', '打开 / 关闭本速查浮层']
    ]
  },
  {
    title: '报文与时序',
    items: [
      ['/', '聚焦当前视图的过滤搜索框'],
      ['J / K', '在会话列表或报文行间步进'],
      ['↑ / ↓', '在已聚焦的列表内步进'],
      ['Enter', '诊断事件或 SIP 节点跳转到原始报文']
    ]
  }
]

function close() {
  emit('update:open', false)
}

function onKeydown(event) {
  if (event.key !== 'Tab') return
  const controls = [...(panel.value?.querySelectorAll(
    'button:not([disabled]), [href], [tabindex="0"]'
  ) || [])].filter((element) => element.getClientRects().length)
  if (!controls.length) { event.preventDefault(); panel.value?.focus(); return }
  const first = controls[0]
  const last = controls[controls.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}

watch(() => props.open, async (open) => {
  if (open) {
    restoreFocus = document.activeElement
    unregister = registerModal(close)
    await nextTick()
    closeButton.value?.focus()
    return
  }
  unregister?.()
  unregister = null
  const target = restoreFocus
  restoreFocus = null
  await nextTick()
  if (target?.isConnected) target.focus()
}, { immediate: true })

onUnmounted(() => { unregister?.(); unregister = null })
</script>

<template>
  <Teleport to="body">
    <Transition name="cheat-fade">
      <div v-if="open" class="cheat-mask" @click.self="close">
        <section ref="panel" class="cheat-panel" role="dialog" aria-modal="true"
                 aria-labelledby="cheat-title" tabindex="-1" @keydown="onKeydown">
          <header class="cheat-head">
            <h2 id="cheat-title">键盘快捷键</h2>
            <button ref="closeButton" type="button" class="btn ghost sm" aria-label="关闭快捷键速查" @click="close">
              关闭 <kbd>Esc</kbd>
            </button>
          </header>
          <div class="cheat-groups">
            <section v-for="group in groups" :key="group.title">
              <h3>{{ group.title }}</h3>
              <dl>
                <div v-for="[keys, label] in group.items" :key="keys" class="cheat-row">
                  <dt><kbd>{{ keys }}</kbd></dt>
                  <dd>{{ label }}</dd>
                </div>
              </dl>
            </section>
          </div>
          <p class="cheat-foot">在输入框、文本域或可编辑区域中，单键快捷键不会生效；Esc 始终有效。</p>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.cheat-mask {
  position: fixed;
  inset: 0;
  z-index: 4500;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgb(10 12 16 / 46%);
  backdrop-filter: blur(2px);
}
.cheat-panel {
  width: min(660px, 100%);
  max-height: min(80vh, 640px);
  overflow: auto;
  padding: 18px 20px 16px;
  border: 1px solid var(--line-2);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-lg);
  outline: none;
}
.cheat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--line);
}
.cheat-head h2 { margin: 0; font-size: 16px; font-weight: 650; }
.cheat-groups {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-6);
  margin-top: var(--space-4);
}
.cheat-groups h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--fs-xs);
  font-weight: 600;
  letter-spacing: .06em;
  color: var(--text-4);
}
.cheat-groups dl { margin: 0; }
.cheat-row {
  display: grid;
  grid-template-columns: minmax(88px, auto) minmax(0, 1fr);
  gap: var(--space-3);
  align-items: baseline;
  padding: 6px 0;
  border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
}
.cheat-row dt { margin: 0; }
.cheat-row dd { margin: 0; font-size: 12px; line-height: 1.55; color: var(--text-2); }
kbd {
  display: inline-block;
  min-width: 22px;
  padding: 1px 6px;
  border: 1px solid var(--line-2);
  border-bottom-width: 2px;
  border-radius: var(--radius-xs);
  background: var(--surface-2);
  color: var(--text);
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.6;
  text-align: center;
  white-space: nowrap;
}
.cheat-foot {
  margin: var(--space-4) 0 0;
  padding-top: var(--space-3);
  border-top: 1px solid var(--line);
  font-size: var(--fs-xs);
  color: var(--text-4);
  line-height: 1.6;
}
@media (max-width: 620px) {
  .cheat-groups { grid-template-columns: minmax(0, 1fr); gap: var(--space-4); }
}
.cheat-fade-enter-active, .cheat-fade-leave-active { transition: opacity var(--dur) var(--ease); }
.cheat-fade-enter-from, .cheat-fade-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) {
  .cheat-fade-enter-active, .cheat-fade-leave-active { transition: none; }
}
</style>