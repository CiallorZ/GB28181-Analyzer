<script>
/* 纯导航辅助函数：放在模块顶层，便于不依赖 DOM 做确定性单测。 */
export function clampPage(page, totalPages) {
  const total = Math.max(1, Math.floor(Number(totalPages)) || 1)
  const p = Math.floor(Number(page)) || 1
  return Math.min(Math.max(p, 1), total)
}

export function pageCount(total, pageSize) {
  const size = Math.max(1, Math.floor(Number(pageSize)) || 1)
  return Math.max(1, Math.ceil(Math.max(0, Number(total) || 0) / size))
}

export function pageForIndex(index, pageSize) {
  const size = Math.max(1, Math.floor(Number(pageSize)) || 1)
  return Math.floor(Math.max(0, Number(index) || 0) / size) + 1
}

// 超过 500 条的长会话强制窗口化，避免一次生成数千个 SVG 热区。
// 请求的 pageSize 更小时尊重调用方；更大时封顶 120。
export function effectivePageSize(total, requested, threshold = 500, cap = 120) {
  const n = Math.max(0, Number(total) || 0)
  const req = Math.max(1, Math.floor(Number(requested)) || 1)
  return n > threshold ? Math.min(req, cap) : req
}

export function pageWindow(total, page, pageSize) {
  const size = Math.max(1, Math.floor(Number(pageSize)) || 1)
  const p = clampPage(page, pageCount(total, size))
  const start = (p - 1) * size
  return { start, end: Math.min(start + size, Math.max(0, Number(total) || 0)), page: p }
}

// 方向键在当前页内循环，首尾相接。
export function nextFocusIndex(current, step, count) {
  if (!(count > 0)) return -1
  const n = Math.floor(Number(current)) || 0
  const d = Math.floor(Number(step)) || 0
  return ((n + d) % count + count) % count
}

export function navFocusIndex(current, key, count) {
  if (!(count > 0)) return -1
  if (key === 'ArrowDown') return nextFocusIndex(current, 1, count)
  if (key === 'ArrowUp') return nextFocusIndex(current, -1, count)
  if (key === 'Home') return 0
  if (key === 'End') return count - 1
  return -1
}

/* 失败响应：非请求的 4xx/5xx。时序图标签与“定位失败响应”共用同一口径。 */
export function isFailureMessage(m) {
  if (!m || m.is_request) return false
  const code = Number(m.status_code)
  return code >= 400 && code < 700
}
</script>

<script setup>
/**
 * SIP 时序图（分页渲染）。
 *
 * 超大抓包完整虚拟化后续方案（本次未做，工作量大）：时序图目前按 pageSize
 * 分页、每页全量渲染 SVG 行；虚拟化需按滚动位置只渲染可见窗口行——把
 * pageMessages 改为基于 scrollTop 的窗口切片（overscan 上下各一屏），行高
 * density 固定可算偏移，选中/回放跨窗口时再按需跳页；导出 SVG 仍走全量
 * buildSvg。分页是当前可接受的折中，大任务建议先用 SipView 的过滤预设
 * 缩小范围再看时序。
 */
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'

import { usePacketReplay } from '../utils/usePacketReplay'
import { dialogStateForMessage } from '../utils/sipPhases'

const props = defineProps({
  messages: { type: Array, default: () => [] },
  contextMessages: Array,
  selectedFrame: Number,
  pageSize: { type: Number, default: 120 }
})
const emit = defineEmits(['select'])

const svgContainer = ref(null)
const viewport = ref(null)
const viewportWidth = ref(700)
// 窄屏紧凑车道：视口 < 520px 时收窄车道间距与端点卡片，让两方时序在 390px
// 视口内不用横向滚动；三方以上仍在 .ladder-scroll 内横向滚动（有界容器）。
const compactLanes = computed(() => viewportWidth.value < 520)
const lanePad = computed(() => compactLanes.value ? 64 : 110)
const laneStep = computed(() => compactLanes.value ? 132 : 162)
const laneWidth = computed(() => Math.max(viewportWidth.value, lanePad.value * 2 + (parties.value.length - 1) * laneStep.value))
let resize
onMounted(() => {
  resize = new ResizeObserver(([entry]) => {
    viewportWidth.value = Math.max(0, Math.floor(entry.contentRect.width))
  })
  resize.observe(viewport.value)
})
onUnmounted(() => resize?.disconnect())

/* ---------------- 分页窗口 ---------------- */
const size = computed(() => effectivePageSize(
  props.messages?.length || 0, props.pageSize))
const page = ref(1)
const totalPages = computed(() => pageCount(props.messages?.length || 0, size.value))
const view = computed(() => pageWindow(props.messages?.length || 0, page.value, size.value))
const pageStart = computed(() => view.value.start)
const pageMessages = computed(() => (props.messages || []).slice(pageStart.value, view.value.end))

const selected = ref(null)
const zoom = ref(1)
const density = ref(36)
const FIRST_ROW = 72
const { index, playing, reduced, play, pause, select } = usePacketReplay(() => props.messages.length)

// 回放当前帧说明：方法/响应 + 方向（点播方/被点播方）+ 会话状态；
// 只描述当前这一条消息，不推断整段历史（结论口径不动）。
const replayCaption = computed(() => {
  const msg = props.messages[index.value]
  if (!msg) return ''
  const partyLabel = (ip) => parties.value.find(p => p.ip === (ip || ''))?.label || '未知端点'
  return `报文 ${index.value + 1} / ${props.messages.length} · ${styleOf(msg).label} · ` +
    `${partyLabel(msg.source_ip)} → ${partyLabel(msg.destination_ip)} · ${dialogStateForMessage(msg)}`
})

// 消息集合变化时尽力保留原先选中项所在的页，避免视口跳回开头。
watch(() => props.messages, (next, prev) => {
  const previous = prev?.[selected.value]
  let keep = -1
  if (previous != null) {
    keep = next.findIndex(m => m === previous)
    if (keep < 0 && previous.packet_id != null) {
      keep = next.findIndex(m => m.packet_id === previous.packet_id)
    }
  }
  // 保留同一条消息的选中状态；找不到时回到第 0 条。
  selected.value = keep >= 0 ? keep : 0
  select(selected.value)
  page.value = keep < 0 ? 1 : pageForIndex(keep, size.value)
})
watch([() => props.messages, () => props.selectedFrame], ([messages, frame]) => {
  if (!frame) return
  const position = messages.findIndex(message => message.packet_id === frame)
  if (position < 0 || position === selected.value) return
  selected.value = position
  select(position)
  page.value = pageForIndex(position, size.value)
}, { immediate: true })
// 原地增删（引用不变）或窗口尺寸变化时仍需夹紧页码，并尽量保留选中项。
watch([() => props.messages?.length || 0, size], ([len]) => {
  if (selected.value != null && selected.value < len) {
    page.value = pageForIndex(selected.value, size.value)
  }
  page.value = clampPage(page.value, totalPages.value)
})

// roving tabindex：当前选中项（若在本页）或本页第一项是唯一 Tab 停靠点。
const activeIndex = computed(() => {
  const start = pageStart.value
  return selected.value != null && selected.value >= start && selected.value < view.value.end
    ? selected.value
    : start
})

function goPage(next) {
  const p = clampPage(next, totalPages.value)
  if (p === page.value) return
  page.value = p
  const scroll = svgContainer.value?.closest('.ladder-scroll')
  if (scroll) scroll.scrollTop = 0
}

const jumpPage = ref('')
function jumpToPage() {
  const n = Number(jumpPage.value)
  if (!Number.isFinite(n)) return
  goPage(Math.floor(n))
  jumpPage.value = ''
}

const flight = computed(() => {
  const msg = props.messages[index.value]
  if (!msg) return null
  const local = index.value - pageStart.value
  if (local < 0 || local >= pageMessages.value.length) return null
  const x = laneX(msg.source_ip, parties.value), end = laneX(msg.destination_ip, parties.value)
  const y = FIRST_ROW + density.value * local
  return { path: x === end ? `M${x} ${y}h28v10h-28` : `M${x} ${y}H${end}`, color: styleOf(msg).color, x, end, y, arrivalY: x === end ? y + 10 : y }
})
watch(index, async i => {
  if (!playing.value) return
  const target = pageForIndex(i, size.value)
  if (target !== page.value) page.value = target
  await nextTick()
  const scroll = svgContainer.value?.closest('.ladder-scroll')
  const hit = svgContainer.value?.querySelector(`.hit[data-idx="${i}"]`)
  if (scroll && hit) {
    const row = hit.getBoundingClientRect(), viewRect = scroll.getBoundingClientRect()
    if (row.bottom > viewRect.bottom || row.top < viewRect.top) scroll.scrollTop += row.top - viewRect.top - 36
  }
})
function exportSvg() {
  // 导出完整时序图，而不是当前分页；否则长会话会丢掉其它页。
  const original = svgContainer.value?.querySelector('svg')
  const theme = original ? getComputedStyle(original) : getComputedStyle(document.documentElement)
  return buildSvg(props.messages || [], 0, false).replace(/var\((--[\w-]+)\)/g,
    (_, token) => theme.getPropertyValue(token).trim() || 'currentColor')
}
defineExpose({ exportSvg })

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]))
}

/* ---------------- 参与方 ---------------- */
const parties = computed(() => {
  const list = props.messages || []
  const seen = []
  list.forEach(m => {
    if (m.source_ip && !seen.includes(m.source_ip)) seen.push(m.source_ip)
    if (m.destination_ip && !seen.includes(m.destination_ip)) seen.push(m.destination_ip)
  })
  if (list.some(m => !m.source_ip || !m.destination_ip)) seen.push('')
  const context = props.contextMessages ?? list
  return seen.map((ip) => {
    const sentInvite = context.some(m =>
      m.method === 'INVITE' && m.is_request && m.source_ip === ip)
    const recvInvite = context.some(m =>
      m.method === 'INVITE' && m.is_request && m.destination_ip === ip)
    let label = '端点', color = 'var(--text-4)'
    if (sentInvite) { label = '点播方'; color = 'var(--info)' }
    else if (recvInvite) { label = '被点播方'; color = 'var(--text-2)' }
    const ports = new Set(list.flatMap(m => [
      m.source_ip === ip ? m.source_port : null,
      m.destination_ip === ip ? m.destination_port : null
    ]).filter(v => v != null))
    return { ip, address: [ip, [...ports].join('/')].filter(Boolean).join(':'), label: ip ? label : '未知端点', color }
  })
})

function laneX(ip, list) {
  const i = list.findIndex(p => p.ip === (ip || ''))
  if (i < 0) return laneWidth.value / 2
  if (list.length === 1) return laneWidth.value / 2
  const pad = lanePad.value
  return pad + i * ((laneWidth.value - pad * 2) / (list.length - 1))
}

/* ---------------- 消息样式 ---------------- */
const KEY_METHODS = new Set(['INVITE', 'ACK', 'BYE', 'CANCEL'])

function styleOf(m) {
  if (m.is_request) {
    const meth = m.method || 'REQ'
    if (meth === 'INVITE') return { color: 'var(--info)', label: 'INVITE', marker: 'arwReq' }
    if (meth === 'BYE') return { color: 'var(--text-2)', label: 'BYE', marker: 'arwProv' }
    if (meth === 'ACK') return { color: 'var(--color-data-primary)', label: 'ACK', marker: 'arwOk' }
    return { color: 'var(--info)', label: meth, marker: 'arwReq' }
  }
  const code = String(m.status_code || '')
  if (code.startsWith('2')) return { color: 'var(--color-data-primary)', label: code + (code === '200' ? ' OK' : ''), marker: 'arwOk' }
  if (code.startsWith('1')) return { color: 'var(--text-4)', label: ({ 100: '100 Trying', 180: '180 Ringing' })[code] || code, marker: 'arwProv' }
  // 失败行不只靠红色区分：标签文字里直接写“失败”，颜色只是辅助。
  return { color: 'var(--critical)', label: (code || 'ERR') + ' 失败', marker: 'arwErr' }
}

// 画布高度只随当前页行数增长，避免大会话生成超高 SVG。
const svgH = computed(() =>
  Math.max(125, pageMessages.value.length * density.value + FIRST_ROW))

/* ---------------- 生成 SVG 字符串 ---------------- */
// msgs 为要渲染的消息子集，start 为它们在完整列表中的起始下标。
// 交互视图只渲染当前页；exportSvg 复用同一逻辑导出全量。
function buildSvg(msgs, start, interactive) {
  const list = parties.value
  const H = Math.max(125, msgs.length * density.value + FIRST_ROW)
  const out = []
  const hits = []

  out.push(`<defs>
    <marker id="arwReq" viewBox="0 0 10 10" refX="9" refY="5"
      markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="var(--info)"/></marker>
    <marker id="arwOk" viewBox="0 0 10 10" refX="9" refY="5"
      markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="var(--color-data-primary)"/></marker>
    <marker id="arwErr" viewBox="0 0 10 10" refX="9" refY="5"
      markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="var(--critical)"/></marker>
    <marker id="arwProv" viewBox="0 0 10 10" refX="9" refY="5"
      markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,0 L10,5 L0,10 z" fill="var(--text-4)"/></marker>
  </defs>`)

  // 参与方立柱 + 头部卡片（窄屏紧凑：卡片 152px → 120px，地址截得更短）
  const cardHalf = compactLanes.value ? 60 : 76
  const addrMax = compactLanes.value ? 16 : 20
  list.forEach(p => {
    const x = laneX(p.ip, list)
    out.push(`<line x1="${x}" y1="49" x2="${x}" y2="${H - 20}"
      stroke="var(--line-2)" stroke-width="1" stroke-dasharray="4 4" opacity=".9"/>`)
    out.push(`<rect x="${x - cardHalf}" y="8" width="${cardHalf * 2}" height="38" rx="8"
      fill="var(--surface-2)" stroke="var(--line-2)" stroke-width="1"/>`)
    out.push(`<circle cx="${x - cardHalf + 23}" cy="21" r="3" fill="${p.color}"/>`)
    out.push(`<text x="${x + 4}" y="24" text-anchor="middle"
      fill="var(--text)" font-size="${compactLanes.value ? 12 : 13}" font-weight="600">${esc(p.label)}</text>`)
    const addr = p.address.length > addrMax
      ? p.address.slice(0, 7) + '…' + p.address.slice(-(addrMax - 8))
      : p.address
    out.push(`<text x="${x}" y="38" text-anchor="middle"
      fill="var(--text-3)" font-size="${compactLanes.value ? 10.5 : 11.5}" font-family="monospace"><title>${esc(p.address || '地址缺失')}</title>${esc(addr || '地址缺失')}</text>`)
  })

  // 消息行（仅当前页）
  msgs.forEach((m, local) => {
    const i = start + local
    const st = styleOf(m)
    const y = FIRST_ROW + local * density.value
    const x1 = laneX(m.source_ip, list)
    const x2 = laneX(m.destination_ip, list)
    const key = !!(m.method && KEY_METHODS.has(m.method))
    const hl = selected.value === i

    // 行底：选中行加描边，不只靠底色区分。
    if (hl) {
      out.push(`<rect x="0" y="${y - density.value + 10}" width="${laneWidth.value}" height="${density.value - 4}"
        fill="${selected.value === i ? 'var(--surface-3)' : 'var(--surface-2)'}" stroke="var(--line-strong)" stroke-width="1" rx="5"/>`)
    }

    // 连线
    if (x1 === x2) {
      out.push(`<path d="M${x1} ${y} h28 v10 h-28" fill="none" stroke="${st.color}" stroke-width="1.4" marker-end="url(#${st.marker})"/>`)
    } else out.push(`<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}"
      stroke="${st.color}" stroke-width="${key ? 2 : 1.4}"
      opacity="${hl ? 1 : .84}" marker-end="url(#${st.marker})"/>`)

    // 方法标签（贴源端）
    const leftSide = x1 <= x2
    const labelWidth = Math.max(60, Math.min(132, st.label.length * 7.3 + 12))
    const lx = leftSide ? x1 + 7 : x1 - labelWidth - 7
    const tx = lx + labelWidth / 2
    out.push(`<rect x="${lx}" y="${y - 22}" width="${labelWidth}" height="17" rx="4"
      fill="${st.color}" opacity="${key ? .16 : .09}"/>`)
    out.push(`<text x="${tx}" y="${y - 10}" text-anchor="middle"
      fill="${st.color}" font-size="12" font-family="monospace"
      font-weight="600">${esc(st.label)}</text>`)

    // 时间
    if (m.timestamp != null) {
      out.push(`<text x="${laneWidth.value - 6}" y="${y + 3}" text-anchor="end"
        fill="var(--text-3)" font-size="11.5" font-family="monospace">${
          Number(m.timestamp).toFixed(3)}s</text>`)
    }

    out.push(`<circle cx="${x1}" cy="${y}" r="3" fill="${st.color}"/>`)
    if (!m.gb_command && m.packet_id != null) {
      out.push(`<text x="16" y="${y + 3}" fill="var(--text-3)" font-size="11" font-family="monospace">#${esc(m.packet_id)}</text>`)
    }
    // 国标命令
    if (m.gb_command) {
      out.push(`<rect x="4" y="${y - 8}" width="72" height="15" rx="3"
        fill="var(--color-data-primary)" opacity=".14"/>`)
      out.push(`<text x="40" y="${y + 3}" text-anchor="middle"
        fill="var(--brand-lt)" font-size="8.5" font-family="monospace">${
          esc(m.gb_command)}</text>`)
    }

    if (!interactive) return
    // 透明热区：一个页面只有一个 tabindex=0 的停靠点（roving tabindex）
    const active = activeIndex.value === i
    hits.push(`<rect class="hit" data-idx="${i}" x="0" y="${y - density.value + 10}"
      width="${laneWidth.value}" height="${density.value - 4}" fill="transparent"
      role="option" aria-selected="${selected.value === i}" aria-posinset="${local + 1}" aria-setsize="${msgs.length}"
      tabindex="${active ? 0 : -1}" aria-label="${esc(st.label)}，报文 ${esc(m.packet_id || '未知')}，${esc(m.source_ip || '未知端点')} 到 ${esc(m.destination_ip || '未知端点')}" style="cursor:pointer"/>`)
  })

  // 选项统一放在 listbox 内，读屏软件可按列表语义浏览当前页。
  if (interactive) out.push(`<g role="listbox" aria-label="当前页 SIP 消息，可用上下方向键浏览">${hits.join('')}</g>`)

  const total = props.messages?.length || 0
  const scope = interactive && view.value.end > view.value.start
    ? `，当前显示第 ${view.value.start + 1} 至 ${view.value.end} 条`
    : ''
  return `<svg class="ladder-svg" viewBox="0 0 ${laneWidth.value} ${H}" role="group" aria-label="SIP 信令交互，共 ${total} 条消息${scope}"
    style="height:${H * zoom.value}px;width:100%;display:block"
    xmlns="http://www.w3.org/2000/svg">${out.join('')}</svg>`
}

const svgHtml = computed(() => buildSvg(pageMessages.value, pageStart.value, true))

/* ---------------- 交互 ---------------- */
function activate(idx) {
  const m = props.messages[idx]
  if (!m) return
  select(idx)
  selected.value = idx
  emit('select', m)
}

function onSvgClick(e) {
  const t = e.target?.closest?.('.hit')
  if (!t || !svgContainer.value?.contains(t)) return
  activate(Number(t.dataset.idx))
}

async function onSvgKey(e) {
  const hit = e.target?.closest?.('.hit')
  if (!hit || !svgContainer.value?.contains(hit)) return
  const idx = Number(hit.dataset.idx)
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    activate(idx)
    // v-html 会重建当前行 DOM，需把焦点还给该热区，否则方向键无法继续浏览。
    await nextTick()
    svgContainer.value?.querySelector(`.hit[data-idx="${idx}"]`)?.focus()
    return
  }
  // PageUp/PageDown 翻页（焦点留在时序图内）。
  if (e.key === 'PageUp' || e.key === 'PageDown') {
    e.preventDefault()
    goPage(page.value + (e.key === 'PageDown' ? 1 : -1))
    await nextTick()
    svgContainer.value?.querySelector('.hit[tabindex="0"]')?.focus()
    return
  }
  const local = navFocusIndex(idx - pageStart.value, e.key, pageMessages.value.length)
  if (local < 0) return
  e.preventDefault()
  const nextIdx = pageStart.value + local
  activate(nextIdx)
  await nextTick()
  svgContainer.value?.querySelector(`.hit[data-idx="${nextIdx}"]`)?.focus()
}

const failures = computed(() => props.messages.flatMap((message, index) =>
  isFailureMessage(message) ? [index] : []))

async function nextFailure() {
  const target = failures.value.find(i => i > (selected.value ?? -1)) ?? failures.value[0]
  if (target === undefined) return
  page.value = clampPage(pageForIndex(target, size.value), totalPages.value)
  activate(target)
  await nextTick()
  const hit = svgContainer.value?.querySelector(`.hit[data-idx="${target}"]`)
  hit?.scrollIntoView({ block: 'nearest' })
  hit?.focus()
}

function onWheel(e) {
  if (!e.ctrlKey && !e.metaKey) return
  e.preventDefault()
  const next = zoom.value + (e.deltaY > 0 ? -0.1 : 0.1)
  zoom.value = Math.min(2, Math.max(0.6, +next.toFixed(1)))
}
</script>

<template>
  <div class="ladder-wrap" @wheel="onWheel">
    <div class="ladder-tools"><select v-model.number="density" class="inp sm" aria-label="信令行高"><option :value="26">紧凑</option><option :value="36">标准</option><option :value="48">详细</option></select>
      <button v-if="messages.length" class="btn xs" @click="playing ? pause() : play()">{{playing?'暂停回放':'回放信令'}}</button>
      <span v-if="messages.length" class="lt-hint" aria-live="polite">{{ replayCaption }} · 示意等间隔，非真实时间</span>
      <button v-if="failures.length" class="btn xs" @click="nextFailure">定位失败响应 · {{ failures.length }}</button>
      <span class="lt-hint">Ctrl + 滚轮缩放</span>
      <span class="spacer"></span>
      <button class="btn icon xs" aria-label="缩小时序图" @click="zoom = Math.max(0.6, +(zoom - 0.1).toFixed(1))"><AppIcon name="minus" /></button>
      <span class="lt-zoom mono">{{ Math.round(zoom * 100) }}%</span>
      <button class="btn icon xs" aria-label="放大时序图" @click="zoom = Math.min(2, +(zoom + 0.1).toFixed(1))"><AppIcon name="plus" /></button>
      <button class="btn xs" @click="zoom = 1">重置</button>
    </div>

    <div v-if="totalPages > 1" class="ladder-pager">
      <button class="btn sm" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
      <span class="lt-hint" aria-live="polite">
        第 {{ page }} / {{ totalPages }} 页 · 共 {{ messages.length }} 条
        <template v-if="messages.length > 500"> · 长会话窗口化</template>
      </span>
      <button class="btn sm" :disabled="page >= totalPages" @click="goPage(page + 1)">下一页</button>
      <label class="lt-jump">跳到第
        <input v-model="jumpPage" class="inp sm" style="width:52px" inputmode="numeric" aria-label="跳到指定页" @keyup.enter="jumpToPage" />
        页</label>
      <button class="btn sm" @click="jumpToPage">跳转</button>
    </div>

    <div ref="viewport" class="ladder-scroll">
      <div class="diagram-stage" :style="{width: laneWidth * zoom+'px'}">
      <!-- eslint-disable-next-line vue/no-v-html -->
      <div ref="svgContainer" v-html="svgHtml" @click="onSvgClick" @keydown="onSvgKey"></div>
      <svg v-if="flight" class="flight" :viewBox="`0 0 ${laneWidth} ${svgH}`" aria-hidden="true">
        <path :d="flight.path" fill="none" :stroke="flight.color" stroke-width="5" opacity=".16"/>
        <circle :cx="flight.end" :cy="flight.arrivalY" r="6" :stroke="flight.color" fill="none" opacity=".65"/>
        <path v-if="!reduced" :key="index" :d="flight.path" fill="none" :stroke="flight.color" stroke-width="5"
              stroke-linecap="round" pathLength="100" stroke-dasharray="2.5 97.5" class="pulse"
              :style="{animationPlayState:playing?'running':'paused'}"/>
      </svg>
      </div>
    </div>

    <!-- 读屏用的纯文本等价物：只描述当前页，不复制交互控件。 -->
    <table v-if="messages.length" class="sr-only">
      <caption>当前页信令消息文字列表：第 {{ view.start + 1 }} 至 {{ view.end }} 条，共 {{ messages.length }} 条</caption>
      <thead><tr><th>方法/响应</th><th>报文</th><th>源端点</th><th>目的端点</th></tr></thead>
      <tbody>
        <tr v-for="(m, i) in pageMessages" :key="m.id ?? m.packet_id ?? pageStart + i">
          <td>{{ m.is_request ? (m.method || '请求') : (m.status_code || '响应') }}</td>
          <td>{{ m.packet_id != null ? '#' + m.packet_id : '未知' }}</td>
          <td>{{ m.source_ip || '未知端点' }}</td>
          <td>{{ m.destination_ip || '未知端点' }}</td>
        </tr>
      </tbody>
    </table>

    <p v-if="messages.length" class="ladder-tip">图表可左右滑动查看完整时序</p>

    <div v-if="!messages.length" class="empty-state bare">
      <div class="state-illustration" aria-hidden="true"><AppIcon name="signal" /></div>
      <p class="state-title">没有可展示的信令消息</p>
      <p class="state-detail">试试切换回「全部」预设，或从左侧选择另一个会话。</p>
    </div>
  </div>
</template>

<style scoped>
/* 共享状态类由 theme.css 全局定义；时序图内的空态嵌在外框里，用 .bare 变体去框线。 */

.diagram-stage{position:relative}.flight{pointer-events:none;position:absolute;inset:0;width:100%;height:100%}
.pulse{animation:signal-travel 1.5s cubic-bezier(.3,.05,.25,1) both}
@media(prefers-reduced-motion: reduce){.pulse{display:none}}
@keyframes signal-travel{from{stroke-dashoffset:2.5}to{stroke-dashoffset:-97.5}}

.ladder-wrap {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: var(--panel-shadow);
}
.ladder-tools {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  padding: 8px 12px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
}
.ladder-pager {
  display: flex; align-items: center; justify-content: center; gap: 10px;
  padding: 8px 12px;
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
}
.lt-hint { font-size: var(--fs-xs, 11px); color: var(--text-4); font-variant-numeric: tabular-nums; }
.lt-jump { display: inline-flex; align-items: center; gap: 4px; font-size: var(--fs-xs, 11px); color: var(--text-4); }
.lt-zoom {
  font-size: var(--fs-xs, 11px); color: var(--text-3);
  min-width: 38px; text-align: center;
  font-variant-numeric: tabular-nums;
}
.sr-only {
  position: absolute; width: 1px; height: 1px;
  padding: 0; margin: -1px; overflow: hidden;
  clip: rect(0, 0, 0, 0); clip-path: inset(50%);
  white-space: nowrap; border: 0;
}

.ladder-scroll {
  max-height: 580px;
  overflow: auto;
  background-image:
    linear-gradient(var(--grid-line) 1px, transparent 1px),
    linear-gradient(90deg, var(--grid-line) 1px, transparent 1px);
  background-size: 40px 40px;
}
.ladder-scroll > div { min-width: 0; }
.ladder-tip { display: none; }
.ladder-scroll :deep(.hit:focus-visible) { outline: 2px solid var(--focus-ring); outline-offset: -2px; }
.ladder-scroll :deep(.hit:hover) { fill: var(--surface-3); fill-opacity: .28; }
@media (max-width: 680px) {
  .ladder-tip {
    display: block; padding: 6px 12px;
    font-size: 11px; color: var(--text-4);
    background: var(--surface-2); border-top: 1px solid var(--line);
  }
}
</style>
