<script setup>
import { usePacketReplay } from '../utils/usePacketReplay'
import { PLAYBACK_PHASES, PLAYBACK_SOURCE, phaseDirectionLabel } from '../utils/playbackPhases'

const phases = PLAYBACK_PHASES
// 方向决定路径走向，不按下标奇偶猜：平台 → 设备从左向右，设备 → 平台从右向左。
function routePath(index) {
  const y = 31 + index * 30
  return phases[index].from === 'platform'
    ? `M98 77 H130 L154 ${y} H326 L350 77 H382`
    : `M382 77 H350 L326 ${y} H154 L130 77 H98`
}
const { index, playing, play, pause, select } = usePacketReplay(() => phases.length, true)
</script>
<template>
  <section class="scope" aria-label="点播交互示意">
    <header><h2>点播交互示意</h2><button class="btn xs" @click="playing ? pause() : play()">{{playing?'暂停演示':'播放演示'}}</button></header>
    <div class="scope-svg"><svg viewBox="0 0 480 286" role="img" :aria-label="phases[index].label + '，' + phaseDirectionLabel(phases[index]) + '，' + phases[index].state">
      <g class="node" transform="translate(30 47)">
        <rect width="68" height="60" rx="13"/><g class="icon"><path d="M16 14h36q2 0 2 2v9q0 2-2 2H16q-2 0-2-2v-9q0-2 2-2z M16 33h36q2 0 2 2v9q0 2-2 2H16q-2 0-2-2v-9q0-2 2-2z M20 20h3m3 0h2m10 0h10M20 39h3m3 0h2m10 0h10 M19 28v4m30-4v4"/></g>
      </g>
      <g class="node" transform="translate(382 47)">
        <rect width="68" height="60" rx="13"/><g class="icon"><path d="m11 17 7-6 38 12-6 9-39-12z M17 23l-2 6 29 9 3-7 M48 32l3 1-2 6-4-1 M24 33l-3 9 12 4h10m0-6v12h5V40z"/></g>
      </g>
      <g v-for="(phase,i) in phases" :key="i" :class="['route',{active:i===index}]">
        <path :d="routePath(i)" pathLength="100"/>
        <path v-if="i===index" class="packet" :style="{animationPlayState:playing?'running':'paused'}" :d="routePath(i)" pathLength="100"/>
        <rect x="198" :y="21+i*30" width="84" height="19" rx="5"/><text x="240" :y="35+i*30">{{phase.label}}</text>
      </g>
      <text class="caption" x="64" y="272">平台</text><text class="caption" x="416" y="272">设备</text>
    </svg></div>
    <p class="phase-state" aria-live="polite">第 {{ index + 1 }} / {{ phases.length }} 步 · {{ phases[index].state }} · {{ phaseDirectionLabel(phases[index]) }}<span v-if="phases[index].optional" class="badge unknown">可选步骤</span></p>
    <div class="phases"><button v-for="(phase,i) in phases" :key="i" :aria-pressed="index===i" @click="select(i)">{{phase.label}}</button></div>
    <p>{{phases[index].detail}}</p>
    <p class="phase-fields">关键字段：{{phases[index].fields}}</p>
    <p class="phase-note">示意时序（等间隔演示），非本次抓包真实时间。端到端简化：省去 SIP 服务器与媒体服务器之间的三方呼叫控制中转。依据 {{ PLAYBACK_SOURCE }}；媒体传输按 RFC 3550。</p>
  </section>
</template>
<style scoped>
.scope { align-self:center; margin:18px; padding:20px; background:radial-gradient(var(--line-2) .8px,transparent .9px) 0 0/14px 14px,var(--surface-2); border:1px solid var(--line); border-radius:14px; min-width:0; box-shadow: var(--panel-shadow); }
header,.phases {display:flex;align-items:center;justify-content:space-between;gap:6px}.phases{flex-wrap:wrap}h2{font-size:var(--fs-h, 15px);font-weight:650}.scope-svg{overflow-x:auto;overscroll-behavior:contain}.scope svg{display:block;width:100%;margin:15px 0 0}
.node rect,.route rect {fill:var(--surface);stroke:var(--line-strong)}.icon,.route path{fill:none;stroke:var(--text-3);stroke-width:1.6;stroke-linejoin:round;stroke-linecap:round}
.route path{stroke:var(--line-2)}.route.active path,.route.active rect{stroke:var(--brand-lt)}.route .packet{stroke-width:4;stroke-dasharray:6 94;animation:transmit 1.45s linear infinite}
@keyframes transmit{from{stroke-dashoffset:6}to{stroke-dashoffset:-94}}text{text-anchor:middle;fill:var(--text-3);font:600 12px var(--font-mono);font-variant-numeric:tabular-nums}.active text{fill:var(--brand-lt)}.caption{fill:var(--text);font-size:14px;font-family:inherit}
.phase-state{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:12px 0 0;font-size:12px;font-weight:600;color:var(--text)}
.phases button{flex:1 1 0;min-width:64px;min-height:28px;font:600 11px var(--font-mono);padding:7px 2px;color:var(--text-2);background:var(--surface);border:1px solid var(--line-2);border-radius:5px;cursor:pointer;font-variant-numeric:tabular-nums}.phases [aria-pressed=true]{border-color:var(--brand-lt);color:var(--brand-lt);background:var(--brand-soft)}
p{margin:12px 0 0;color:var(--text-2);font-size:var(--fs-body, 13px);line-height:1.7;min-height:2.8em}.phase-fields{margin-top:6px;min-height:0;font-size:12px;color:var(--text-3)}.phase-note{margin-top:6px;min-height:0;font-size:11px;color:var(--text-4);line-height:1.6}@media(max-width:550px){.scope{margin:8px;padding:14px}.scope-svg svg{min-width:440px}}@media(prefers-reduced-motion:reduce){.packet{display:none}}
</style>
