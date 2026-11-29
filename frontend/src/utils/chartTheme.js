/**
 * 图表配色：直接从 CSS 变量读，明暗主题切换后重绘即可自动跟随。
 * 以前各视图把 #18212d 之类的深色写死在 option 里，浅色主题下
 * 文字与网格仍是深色，读不出来。
 *
 * 跟随方式：App.vue 切换主题时派发 `alma-theme-changed` 事件，
 * 各视图在该事件上重新调用 chartPalette()/chartBase() 并 setOption
 * 即可同步；本模块不持有图表实例、不做动态 import 之外的加载。
 */
export function chartPalette() {
  const cs = getComputedStyle(document.documentElement)
  const v = (name, fallback = '') => cs.getPropertyValue(name).trim() || fallback
  return {
    text: v('--text-2'),
    dim: v('--text-3'),
    faint: v('--text-4'),
    line: v('--line'),
    line2: v('--line-2'),
    surface: v('--surface'),
    surface2: v('--surface-2'),
    tipBg: v('--surface-2'),
    tipBorder: v('--line-2'),
    tipText: v('--text'),
    brand: v('--chart-primary') || v('--brand'),
    ds: v('--chart-blue'),
    ai: v('--status-ai'),
    ok: v('--ok'),
    warn: v('--warning'),
    crit: v('--critical'),
    info: v('--info'),
    unknown: v('--unknown')
  }
}

export function chartBase(extra = {}) {
  const c = chartPalette()
  return {
    animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    backgroundColor: 'transparent',
    textStyle: { color: c.text, fontSize: 11 },
    tooltip: {
      backgroundColor: c.tipBg,
      borderColor: c.tipBorder,
      borderWidth: 1,
      textStyle: { color: c.tipText, fontSize: 11.5 },
      extraCssText: 'border-radius:6px;box-shadow:0 4px 16px rgba(0,0,0,.18)'
    },
    ...extra
  }
}

/** 坐标轴与网格的共享样式：颜色全部取自主题 token。 */
export function chartAxis() {
  const c = chartPalette()
  return {
    axisLine: { lineStyle: { color: c.line2 } },
    axisTick: { lineStyle: { color: c.line2 } },
    axisLabel: { color: c.dim, fontSize: 11 },
    splitLine: { lineStyle: { color: c.line } }
  }
}

export function seriesPalette() {
  const c = chartPalette()
  return [c.brand, c.info, c.ok, c.warn, c.ai, c.ds, c.dim]
}
