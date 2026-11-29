<script setup>
// 原生 radio 实现（已移除 reka-ui：全站仅此处用过它的 RadioGroup，
// 为一个单选组引入整库不值）。同 name 的原生 radio 自带方向键切换，
// roving 行由浏览器原生行为覆盖；选中态用 .checked 类同步样式。
defineProps({ profiles: { type: Object, required: true } })
const expert = defineModel({ type: String, required: true })
// packet 视角此前没有对应图标会渲染空白，补 'file'（AppIcon 已有）。
const icons = { general: 'compare', sip: 'signal', media: 'wave', packet: 'file', field: 'settings' }
</script>

<template>
  <div class="specialists" role="radiogroup" aria-label="会诊视角">
    <label v-for="(profile, key) in profiles" :key="key" class="specialist"
           :class="{ checked: expert === key }">
      <input v-model="expert" type="radio" name="ai-expert" :value="key" class="sr-radio" />
      <span class="glyph" aria-hidden="true"><AppIcon :name="icons[key] || 'file'" /></span>
      <span class="specialist-copy"><strong>{{ profile[0] }}</strong><small>{{ profile[1] }}</small></span>
      <span class="radio-dot" aria-hidden="true"></span>
    </label>
  </div>
</template>

<style scoped>
.specialists { display: grid; gap: var(--space-2, 8px); }
.specialist {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 52px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  color: var(--text);
  text-align: left;
  font: inherit;
  cursor: pointer;
  transition: background-color var(--dur) var(--ease), border-color var(--dur) var(--ease), box-shadow var(--dur) var(--ease);
}
.specialist:hover { background: var(--surface-2); border-color: var(--line-2); }
.specialist.checked {
  background: color-mix(in srgb, var(--status-ai) 9%, var(--surface));
  border-color: var(--status-ai);
  box-shadow: var(--shadow-lift, var(--panel-shadow));
}
.sr-radio { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.glyph {
  display: grid;
  place-items: center;
  flex: none;
  width: 32px;
  height: 32px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 9px;
  color: var(--text-2);
}
.glyph svg { width: 16px; height: 16px; }
.checked .glyph { background: var(--status-ai); color: var(--bg); border-color: transparent; }
.specialist-copy { min-width: 0; flex: 1; }
strong, small { display: block; }
strong { font-size: var(--fs-body, 13px); }
small { font-size: var(--fs-sm, 12px); line-height: 1.5; margin-top: 2px; color: var(--text-3); }
.radio-dot {
  flex: none;
  width: 16px;
  height: 16px;
  border: 2px solid var(--line-2);
  border-radius: 50%;
  background: var(--surface);
}
.checked .radio-dot { border-color: var(--status-ai); background: var(--status-ai); box-shadow: inset 0 0 0 3px var(--surface); }
.specialist:focus-within { outline: 2px solid var(--status-ai); outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) {
  .specialist { transition: none; }
}
</style>
