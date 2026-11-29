<script setup>
// 原生 radio 实现（已移除 reka-ui：全站仅此处用过它的 RadioGroup，
// 为一个单选组引入整库不值）。同 name 的原生 radio 自带方向键切换，
// roving 行由浏览器原生行为覆盖；选中态用 .checked 类同步样式。
defineProps({ profiles: { type: Object, required: true } })
const expert = defineModel({ type: String, required: true })
const icons = { general: 'compare', sip: 'signal', media: 'wave', field: 'settings' }
</script>

<template>
  <div class="specialists" role="radiogroup" aria-label="会诊视角">
    <label v-for="(profile, key) in profiles" :key="key" class="specialist"
           :class="{ checked: expert === key }">
      <input v-model="expert" type="radio" name="ai-expert" :value="key" class="sr-radio" />
      <span class="glyph"><AppIcon :name="icons[key]" /></span>
      <span><strong>{{ profile[0] }}</strong><small>{{ profile[1] }}</small></span>
    </label>
  </div>
</template>

<style scoped>
.specialists { display:grid; gap:6px; }
.specialist { display:flex; align-items:center; gap:10px; width:100%; padding:12px 10px; border:1px solid transparent; border-radius:var(--radius-sm); background:transparent; color:var(--text); text-align:left; font:inherit; cursor:pointer; transition:background-color var(--dur),border-color var(--dur); }
.specialist:hover { background:var(--surface-2); }
.specialist.checked { background:var(--bg-selected); border-color:color-mix(in srgb,var(--brand) 28%,var(--line)); }
.sr-radio { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
.glyph { display:grid; place-items:center; flex:none; width:30px; height:30px; background:var(--surface-2); border:1px solid var(--line); border-radius:8px; color:var(--text-2); }
.glyph svg { width:16px; height:16px; }
.checked .glyph { background:var(--brand); color:white; border-color:transparent; }
strong,small { display:block; } strong { font-size:13px; } small { font-size:11px; line-height:1.5; margin-top:3px; color:var(--text-3); }
.specialist:focus-within { outline:2px solid var(--focus-ring); outline-offset:1px; }
</style>
