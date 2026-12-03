/** @vitest-environment jsdom */
// F-08：verdict hero 静默截断——超限时补「还有 N 条」并链到对应页。
/* global process */
// LinkVerdict 挂载实测；InsightView 挂载见下文 S-05 用例（mock api + 路由），
// 源码断言保留为结构锁。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { api } from '../src/api/client'
import { clearAll } from '../src/utils/taskCache'

// S-05：InsightView 挂载用例——api 全部 mock，任务缓存每用例清空，
// 避免 cachedLoad 跨用例命中旧 overview。
vi.mock('../src/api/client', () => ({
  api: { task: vi.fn(), overview: vi.fn(), natTopology: vi.fn() }
}))

const src = (rel) => readFileSync(join(process.cwd(), rel), 'utf8')
let hosts = []
let apps = []

async function mountLinkVerdict(props) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: LinkVerdict } = await import('../src/components/LinkVerdict.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/sip', name: 'sip', component: { template: '<div />' } },
      { path: '/media', name: 'media', component: { template: '<div />' } },
      { path: '/diagnostics', name: 'diagnostics', component: { template: '<div />' } }
    ]
  })
  await router.push('/')
  await router.isReady()
  const app = createApp(LinkVerdict, props)
  app.use(router)
  app.component('AppIcon', { props: ['name'], template: '<span />' })
  apps.push(app)
  app.mount(host)
  for (let i = 0; i < 5; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
  return host
}

beforeEach(() => {
  hosts = []
  apps = []
  localStorage.setItem('currentTaskId', '7')
  setActivePinia(createPinia())
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
  localStorage.removeItem('currentTaskId')
})

describe('LinkVerdict actions truncation (F-08)', () => {
  it('6 条行动建议只显示前 4 条，并补「还有 2 条，见诊断页」', async () => {
    const host = await mountLinkVerdict({
      stages: [], derived: false, rootCause: null,
      actions: ['查 A', '查 B', '查 C', '查 D', '查 E', '查 F']
    })
    const items = [...host.querySelectorAll('.chain-actions li')]
    expect(items).toHaveLength(5)
    expect(items.slice(0, 4).map(li => li.textContent)).toEqual(['1查 A', '2查 B', '3查 C', '4查 D'])
    const more = host.querySelector('.chain-more')
    expect(more.textContent).toContain('还有 2 条')
    expect(more.textContent).toContain('诊断页')
    expect(more.querySelector('a').getAttribute('href')).toBe('/diagnostics?task=7')
    // 角标按总数计，不再只报显示数
    expect(host.querySelector('.chain-panel-tag').textContent).toBe('6 项')
  })

  it('4 条以内不补余数行', async () => {
    const host = await mountLinkVerdict({
      stages: [], derived: false, rootCause: null, actions: ['查 A', '查 B']
    })
    expect(host.querySelector('.chain-more')).toBeNull()
    expect(host.querySelector('.chain-panel-tag').textContent).toBe('2 项')
  })
})

describe('InsightView hero truncation (F-08, source assertions)', () => {
  it('行动建议 / 主导规则 / 阶段超限都有余数提示并链到对应页', () => {
    const insight = src('src/views/InsightView.vue')
    expect(insight).toContain('actionsOverflow')
    expect(insight).toContain('还有 {{ actionsOverflow }} 条行动建议')
    expect(insight).toContain('leadRulesOverflow')
    expect(insight).toContain('还有 {{ leadRulesOverflow }} 条主导规则')
    expect(insight).toContain('stagesOverflow')
    expect(insight).toContain('还有 {{ stagesOverflow }} 个阶段未在此列出')
    expect(insight).toContain(`:to="{ name: 'diagnostics', query: { task: taskId } }"`)
    expect(insight).toContain('@click="exportOpen = true"')
  })

  it('PrecisionWorkspace 把 verdict.actions 全量传给 LinkVerdict', () => {
    const workspace = src('src/components/PrecisionWorkspace.vue')
    expect(workspace).toMatch(/const verdictActions = computed\(\(\) => Array\.isArray\(verdict\.value\?\.actions\)/)
    expect(workspace).toContain(':actions="verdictActions"')
  })
})

describe('InsightView stages truncation (S-05, mounted)', () => {
  const stub = { template: '<div />' }

  async function mountInsight(stages, revision = 1) {
    clearAll()
    localStorage.setItem('currentTaskId', '7')
    setActivePinia(createPinia())
    api.task.mockResolvedValue({ id: 7, status: 'completed', revision })
    api.overview.mockResolvedValue({ summary: {
      session_count: 1, signal_success: 1, signal_success_rate: 100,
      total_streams: 1, sessions_with_media: 1, packet_count: 100,
      capture_warnings: 0, diagnostics: { critical: 0, warning: 0, info: 0 },
      verdict: {
        status: 'attention', headline: '需关注', confidence: 'suspected',
        actions: ['查 A', '查 B'], lead_rule_ids: ['SIP-001'],
        stages
      }
    } })
    api.natTopology.mockResolvedValue(null)
    const host = document.createElement('div')
    document.body.appendChild(host)
    hosts.push(host)
    const { default: InsightView } = await import('../src/views/InsightView.vue')
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'workbench', component: stub },
        { path: '/insight', name: 'insight', component: stub },
        { path: '/diagnostics', name: 'diagnostics', component: stub },
        { path: '/sip', name: 'sip', component: stub },
        { path: '/media', name: 'media', component: stub },
        { path: '/packets', name: 'packets', component: stub },
        { path: '/tasks', name: 'tasks', component: stub },
        { path: '/tasks/:id', name: 'task', component: stub }
      ]
    })
    await router.push('/insight?task=7')
    await router.isReady()
    const app = createApp(InsightView)
    app.use(router)
    app.component('AppIcon', { props: ['name'], template: '<span />' })
    apps.push(app)
    app.mount(host)
    for (let i = 0; i < 10; i++) {
      await nextTick()
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    return host
  }

  const sevenStages = () => Array.from({ length: 7 }, (_, i) => ({
    key: `stage-${i + 1}`, label: `阶段 ${i + 1}`, status: i === 0 ? 'warning' : 'ok',
    summary: `阶段 ${i + 1} 摘要`, rule_ids: [`R-${i + 1}`]
  }))

  it('7 条 stages 只显示前 5 条，并补“还有 2 个阶段”', async () => {
    const host = await mountInsight(sevenStages())
    expect(host.querySelectorAll('.ins-stage')).toHaveLength(5)
    const more = host.querySelector('.ins-stages-more')
    expect(more).toBeTruthy()
    expect(more.textContent).toContain('还有 2 个阶段')
    expect(host.querySelector('.ins-section-count').textContent).toContain('5 / 7')
  })

  it('verdict.stages 全被滤掉时回落到派生阶段，不补余数行', async () => {
    const host = await mountInsight([null, 'x', 123], 2)
    expect(host.querySelectorAll('.ins-stage')).toHaveLength(5)
    expect(host.querySelector('.ins-stages-more')).toBeNull()
  })
})
