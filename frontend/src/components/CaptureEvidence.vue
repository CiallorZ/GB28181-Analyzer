<script setup>
import { ref, computed } from 'vue'
const props = defineProps({taskId:Number, streams:Array})
const tab = ref(''), rows = ref([]), error = ref(''), busy = ref(false)
const skipped = ref(0) // RTCP 接口跳过的异常行计数（新响应 {reports, skipped}）
const elapsedMs = ref(null) // RTCP 接口打开耗时（响应 elapsed_ms，毫秒）
const selectedSsrc = ref('')
const lossOnly = ref(false)
const sources = computed(() => [...new Set(rows.value.map(row => row.ssrc))])
const visibleReports = computed(() => rows.value.filter(row =>
  (!selectedSsrc.value || row.ssrc === selectedSsrc.value) && (!lossOnly.value || row.loss > 0)))
let request = 0
async function show(value) {
  const seq = ++request
  selectedSsrc.value = ''
  lossOnly.value = false
  tab.value = value
  rows.value = []
  skipped.value = 0
  elapsedMs.value = null
  error.value = ''
  busy.value = true
  try {
    const response = await fetch('/api/v1/tasks/'+props.taskId+'/'+value)
    const data = await response.json()
    // 统一错误体里非校验错误只有 error 字段（detail 只在 422 时存在），
    // 先取 error 再取 detail，避免 404/500 丢掉服务端原文。
    if (!response.ok) throw Error(data.error || data.detail || '读取失败')
    // RTCP 新响应为 {reports: [...], skipped: n}；旧数组形态仍按数组处理。
    if (seq === request) {
      if (Array.isArray(data)) rows.value = data
      else if (data && Array.isArray(data.reports)) {
        rows.value = data.reports
        skipped.value = Number(data.skipped) || 0
        elapsedMs.value = typeof data.elapsed_ms === 'number' ? data.elapsed_ms : null
      } else rows.value = []
    }
  } catch(e) { if(seq === request) error.value = e.message }
  finally { if(seq === request) busy.value = false }
}
</script>
<template><details class="evidence"><summary>设备拓扑与媒体证据</summary>
<div class="options"><button class="btn" @click="show('topology')">设备拓扑</button><button class="btn" @click="show('rtcp')">RTCP 接收报告</button></div>
<p v-if="busy" role="status">正在读取证据…</p><p v-else-if="error" role="alert">{{ error }}</p>
<p v-else-if="tab && !rows.length">此抓包未观察到{{ tab==='rtcp'?'可识别的 RTCP 接收报告块':'设备关联' }}。</p>
<template v-else-if="tab==='topology'"><div v-for="edge in rows" :key="[edge.source,edge.target,edge.label].join('|')" class="edge"><strong>{{edge.source || '未知端点'}}</strong><span>{{edge.label}} {{edge.count ?? ''}} <AppIcon name="forward" /></span><strong>{{edge.target || '未知端点'}}</strong></div></template>
<div v-else-if="tab==='rtcp'" class="scroll"><div class="filters"><label>报告对象 <select v-model="selectedSsrc"><option value="">全部 SSRC</option><option v-for="s in sources" :key="s">{{s}}</option></select></label><label><input type="checkbox" v-model="lossOnly"> 仅区间丢包</label><span>{{visibleReports.length}} / {{rows.length}} 条</span><span v-if="elapsedMs !== null">打开耗时 {{ elapsedMs }} ms</span><span v-if="skipped > 0" class="badge warning" role="status">已跳过 {{ skipped }} 行异常数据</span></div><table><thead><tr><th>帧号</th><th>SSRC</th><th>区间丢包率</th><th>累计丢包</th><th>抖动（时钟单位）</th><th>帧 RTT（ms）</th></tr></thead><tbody><tr v-for="(r,i) in visibleReports" :key="i"><td><router-link :to="{path:'/packets',query:{task:taskId,number:r.frame}}">#{{r.frame}}</router-link></td><td>{{r.ssrc}}</td><td><span :class="r.loss > 0 ? 'badge warning' : 'badge ok'">{{r.loss}}%</span></td><td>{{r.lost}}</td><td>{{r.jitter}}</td><td>{{r.delay ?? '—'}}</td></tr></tbody></table><p v-if="!visibleReports.length">没有符合筛选条件的接收报告。</p></div>
<div class="options"><a v-for="s in streams" :key="s.id" class="btn" :href="'/api/v1/streams/'+s.id+'/capture'" download>导出 {{s.transport.toUpperCase()==='TCP'?'TCP 单向连接':'RTP 流'}} #{{s.id}}</a></div>
</details></template>
<style scoped>
/* 证据面板：1px 线 + 12–14px 圆角 + panel 阴影；徽章复用全局 .badge
  （已确认 / 疑似 / 证据不足与 RTCP 丢包、跳过提示同款式）。 */
.evidence { background:var(--surface); border:1px solid var(--line); border-radius:var(--radius-lg); padding:var(--space-4) var(--space-5); margin-bottom:var(--space-4); box-shadow:var(--panel-shadow); }
.evidence summary { cursor:pointer; font-weight:650; font-size:var(--fs-h); }
.evidence summary:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px; }
.options { display:flex; flex-wrap:wrap; gap:8px; margin:12px 0; }
.options .btn { min-height:28px; }
.edge { display:flex; align-items:center; gap:14px; padding:8px; border-bottom:1px solid var(--line); overflow-wrap:anywhere; font-size:var(--fs-body); }
.edge span { color:var(--brand-lt); font:var(--fs-sm) var(--font-mono); }
.scroll { overflow:auto; max-height:420px; }
.filters { display:flex; align-items:center; flex-wrap:wrap; gap:12px; padding:10px; background:var(--surface-2); color:var(--text-2); font-size:var(--fs-sm); border-radius:var(--radius-sm); }
.filters select { background:var(--surface); color:var(--text); border:1px solid var(--line-2); border-radius:4px; padding:4px; min-height:28px; }
.filters .badge { margin-left:auto; }
.scroll table { width:100%; border-collapse:collapse; font-size:var(--fs-body); }
.scroll th, .scroll td { padding:6px 8px; border-bottom:1px solid var(--line); text-align:left; font-variant-numeric:tabular-nums; }
.scroll th { font-size:var(--fs-sm); color:var(--text-4); }
.scroll p { font-size:var(--fs-sm); color:var(--text-3); }
.evidence > p { font-size:var(--fs-body); line-height:1.6; color:var(--text-2); }
</style>