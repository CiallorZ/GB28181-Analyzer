<script setup>
/** 离线 HTML 报告导出选项：脱敏开关、下载进度、错误与体积提示。 */
import { nextTick, onUnmounted, ref, watch } from 'vue'
import { registerModal } from '../utils/modalStack'
import { buildReportUrl } from '../utils/reportExport'

const props = defineProps({
  open: { type: Boolean, default: false },
  taskId: { type: [Number, String], default: null }
})
const emit = defineEmits(['update:open'])

const ip = ref(true)
const device = ref(true)
const busy = ref(false)
const error = ref('')
const sizeNote = ref('')
const panel = ref(null)
const closeButton = ref(null)
let restoreFocus = null
let unregister = null
let controller = null

function close() {
  if (busy.value) return
  emit('update:open', false)
}

function onKeydown(event) {
  if (event.key !== 'Tab') return
  const controls = [...(panel.value?.querySelectorAll(
    'button:not([disabled]), input:not([disabled]), [href], [tabindex="0"]'
  ) || [])].filter(el => el.getClientRects().length)
  if (!controls.length) { event.preventDefault(); panel.value?.focus(); return }
  const first = controls[0]
  const last = controls[controls.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}

async function download() {
  if (!props.taskId || busy.value) return
  busy.value = true
  error.value = ''
  sizeNote.value = ''
  controller = new AbortController()
  try {
    const response = await fetch(buildReportUrl(props.taskId, {
      ip: ip.value, device: device.value, credentials: true
    }), { signal: controller.signal })
    if (!response.ok) {
      let message = `HTTP ${response.status}`
      try {
        const body = await response.json()
        message = body.error || body.detail || message
      } catch { /* 非 JSON 错误体 */ }
      throw new Error(message)
    }
    const blob = await response.blob()
    const size = blob.size
    const name = `gb28181-report-${props.taskId}.html`
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = name
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 500)
    sizeNote.value = `已生成 ${(size / 1024).toFixed(1)} KB（上限 1 MB，超出时会自动截断）`
    if (size > 1_000_000) sizeNote.value += ' · 文件超过 1 MB，请反馈'
  } catch (e) {
    if (e.name !== 'AbortError') error.value = e.message || '报告生成失败'
  } finally {
    busy.value = false
    controller = null
  }
}

watch(() => props.open, async (open) => {
  if (open) {
    restoreFocus = document.activeElement
    unregister = registerModal(close)
    error.value = ''
    sizeNote.value = ''
    await nextTick()
    closeButton.value?.focus()
    return
  }
  controller?.abort()
  unregister?.()
  unregister = null
  const target = restoreFocus
  restoreFocus = null
  await nextTick()
  if (target?.isConnected) target.focus()
}, { immediate: true })

onUnmounted(() => { unregister?.(); controller?.abort() })
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="report-mask" @click.self="close">
      <section ref="panel" class="report-dialog" role="dialog" aria-modal="true"
               aria-labelledby="report-title" tabindex="-1" @keydown="onKeydown">
        <header class="report-head">
          <h2 id="report-title">导出离线 HTML 报告</h2>
          <button ref="closeButton" type="button" class="btn ghost sm"
                  :disabled="busy" @click="close">关闭</button>
        </header>
        <p class="report-note">
          报告为单文件 HTML，内联样式、脚本与 SIP 梯形图 SVG，离线双击即可打开。
        </p>
        <fieldset class="report-options">
          <legend>脱敏选项</legend>
          <label>
            <input v-model="ip" type="checkbox" />
            <span>隐藏 IPv4 / IPv6 地址</span>
          </label>
          <label>
            <input v-model="device" type="checkbox" />
            <span>隐藏 20 位国标设备编码</span>
          </label>
          <label class="always">
            <input type="checkbox" checked disabled />
            <span>始终移除 Authorization / WWW-Authenticate / 密码类字段</span>
          </label>
        </fieldset>
        <p class="report-risk" role="note">
          关闭 IP 或设备编码脱敏后，报告会保留这些标识。请只在可信范围内分享。
        </p>
        <p v-if="busy" class="report-state" role="status">
          <span class="spin" aria-hidden="true"></span>正在生成报告…
        </p>
        <p v-if="error" class="report-state error" role="alert">{{ error }}</p>
        <p v-if="sizeNote" class="report-state ok" role="status">{{ sizeNote }}</p>
        <footer class="report-actions">
          <button type="button" class="btn" :disabled="busy" @click="close">取消</button>
          <button type="button" class="btn primary" :disabled="busy || !taskId" @click="download">
            {{ busy ? '生成中…' : '生成并下载' }}
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.report-mask {
  position: fixed; inset: 0; z-index: 5000;
  display: grid; place-items: center; padding: 24px;
  background: rgb(10 12 16 / 52%); backdrop-filter: blur(2px);
}
.report-dialog {
  width: min(520px, 100%);
  padding: 20px 22px 18px;
  border: 1px solid var(--line-2); border-radius: var(--radius-lg);
  background: var(--surface); box-shadow: var(--shadow-lg); outline: none;
}
.report-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.report-head h2 { margin: 0; font-size: 16px; font-weight: 650; }
.report-note { margin: 8px 0 12px; font-size: 12.5px; color: var(--text-2); line-height: 1.6; }
.report-options {
  border: 1px solid var(--line); border-radius: var(--radius);
  padding: 10px 12px; display: grid; gap: 8px;
}
.report-options legend { padding: 0 5px; font-size: 11.5px; color: var(--text-4); }
.report-options label { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--text-2); }
.report-options input { width: 16px; height: 16px; accent-color: var(--color-data-primary); }
.report-options label.always { color: var(--text-3); }
.report-risk { margin: 10px 0 0; font-size: 11.5px; color: var(--warning); line-height: 1.6; }
.report-state { display: flex; align-items: center; gap: 7px; margin: 10px 0 0; font-size: 12px; color: var(--text-2); }
.report-state.error { color: var(--critical); }
.report-state.ok { color: var(--ok); }
.report-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
@media (prefers-reduced-motion: reduce) { .spin { animation: none; } }
</style>