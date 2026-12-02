import { createRouter, createWebHistory } from 'vue-router'
import { resolveTaskContext } from './taskNavigation'
import { useTaskStore } from '../stores/task'
// 工作台是落地页，每次都会加载：静态引入让构建期就能算准首屏预算，
// 其余页面仍按路由懒加载。
import WorkbenchView from '../views/WorkbenchView.vue'

const routes = [
  // 主入口：单上传 + 瀑布式结果
  { path: '/', name: 'workbench', component: WorkbenchView },

  // 深入页（从瀑布中的链接进入）
  { path: '/sip', name: 'sip', component: () => import('../views/SipView.vue') },
  { path: '/media', name: 'media', component: () => import('../views/MediaView.vue') },
  { path: '/diagnostics', name: 'diagnostics', component: () => import('../views/DiagnosticsView.vue') },
  { path: '/insight', name: 'insight', component: () => import('../views/InsightView.vue') },
  { path: '/packets', name: 'packets', component: () => import('../views/PacketsView.vue') },
  { path: '/sessions/:id', name: 'session-detail', component: () => import('../views/SessionDetailView.vue') },
  // 历史任务深链接：/tasks/:id 打开对应任务的分析结果（由全局守卫设置当前任务）
  { path: '/tasks/:id(\\d+)', name: 'task', component: WorkbenchView },
  { path: '/tasks', name: 'tasks', component: () => import('../views/TasksView.vue') },
  { path: '/compare', name: 'compare', component: () => import('../views/CompareView.vue') },
  { path: '/compare/:id(\\d+)', name: 'comparison-detail', component: () => import('../views/ComparisonDetail.vue') },
  { path: '/settings', name: 'settings', component: () => import('../views/SettingsView.vue') },

  // 首跑向导（WinUI 3 路线 c）：懒加载路由，不进首屏预算。
  { path: '/onboarding', name: 'onboarding', component: () => import('../views/OnboardingView.vue') },

  // 未知路径进轻量 404 页，不再静默回工作台
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('../views/NotFoundView.vue') }
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(to, from, saved) {
    if (saved) return saved
    return { top: 0 }
  }
})

router.beforeEach(to => resolveTaskContext(to, useTaskStore()))

// R5-F-04：12 条懒加载路由的 chunk 加载失败时导航静默拒绝、页面无反馈。
// onError 捕获 chunk 加载失败类错误后，给一句中文提示并提供刷新入口
// （文案与 AsyncLoadError 同款）；横幅只建一次、直接挂 body，不依赖任何
// 组件 chunk；非 chunk 错误不处理，仍按原有逻辑走。
export function isChunkLoadError(error) {
  return /Failed to fetch dynamically imported module|Loading chunk \d+ failed/i
    .test(error?.message || '')
}

export function handleRouterError(error, reload = () => window.location.reload()) {
  if (!isChunkLoadError(error)) return
  if (document.getElementById('chunk-load-error')) return
  const bar = document.createElement('div')
  bar.id = 'chunk-load-error'
  bar.setAttribute('role', 'alert')
  bar.className = 'err-box'
  bar.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:9999;display:flex;gap:12px;align-items:center;box-shadow:0 4px 16px rgb(0 0 0 / 20%)'
  bar.textContent = '页面加载失败，可能是旧版缓存或部署中途刷新导致。请刷新页面重试。'
  const btn = document.createElement('button')
  btn.type = 'button'
  btn.textContent = '刷新页面'
  btn.addEventListener('click', reload)
  bar.appendChild(btn)
  document.body.appendChild(bar)
}

router.onError(handleRouterError)

export default router
