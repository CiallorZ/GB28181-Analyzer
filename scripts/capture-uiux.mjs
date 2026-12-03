#!/usr/bin/env node
/**
 * Dual-theme visual regression for the three v1.5 anchor views.
 *
 * Starts a seeded, throw-away backend (scripts/ui-demo-seed.py), serves the
 * production build with `vite preview`, and drives headless Edge over CDP to
 * capture workbench / results / sip in light and dark at 1440x900.
 *
 * No third-party browser dependency: Node >= 22 built-in WebSocket + fetch.
 *
 * Usage:
 *   node scripts/capture-uiux.mjs --python backend/.venv/Scripts/python.exe
 *   node scripts/capture-uiux.mjs --skip-build
 *   node scripts/capture-uiux.mjs --narrow --skip-build
 *     窄屏模式（F-07）：390px 视口（844 高，mobile 仿真），工作台 / 洞察 /
 *     SIP / 报文 / 诊断 / 会话详情 / 设置 / 历史任务各截深/浅两套，
 *     断言无页面级横向溢出（document.documentElement.scrollWidth <= 390）。
 *     窄屏同样跑键盘行为断言（M-05）：verifyBehaviour(narrow=true)——
 *     `[` 在窄屏下改为状态断言（≤1100px 侧栏已是图标态），另有 j/k 堆叠
 *     列表移动与 / 过滤联动两条窄屏特有断言。产物默认写
 *     docs/screenshots/uiux/v17-narrow/。浏览器用 EDGE_PATH 指定
 *     （Windows 上默认找 Edge；VM 里可指到 Chrome for Testing）。
 */
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const FRONTEND = join(ROOT, 'frontend')
const OUT_ARG = process.argv.indexOf('--out')
const args = process.argv.slice(2)
const narrow = args.includes('--narrow')
const OUT = join(ROOT, OUT_ARG >= 0 && process.argv[OUT_ARG + 1]
  ? process.argv[OUT_ARG + 1]
  : (narrow ? 'docs/screenshots/uiux/v17-narrow' : 'docs/screenshots/uiux/v15'))
const API_PORT = 8788
const PREVIEW_PORT = 4173
const CDP_PORT = 9333
const DATA_DIR = join(ROOT, 'build', 'ui-demo')

const skipBuild = args.includes('--skip-build')
const extra = args.includes('--extra')
const pythonArg = args[args.indexOf('--python') + 1]
const PYTHON = pythonArg && !pythonArg.startsWith('--')
  ? resolve(ROOT, pythonArg)
  : (existsSync(join(ROOT, 'backend', '.venv', 'Scripts', 'python.exe'))
    ? join(ROOT, 'backend', '.venv', 'Scripts', 'python.exe')
    : 'python')
const EDGE = [
  process.env.EDGE_PATH,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe'
].filter(Boolean).find(existsSync)

const children = []

function run(command, options = {}) {
  const child = spawn(command, options.args || [], {
    cwd: options.cwd || ROOT,
    env: options.env || process.env,
    stdio: options.stdio || 'ignore',
    windowsHide: true,
    shell: process.platform === 'win32' && /\.(cmd|bat)$/i.test(command)
  })
  children.push(child)
  return child
}

function runCommand(command, options) {
  const child = run(command, options)
  return new Promise((resolvePromise, reject) => {
    child.on('error', reject)
    child.on('exit', (code) => code === 0 ? resolvePromise() : reject(new Error(`${command} exited ${code}`)))
  })
}

async function waitFor(url, label, timeout = 45000) {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url)
      if (response.ok) return
    } catch { /* not ready */ }
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`${label} did not become ready: ${url}`)
}

async function stopTree(child) {
  if (!child || child.killed) return
  if (process.platform === 'win32') {
    await new Promise((resolvePromise) => {
      const killer = spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true })
      killer.on('exit', resolvePromise)
      killer.on('error', resolvePromise)
    })
    return
  }
  child.kill('SIGTERM')
}

class Cdp {
  constructor(ws) {
    this.ws = ws
    this.next = 1
    this.pending = new Map()
    this.events = new Map()
    ws.addEventListener('message', (event) => {
      const data = JSON.parse(event.data)
      if (data.id && this.pending.has(data.id)) {
        const { resolve: done, reject } = this.pending.get(data.id)
        this.pending.delete(data.id)
        data.error ? reject(new Error(data.error.message)) : done(data.result)
        return
      }
      if (data.method) {
        const queue = this.events.get(data.method) || []
        queue.splice(0).forEach((resolve) => resolve(data.params))
      }
    })
  }

  send(method, params = {}) {
    const id = this.next++
    return new Promise((resolvePromise, reject) => {
      this.pending.set(id, { resolve: resolvePromise, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
    })
  }

  waitEvent(method, timeout = 15000) {
    return new Promise((resolvePromise, reject) => {
      const queue = this.events.get(method) || []
      queue.push(resolvePromise)
      this.events.set(method, queue)
      setTimeout(() => {
        const pending = this.events.get(method) || []
        this.events.set(method, pending.filter((entry) => entry !== resolvePromise))
        reject(new Error(`timeout waiting for ${method}`))
      }, timeout).unref?.()
    })
  }
}

async function connectCdp() {
  const version = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json()
  const ws = new WebSocket(version.webSocketDebuggerUrl)
  await new Promise((resolvePromise, reject) => {
    ws.addEventListener('open', resolvePromise, { once: true })
    ws.addEventListener('error', reject, { once: true })
  })
  return new Cdp(ws)
}

async function openTarget(cdp) {
  const response = await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: 'PUT' })
  const target = await response.json()
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((resolvePromise, reject) => {
    ws.addEventListener('open', resolvePromise, { once: true })
    ws.addEventListener('error', reject, { once: true })
  })
  return new Cdp(ws)
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function evaluate(cdp, expression) {
  const result = await cdp.send('Runtime.evaluate', {
    expression, returnByValue: true, awaitPromise: true
  })
  if (result.exceptionDetails) {
    const detail = result.exceptionDetails.exception?.description
      || result.exceptionDetails.text
      || 'evaluation failed'
    throw new Error(detail + ' :: ' + expression.slice(0, 120))
  }
  return result.result?.value
}

async function waitForSelector(cdp, selector, timeout = 20000) {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    const found = await evaluate(cdp, `Boolean(document.querySelector(${JSON.stringify(selector)}))`)
    if (found) return
    await sleep(200)
  }
  throw new Error(`selector not found: ${selector}`)
}

async function navigate(cdp, url) {
  const loaded = cdp.waitEvent('Page.loadEventFired')
  await cdp.send('Page.navigate', { url })
  await loaded
}

async function press(cdp, key, options = {}) {
  await evaluate(cdp, `document.body.dispatchEvent(new KeyboardEvent('keydown', ${JSON.stringify({
    key, bubbles: true, ctrlKey: Boolean(options.ctrlKey)
  })}))`)
  await sleep(180)
}

async function verifyBehaviour(cdp, origin, taskId, taskBId, narrow = false) {
  const checks = []
  const record = (name, pass, detail) => {
    checks.push({ name, pass, detail })
    console.log(`  ${pass ? 'PASS' : 'FAIL'} ${name}${detail ? ' — ' + detail : ''}`)
    if (!pass) throw new Error('behaviour check failed: ' + name)
  }

  await navigate(cdp, origin + '/tasks')
  await waitForSelector(cdp, '.task-list table')
  await evaluate(cdp, "document.querySelector('.btn-mini.danger').click()")
  await waitForSelector(cdp, '.cd-dialog')
  const dialog = await evaluate(cdp, `({
    role: document.querySelector('.cd-dialog').getAttribute('role'),
    modal: document.querySelector('.cd-dialog').getAttribute('aria-modal'),
    focused: document.activeElement?.className,
    text: document.querySelector('.cd-dialog').innerText.slice(0, 40)
  })`)
  record('ConfirmDialog role/aria-modal', dialog.role === 'dialog' && dialog.modal === 'true', JSON.stringify(dialog))
  record('ConfirmDialog initial focus on cancel', String(dialog.focused).includes('btn'), dialog.focused)
  await press(cdp, 'Escape')
  await sleep(450)
  record('Esc closes ConfirmDialog', await evaluate(cdp, "!document.querySelector('.cd-dialog')"))

  await navigate(cdp, origin + `/sip?task=${taskId}`)
  await waitForSelector(cdp, '.side .sess')
  await press(cdp, '?')
  await waitForSelector(cdp, '.cheat-panel')
  record('? opens shortcut sheet', await evaluate(cdp, "document.querySelector('.cheat-panel').getAttribute('aria-modal') === 'true'"))
  await press(cdp, 'Escape')
  await sleep(450)
  record('Esc closes shortcut sheet', await evaluate(cdp, "!document.querySelector('.cheat-panel')"))

  await press(cdp, '/')
  record('/ focuses filter', await evaluate(cdp, "document.activeElement?.hasAttribute('data-shortcut-search') === true"), await evaluate(cdp, 'document.activeElement?.placeholder || ""'))
  await press(cdp, '[')
  if (narrow) {
    // M-05：≤1100px 时 CSS 已把侧栏压成 56px 图标栏（App.vue 的媒体查询），
    // 再加 .compact 也无视觉变化；窄屏下只断言状态（.compact 类翻转）与
    // 切换按钮本身被隐藏，不对视觉宽度做断言。
    record('[ (narrow) toggles sidebar state only', await evaluate(cdp, "document.querySelector('.app').classList.contains('compact')"))
    record('[ (narrow) sidebar toggle hidden', await evaluate(cdp, "getComputedStyle(document.querySelector('.sidebar-toggle')).display === 'none'"))
  } else {
    record('[ collapses sidebar', await evaluate(cdp, "document.querySelector('.app').classList.contains('compact')"))
  }
  await press(cdp, ']')

  await evaluate(cdp, "document.querySelector('tbody [data-shortcut-row]').click()")
  await evaluate(cdp, `document.querySelector('tbody [data-shortcut-row]').dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))`)
  await sleep(500)
  record('Enter jumps to raw packet', await evaluate(cdp, "location.pathname === '/packets'"), await evaluate(cdp, 'location.search'))

  await navigate(cdp, origin + `/sip?task=${taskId}`)
  await waitForSelector(cdp, '.side .sess')
  await press(cdp, '1', { ctrlKey: true })
  await sleep(500)
  record('Ctrl+1 opens overview', await evaluate(cdp, "location.pathname === '/tasks/" + taskId + "'"), await evaluate(cdp, 'location.pathname'))

  if (narrow) {
    // M-05 窄屏特有断言：≤860px 时会话列表堆叠在主区上方（SipView 媒体查询），
    // j/k 仍要在堆叠后的列表里移动选中项；/ 聚焦后输入过滤词，消息列表随之过滤。
    // 种子数据：3 个会话，会话 1 有 7 条消息（call-id 前缀 a84f2c31），
    // 会话 2 前缀 b91e3d42。
    await navigate(cdp, origin + `/sip?task=${taskId}`)
    await waitForSelector(cdp, '.side .sess')
    const sessIndex = () => evaluate(cdp, "[...document.querySelectorAll('.side .sess')].findIndex(el => el.classList.contains('on'))")
    const sessCount = await evaluate(cdp, "document.querySelectorAll('.side .sess').length")
    record('narrow session list has 2+ sessions', sessCount >= 2, String(sessCount))
    await evaluate(cdp, "document.querySelector('.side .sess').focus(); document.querySelector('.side .sess').click()")
    await sleep(300)
    const first = await sessIndex()
    await press(cdp, 'j')
    const second = await sessIndex()
    record('j moves selection in stacked session list', first === 0 && second === 1, `${first} -> ${second}`)
    await press(cdp, 'k')
    const back = await sessIndex()
    record('k moves selection back in stacked session list', back === 0, `${second} -> ${back}`)
    // / 过滤联动：当前选中会话 1，输入会话 2 的 call-id 前缀后本会话消息
    // 应被滤空；清空过滤词后恢复（双向验证，不会被恒空的表骗过）。
    const rowCount = () => evaluate(cdp, "document.querySelectorAll('tbody [data-shortcut-row]').length")
    const before = await rowCount()
    await press(cdp, '/')
    record('narrow / focuses filter', await evaluate(cdp, "document.activeElement?.hasAttribute('data-shortcut-search') === true"))
    await evaluate(cdp, `(() => {
      const input = document.querySelector('[data-shortcut-search]')
      input.value = 'b91e3d42'
      input.dispatchEvent(new Event('input', { bubbles: true }))
      return input.value
    })()`)
    await sleep(400)
    const filtered = await rowCount()
    record('narrow / filter narrows message list', before > 0 && filtered === 0, `${before} -> ${filtered}`)
    await evaluate(cdp, `(() => {
      const input = document.querySelector('[data-shortcut-search]')
      input.value = ''
      input.dispatchEvent(new Event('input', { bubbles: true }))
      return true
    })()`)
    await sleep(400)
    const restored = await rowCount()
    record('narrow clearing filter restores message list', restored === before, `${filtered} -> ${restored}`)
  }

  if (taskBId) {
    await navigate(cdp, origin + '/compare')
    await waitForSelector(cdp, '.page select')
    await evaluate(cdp, `(async () => {
      for (let i = 0; i < 60; i++) {
        const selects = [...document.querySelectorAll('.page select')]
        if (selects.length >= 2 && selects[0].options.length > 1) {
          const set = (el, value) => {
            el.value = String(value)
            el.dispatchEvent(new Event('change', { bubbles: true }))
          }
          set(selects[0], ${taskId})
          set(selects[1], ${taskBId})
          return true
        }
        await new Promise(resolve => setTimeout(resolve, 200))
      }
      return false
    })()`)
    await waitForSelector(cdp, '.cand-row')
    record('candidate pair starts unconfirmed', await evaluate(cdp,
      "document.querySelector('.cand-row input').checked === false"))
    await evaluate(cdp, "document.querySelector('.cand-row input').click()")
    await sleep(200)
    record('checking a candidate marks it chosen', await evaluate(cdp,
      "Boolean(document.querySelector('.cand-row.chosen'))"))
    await evaluate(cdp, "document.querySelector('.form-actions .btn.primary').click()")
    await sleep(800)
    record('confirmed pair creates comparison', await evaluate(cdp,
      "location.pathname.startsWith('/compare/') && Number(location.pathname.split('/').pop()) > 0"), await evaluate(cdp, 'location.pathname'))
  }

  return checks
}

async function main() {
  if (!EDGE) throw new Error('Microsoft Edge not found. Set EDGE_PATH.')
  await mkdir(OUT, { recursive: true })
  await rm(DATA_DIR, { recursive: true, force: true })

  if (!skipBuild) {
    console.log('Building frontend…')
    const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'
    await runCommand(npm, { args: ['run', 'build'], cwd: FRONTEND })
  }

  console.log('Seeding demo database…')
  const seed = await new Promise((resolvePromise, reject) => {
    const child = run(PYTHON, { args: [join(ROOT, 'scripts', 'ui-demo-seed.py'), '--data-dir', DATA_DIR], cwd: ROOT, stdio: 'pipe' })
    let out = ''
    child.stdout?.on('data', (chunk) => { out += chunk })
    child.on('error', reject)
    child.on('exit', (code) => code === 0 ? resolvePromise(out) : reject(new Error(`seed exited ${code}`)))
  })
  const seeded = JSON.parse(seed.trim().split('\n').at(-1))
  const taskId = seeded.task_id
  const taskBId = seeded.task_b_id

  const backendEnv = {
    ...process.env,
    DATA_DIR,
    DATABASE_URL: 'sqlite:///' + join(DATA_DIR, 'ui-demo.db').replaceAll('\\', '/'),
    ALLOWED_HOSTS: '127.0.0.1,localhost',
    KEEP_TASKS: '50', KEEP_DAYS: '0', DISK_BUDGET_MB: '100000'
  }
  console.log('Starting analysis service…')
  run(PYTHON, {
    args: ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(API_PORT)],
    cwd: join(ROOT, 'backend'), env: backendEnv
  })
  await waitFor(`http://127.0.0.1:${API_PORT}/api/v1/health`, 'backend')

  const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'
  console.log('Starting preview server…')
  run(npm, {
    args: ['run', 'preview', '--', '--host', '127.0.0.1', '--port', String(PREVIEW_PORT), '--strictPort'],
    cwd: FRONTEND
  })
  await waitFor(`http://127.0.0.1:${PREVIEW_PORT}/`, 'vite preview')

  const profile = await mkdtemp(join(tmpdir(), 'gba-uiux-'))
  console.log('Launching headless Edge…')
  run(EDGE, {
    args: [
      '--headless=new', `--remote-debugging-port=${CDP_PORT}`, '--remote-allow-origins=*',
      `--user-data-dir=${profile}`, '--no-first-run', '--disable-gpu',
      // root 身份跑 headless Chrome（如 Linux CI/容器）时必需；Windows 上无影响。
      '--no-sandbox', '--disable-dev-shm-usage',
      '--hide-scrollbars', '--force-device-scale-factor=1', 'about:blank'
    ]
  })
  await waitFor(`http://127.0.0.1:${CDP_PORT}/json/version`, 'Edge CDP')

  const cdp = await openTarget(await connectCdp())
  await cdp.send('Page.enable')
  await cdp.send('Runtime.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride', narrow
    ? { width: 390, height: 844, deviceScaleFactor: 1, mobile: true }
    : { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })

  const origin = `http://127.0.0.1:${PREVIEW_PORT}`
  // 窄屏模式要截会话详情页：会放 ID 不由种子打印，从任务会话列表取首个。
  let sessionId = null
  if (narrow) {
    const list = await (await fetch(
      `http://127.0.0.1:${API_PORT}/api/v1/tasks/${taskId}/sessions?page_size=1`)).json()
    sessionId = list.items?.[0]?.id ?? null
    if (!sessionId) throw new Error(`narrow mode: no session found for task ${taskId}`)
  }
  await navigate(cdp, origin + '/')
  const shots = narrow ? [
    { name: 'workbench', path: '/', task: false, wait: '.capture-home' },
    // R6：窄屏同样覆盖已完成任务的工作台瀑布（读数 / 仪器 / 点播示意），
    // 只截 capture-home 验不到这些模块在 390px 下的缩放。
    { name: 'results', path: `/tasks/${taskId}`, task: true, wait: '.station' },
    { name: 'insight', path: `/insight?task=${taskId}`, task: true, wait: '.insight-page .ins-stage' },
    { name: 'sip', path: `/sip?task=${taskId}`, task: true, wait: '.side .sess, .ladder-svg' },
    { name: 'packets', path: `/packets?task=${taskId}`, task: true,
      wait: '.pkt-tbl tbody tr[data-packet-id]' },
    { name: 'diagnostics', path: `/diagnostics?task=${taskId}`, task: true, wait: '.findings-layout .diag-card' },
    { name: 'session-detail', path: `/sessions/${sessionId}?task=${taskId}`, task: true, wait: '.page' },
    { name: 'settings', path: '/settings', task: false, wait: '.page' },
    { name: 'tasks', path: '/tasks', task: false, wait: '.task-list table' }
  ] : [
    { name: 'workbench', path: '/', task: false, wait: '.capture-home' },
    { name: 'results', path: `/tasks/${taskId}`, task: true, wait: '.station' },
    { name: 'sip', path: `/sip?task=${taskId}`, task: true, wait: '.side .sess, .ladder-svg' },
    ...(extra ? [
      { name: 'insight', path: `/insight?task=${taskId}`, task: true, wait: '.insight-page .ins-stage', scroll: '.nat-section' },
      { name: 'diagnostics', path: `/diagnostics?task=${taskId}`, task: true, wait: '.findings-layout .diag-card' },
      { name: 'media', path: `/media?task=${taskId}`, task: true, wait: '.page' },
      { name: 'tasks', path: '/tasks', task: false, wait: '.task-list table' },
      { name: 'packets', path: `/packets?task=${taskId}`, task: true,
        wait: '.pkt-tbl tbody tr[data-packet-id]' },
      { name: 'report-dialog', path: `/insight?task=${taskId}`, task: true,
        wait: '.report-dialog',
        setup: () => `(async () => {
          for (let i = 0; i < 60; i++) {
            const button = document.querySelector('.ins-head-actions .btn');
            if (button) { button.click(); return true; }
            await new Promise(resolve => setTimeout(resolve, 200));
          }
          return false;
        })()` },
      ...(taskBId ? [{ name: 'compare', path: '/compare', task: false,
        wait: '.cand-row, .cand-state.empty',
        setup: (a, b) => `(async () => {
          for (let i = 0; i < 60; i++) {
            const selects = [...document.querySelectorAll('.page select')];
            if (selects.length >= 2 && selects[0].options.length > 1) {
              const set = (el, value) => {
                el.value = String(value);
                el.dispatchEvent(new Event('change', { bubbles: true }));
              };
              set(selects[0], ${a});
              set(selects[1], ${b});
              return true;
            }
            await new Promise(resolve => setTimeout(resolve, 200));
          }
          return false;
        })()` }] : [])
    ] : [])
  ]
  const report = []

  for (const shot of shots) {
    for (const theme of ['light', 'dark']) {
      await navigate(cdp, origin + '/')
      await evaluate(cdp, `
        localStorage.setItem('appearance', ${JSON.stringify(theme)});
        ${shot.task
          ? `localStorage.setItem('currentTaskId', ${JSON.stringify(String(taskId))});`
          : `localStorage.removeItem('currentTaskId');`}
        true
      `)
      await navigate(cdp, origin + shot.path)
      if (shot.setup) {
        await evaluate(cdp, shot.setup(taskId, taskBId))
        await sleep(250)
      }
      await waitForSelector(cdp, shot.wait)
      if (shot.scroll) {
        await evaluate(cdp, `document.querySelector(${JSON.stringify(shot.scroll)})?.scrollIntoView({ block: 'start' })`)
        await sleep(300)
      }
      await sleep(1400)
      const metrics = await evaluate(cdp, `({
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
        theme: document.documentElement.dataset.theme,
        redButtons: [...document.querySelectorAll('.btn')].filter(b =>
          getComputedStyle(b).backgroundColor === 'rgb(214, 35, 42)').length,
        innerWidth: window.innerWidth,
        layout: (() => {
          const rect = (sel) => {
            const el = document.querySelector(sel)
            if (!el) return null
            const r = el.getBoundingClientRect(), cs = getComputedStyle(el)
            return { left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width), pad: cs.paddingInline, margin: cs.marginInline }
          }
          return { main: rect('.main'), page: rect('.route-surface > .page'), spy: rect('.spy') }
        })(),
        offenders: [...document.querySelectorAll('body *')]
          .filter(el => el.getBoundingClientRect().right > window.innerWidth + 1)
          .slice(0, 4)
          .map(el => {
            const r = el.getBoundingClientRect()
            return { sel: el.tagName.toLowerCase() + '.' + [...el.classList].slice(0, 2).join('.'), left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width) }
          })
      })`)
      const capture = await cdp.send('Page.captureScreenshot', { format: 'png', fromSurface: true })
      const file = join(OUT, `${shot.name}${narrow ? '-narrow' : ''}-${theme}.png`)
      await writeFile(file, Buffer.from(capture.data, 'base64'))
      // 窄屏断言（F-07）：页面级横向溢出按 390px 硬线算；
      // 桌面模式沿用原口径（scrollWidth 超过 clientWidth 即溢出）。
      const overflow = narrow
        ? metrics.scrollWidth > 390
        : metrics.scrollWidth > metrics.clientWidth + 1
      report.push({ view: shot.name, theme, file: file.replace(ROOT + '\\', '').replaceAll('\\', '/'), overflow, ...metrics })
      if (overflow) console.log('    layout', JSON.stringify(metrics.layout), 'inner', metrics.innerWidth, 'client', metrics.clientWidth)
      console.log(`  ${shot.name}-${theme}.png  overflow=${overflow}  theme=${metrics.theme}  redButtons=${metrics.redButtons}${overflow ? '  offenders=' + JSON.stringify(metrics.offenders) : ''}`)
    }
  }

  // 窄屏模式同样跑键盘行为断言（M-05）：verifyBehaviour(narrow=true) 里
  // `[` 断言改为状态断言，另有 j/k 与 / 过滤两条窄屏特有断言。
  // 本机无浏览器时跑不到这里；须 Windows 机实跑 capture-uiux.mjs --narrow。
  console.log(narrow ? 'Checking keyboard behaviour (narrow)…' : 'Checking keyboard behaviour…')
  const behaviour = await verifyBehaviour(cdp, origin, taskId, taskBId, narrow)
  await writeFile(join(OUT, 'capture-report.json'), JSON.stringify({ screenshots: report, behaviour, narrow }, null, 2))
  if (report.some((entry) => entry.overflow)) {
    throw new Error('horizontal overflow detected: ' + report.filter((e) => e.overflow).map((e) => `${e.view}-${e.theme}`).join(', '))
  }
  console.log('Screenshots written to', OUT.replace(ROOT + '\\', ''))
}

main().catch((error) => {
  console.error(error.message)
  process.exitCode = 1
}).finally(async () => {
  for (const child of children.reverse()) await stopTree(child)
})
