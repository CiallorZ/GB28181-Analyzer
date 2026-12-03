/** @vitest-environment jsdom */
// WinUI 3 路线 c：首跑向导挂载用例（mock api + 路由，见 winui3-route-c-plan §5.1-16）。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { api } from '../src/api/client'

vi.mock('../src/api/client', () => ({
  api: {
    health: vi.fn(), tools: vi.fn(), installTools: vi.fn(),
    upload: vi.fn(), analyze: vi.fn()
  }
}))

const stub = { template: '<div />' }
let hosts = []
let apps = []

const flush = async () => {
  for (let i = 0; i < 10; i++) {
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 0))
  }
}

function findButton(host, text) {
  return [...host.querySelectorAll('button')]
    .find(b => b.textContent.includes(text))
}

async function mountOnboarding() {
  const host = document.createElement('div')
  document.body.appendChild(host)
  hosts.push(host)
  const { default: OnboardingView } = await import('../src/views/OnboardingView.vue')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'workbench', component: stub },
      { path: '/onboarding', name: 'onboarding', component: stub },
      { path: '/settings', name: 'settings', component: stub },
      { path: '/tasks/:id', name: 'task', component: stub }
    ]
  })
  await router.push('/onboarding')
  await router.isReady()
  const app = createApp(OnboardingView)
  app.use(router)
  apps.push(app)
  app.mount(host)
  await flush()
  return { host, router }
}

beforeEach(() => {
  hosts = []
  apps = []
  localStorage.removeItem('gb28181-onboarding')
  setActivePinia(createPinia())
  window.nsh = { postMessage: vi.fn() }
  api.health.mockResolvedValue({
    dependencies: { tshark: false, capinfos: true, dumpcap: true, ffmpeg: false, ffprobe: true }
  })
  api.tools.mockResolvedValue({ tools: {} })
  api.installTools.mockResolvedValue({ tools: {} })
})

afterEach(() => {
  apps.forEach(app => { try { app.unmount() } catch { /* 已卸载 */ } })
  hosts.forEach(host => host.remove())
  vi.clearAllMocks()
  vi.unstubAllGlobals()
  delete window.nsh
})

describe('OnboardingView (WinUI 3 route c)', () => {
  it('4 步渲染：欢迎步有开始检查与跳过入口', async () => {
    const { host } = await mountOnboarding()
    expect(host.querySelectorAll('.ob-steps li')).toHaveLength(4)
    expect(findButton(host, '开始检查')).toBeTruthy()
    expect(findButton(host, '跳过引导')).toBeTruthy()
  })

  it('缺 TShark 时第 2 步出阻断条，一键安装走确认框并重测', async () => {
    api.tools.mockResolvedValue({
      tools: { tshark: { available: false, path: '', source: 'missing' } }
    })
    api.installTools.mockResolvedValue({
      tools: { tshark: { available: true, path: 'C:\\tshark.exe', source: 'path' } }
    })
    const { host } = await mountOnboarding()
    findButton(host, '开始检查').click()
    await flush()
    expect(host.textContent).toContain('缺少 TShark')
    expect(findButton(host, '一键安装缺失依赖')).toBeTruthy()
    findButton(host, '一键安装缺失依赖').click()
    await flush()
    expect(host.querySelector('.cd-dialog')).toBeTruthy()
    findButton(host, '开始安装').click()
    await flush()
    expect(api.installTools).toHaveBeenCalled()
    expect(api.health).toHaveBeenCalledTimes(2)
    expect(window.nsh.postMessage).toHaveBeenCalledWith('install-busy')
    expect(window.nsh.postMessage).toHaveBeenCalledWith('install-idle')
  })

  it('跳过引导写完成标记并回工作台', async () => {
    const { host, router } = await mountOnboarding()
    findButton(host, '跳过引导').click()
    await flush()
    expect(JSON.parse(localStorage.getItem('gb28181-onboarding')).done).toBe(true)
    expect(router.currentRoute.value.path).toBe('/')
  })

  it('试跑示例成功后跳到新任务', async () => {
    vi.stubGlobal('fetch', async () => ({
      ok: true, blob: async () => new Blob(['demo'])
    }))
    api.upload.mockResolvedValue({ task_id: 7 })
    api.analyze.mockResolvedValue({})
    const { host, router } = await mountOnboarding()
    findButton(host, '开始检查').click()
    await flush()
    findButton(host, '下一步：试跑示例').click()
    await flush()
    findButton(host, '导入示例抓包并分析').click()
    await flush()
    expect(api.upload).toHaveBeenCalled()
    expect(api.analyze).toHaveBeenCalledWith(7)
    expect(router.currentRoute.value.name).toBe('task')
    expect(router.currentRoute.value.params.id).toBe('7')
  })

  it('依赖全就绪时第 2 步显示就绪，不出阻断条', async () => {
    api.health.mockResolvedValue({
      dependencies: { tshark: true, capinfos: true, dumpcap: true, ffmpeg: true, ffprobe: true }
    })
    const { host } = await mountOnboarding()
    findButton(host, '开始检查').click()
    await flush()
    expect(host.textContent).toContain('依赖全部就绪')
    expect(host.textContent).not.toContain('缺少 TShark')
  })

  it('确认框打开时再点安装不覆盖第一次确认（R4-F-08 单槽位）', async () => {
    api.tools.mockResolvedValue({
      tools: { tshark: { available: false, path: '', source: 'missing' } }
    })
    const { host } = await mountOnboarding()
    findButton(host, '开始检查').click()
    await flush()
    findButton(host, '一键安装缺失依赖').click()
    await flush()
    expect(host.querySelector('.cd-dialog')).toBeTruthy()
    // 确认框打开期间再点安装：第二次 askConfirm 直接按取消结算，
    // 不覆盖第一次的 resolve、不重复安装；第一次确认仍在等用户操作。
    findButton(host, '一键安装缺失依赖').click()
    await flush()
    expect(host.querySelector('.cd-dialog')).toBeTruthy()
    expect(api.installTools).not.toHaveBeenCalled()
    findButton(host, '开始安装').click()
    await flush()
    expect(api.installTools).toHaveBeenCalledTimes(1)
  })
})
