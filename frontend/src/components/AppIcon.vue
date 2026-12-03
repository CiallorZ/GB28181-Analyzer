<script setup>
import { computed } from 'vue'

// 单一图标体系：24×24 网格、描边 1.5px（正文 400 字重）、圆角端点与连接、
// 只用 currentColor。激活态描边加粗由调用方 CSS（.current .app-icon）处理，
// 不另出填充版图标。
const props = defineProps({ name: { type: String, required: true } })
const paths = {
  info: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M12 11v5m0-8v.5"],
  check: ["m5 12.5 4.5 4.5L19 7.5", ""],
  "warning": ["M12 4.5 20.5 19.5h-17z", "M12 10v4.5m0 3v.5"],
  "down": ["m6 9 6 6 6-6", ""],
  "signal": ["M4 5v14M20 5v14", "M8 9.5h8m0 0-2.5-2.5m2.5 2.5-2.5 2.5M16 14.5H8m0 0 2.5-2.5M8 14.5l2.5 2.5"],
  "wave": ["M3 12h2.5l2-6 3.5 12 3-9 1.5 3H21", ""],
  "codec": ["M4 5a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1z", "M8 4v3M8 17v3M16 4v3M16 17v3"],
  "home": [
    "m3.5 10.5 8.5-7 8.5 7",
    "M5.5 9.5V19a1 1 0 0 0 1 1H10v-5.5h4V20h3.5a1 1 0 0 0 1-1V9.5"
  ],
  "history": [
    "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8",
    "M3 3v5h5M12 7v5l4 2"
  ],
  "compare": [
    "M4 7h13m0 0-3-3m3 3-3 3M20 17H7m0 0 3-3m-3 3 3 3",
    ""
  ],
  "settings": [
    "M4 7h5m5 0h6M4 17h9m5 0h2",
    "M9 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0"
  ],
  "back": [
    "m14.5 5.5-7 6.5 7 6.5",
    "M7.5 12H21"
  ],
  "close": [
    "m6 6 12 12",
    "m18 6-12 12"
  ],
  "send": [
    "M3.5 10.3 20 3.8l-5.4 16.6-3.4-7.6z",
    "m11.3 12.8 5.2-5.2"
  ],
  "file": [
    "M13.5 3.5H7a1 1 0 0 0-1 1v15a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V8z",
    "M13.5 3.5V8H18M9 13h6M9 16.5h4"
  ],
  "upload": [
    "M4 15v3.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V15",
    "M12 15V4m-4.2 4.2L12 4l4.2 4.2"
  ],
  pause: ["M9 5v14M15 5v14", ""],
  "play": [
    "M7 5.8q0-1.7 1.5-.8l11 6.2q1.4.8 0 1.6l-11 6.2Q7 20 7 18.2z",
    ""
  ],
  "monitor": [
    "M4 4.5h16a1 1 0 0 1 1 1v11H3v-11a1 1 0 0 1 1-1zM8 20h8m-4-3v3",
    "m6 11 2.5 0 2-3 2.2 5 2-3h2.6"
  ],
  "storage": [
    "M12 3c4.97 0 9 1.34 9 3s-4.03 3-9 3-9-1.34-9-3 4.03-3 9-3z",
    "M3 6v12c0 1.66 4.03 3 9 3s9-1.34 9-3V6M3 12c0 1.66 4.03 3 9 3s9-1.34 9-3"
  ],
  "next": [
    "m9 5.5 7 6.5-7 6.5",
    ""
  ],
  "prev": [
    "m15 5.5-7 6.5 7 6.5",
    ""
  ],
  "open": [
    "M14 4.5h5.5V10",
    "M19.5 4.5 11 13M18 13.5V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5.5"
  ],
  "forward": [
    "m9.5 5.5 7 6.5-7 6.5",
    "M16.5 12H3"
  ],
  "plus": [
    "M5 12h14",
    "M12 5v14"
  ],
  "minus": [
    "M5 12h14",
    ""
  ]
}
const icon = computed(() => paths[props.name] || paths.info)
</script>
<template>
  <svg class="app-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
    <path :d="icon[0]" />
    <path v-if="icon[1]" :d="icon[1]" />
  </svg>
</template>
<style scoped>
.app-icon {
  display: inline-block; width: 1.15em; height: 1.15em; flex: none; vertical-align: -.18em;
  /* 按下反馈由调用方在 :active 时给 transform: scale(.96)；这里只声明要动
     的属性（transform / opacity），150ms ease-out。减弱动效下按下缩放保留。 */
  transition: transform 150ms ease-out, opacity 150ms ease-out;
}
</style>
