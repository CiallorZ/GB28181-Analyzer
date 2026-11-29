#!/usr/bin/env node
/**
 * 大报文表 / 长 SIP 时序基准。
 *
 * 启动隔离后端（默认 50,000 条报文索引 + 5,000 条 SIP 消息）和生产构建，
 * 用无依赖 Edge CDP 测量：
 *   - 报文表实际渲染的 <tr> 数与整棵 DOM 节点数；
 *   - 2 秒程序化滚动期间的 requestAnimationFrame 帧率；
 *   - SipLadder 当前页渲染的 hit 节点数与 DOM 节点数。
 *
 * 本机没有 GPU 或 headless 合成器被节流时，FPS 只作参考；DOM 节点数和
 * 单次滚动窗口大小是确定性的替代证据。
 *
 * Usage:
 *   node scripts/bench-ui.mjs --python backend/.venv/Scripts/python.exe
 *   node scripts/bench-ui.mjs --skip-build --packets 50000 --sip 5000
 */
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const FRONTEND = join(ROOT, 'frontend')
const OUT = join(ROOT, 'build', 'bench-report.json')
const DATA_DIR = join(ROOT, 'build', 'ui-bench')
const API_PORT = 8788
const PREVIEW_PORT = 4173
const CDP_PORT = 9334

const args = process.argv.slice(2)
const skipBuild = args.includes('--skip-build')
const argValue = (name, fallback) => {
  const i = args.indexOf(name)
  return i >= 0 && args[i + 1] && !args[i + 1].startsWith('--') ? args[i + 1] : fallback
}
const packets = Number(argValue('--packets', 50000))
const sip = Number(argValue('--sip', 5000))
const PYTHON = resolve(ROOT, argValue('--python',
  existsSync(join(ROOT, 'backend', '.venv', 'Scripts', 'python.exe'))
    ? 'backend/.venv/Scripts/python.exe' : 'python'))
const EDGE = [process.env.EDGE_PATH,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe']
  .filter(Boolean).find(existsSync)
const children = []
const sleep = (ms) => new Promise(r => setTimeout(r, ms))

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

async function waitFor(url, label, timeout = 120000) {
  const end = Date.now() + timeout
  while (Date.now() < end) {
    try { if ((await fetch(url)).ok) return } catch { /* retry */ }
    await sleep(250)
  }
  throw new Error(`${label} not ready: ${url}`)
}

async function stopTree(child) {
  if (!child || child.killed) return
  if (process.platform === 'win32') {
    await new Promise(done => {
      const killer = spawn('taskkill', ['/pid', String(child.pid), '/T', '/F'],
        { stdio: 'ignore', windowsHide: true })
      killer.on('exit', done); killer.on('error', done)
    })
    return
  }
  child.kill('SIGTERM')
}

class Cdp {
  constructor(ws) {
    this.ws = ws; this.id = 1; this.pending = new Map(); this.events = new Map()
    ws.addEventListener('message', event => {
      const data = JSON.parse(event.data)
      if (data.id && this.pending.has(data.id)) {
        const { resolve: done, reject } = this.pending.get(data.id)
        this.pending.delete(data.id)
        data.error ? reject(new Error(data.error.message)) : done(data.result)
        return
      }
      if (data.method) (this.events.get(data.method) || []).splice(0)
        .forEach(resolve => resolve(data.params))
    })
  }
  send(method, params = {}) {
    const id = this.id++
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.ws.send(JSON.stringify({ id, method, params }))
    })
  }
  waitEvent(method, timeout = 20000) {
    return new Promise((resolve, reject) => {
      const queue = this.events.get(method) || []
      queue.push(resolve); this.events.set(method, queue)
      setTimeout(() => reject(new Error(`timeout ${method}`)), timeout)
    })
  }
}

async function evaluate(cdp, expression) {
  const result = await cdp.send('Runtime.evaluate',
    { expression, returnByValue: true, awaitPromise: true })
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description
      || result.exceptionDetails.text)
  }
  return result.result?.value
}

async function navigate(cdp, url) {
  const loaded = cdp.waitEvent('Page.loadEventFired')
  await cdp.send('Page.navigate', { url })
  await loaded
}

async function waitForSelector(cdp, selector, timeout = 90000) {
  const end = Date.now() + timeout
  while (Date.now() < end) {
    if (await evaluate(cdp, `Boolean(document.querySelector(${JSON.stringify(selector)}))`)) return
    await sleep(250)
  }
  throw new Error(`selector not found: ${selector}`)
}

async function measureFps(cdp, selector, duration = 2000) {
  return evaluate(cdp, `(async () => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return null;
    const max = Math.max(0, el.scrollHeight - el.clientHeight);
    const start = performance.now();
    let frames = 0;
    let maxFrameGap = 0;
    let last = start;
    await new Promise(resolve => {
      function tick(now) {
        frames += 1;
        maxFrameGap = Math.max(maxFrameGap, now - last); last = now;
        const p = (now - start) / ${duration};
        el.scrollTop = max * Math.min(1, p);
        if (p < 1) requestAnimationFrame(tick); else resolve();
      }
      requestAnimationFrame(tick);
    });
    const elapsed = performance.now() - start;
    return { frames, elapsed: Math.round(elapsed), fps: +(frames / (elapsed / 1000)).toFixed(1),
             maxFrameGap: Math.round(maxFrameGap), scrollHeight: el.scrollHeight };
  })()`)
}

async function main() {
  if (!EDGE) throw new Error('Microsoft Edge not found; set EDGE_PATH')
  await mkdir(join(ROOT, 'build'), { recursive: true })
  await rm(DATA_DIR, { recursive: true, force: true })
  const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm'
  if (!skipBuild) {
    console.log('Building frontend…')
    await new Promise((resolve, reject) => {
      const child = run(npm, { args: ['run', 'build'], cwd: FRONTEND, stdio: 'inherit' })
      child.on('exit', code => code === 0 ? resolve() : reject(new Error(`build ${code}`)))
    })
  }

  console.log(`Seeding ${packets} packets / ${sip} SIP messages…`)
  await new Promise((resolve, reject) => {
    const child = run(PYTHON, {
      args: [join(ROOT, 'scripts', 'ui-demo-seed.py'), '--data-dir', DATA_DIR,
        '--packets', String(packets), '--sip', String(sip)],
      cwd: ROOT, stdio: 'inherit'
    })
    child.on('exit', code => code === 0 ? resolve() : reject(new Error(`seed ${code}`)))
  })

  run(PYTHON, {
    args: ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(API_PORT)],
    cwd: join(ROOT, 'backend'),
    env: { ...process.env, DATA_DIR,
      DATABASE_URL: 'sqlite:///' + join(DATA_DIR, 'ui-demo.db').replaceAll('\\', '/'),
      ALLOWED_HOSTS: '127.0.0.1,localhost', KEEP_TASKS: '50' }
  })
  await waitFor(`http://127.0.0.1:${API_PORT}/api/v1/health`, 'backend')
  run(npm, { args: ['run', 'preview', '--', '--host', '127.0.0.1',
    '--port', String(PREVIEW_PORT), '--strictPort'], cwd: FRONTEND })
  await waitFor(`http://127.0.0.1:${PREVIEW_PORT}/`, 'preview')

  const profile = await mkdtemp(join(tmpdir(), 'gba-bench-'))
  run(EDGE, { args: ['--headless=new', `--remote-debugging-port=${CDP_PORT}`,
    '--remote-allow-origins=*', `--user-data-dir=${profile}`, '--no-first-run',
    '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=1', 'about:blank'] })
  await waitFor(`http://127.0.0.1:${CDP_PORT}/json/version`, 'edge')
  const version = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json()
  const browser = new WebSocket(version.webSocketDebuggerUrl)
  await new Promise((ok, bad) => { browser.addEventListener('open', ok, { once: true }); browser.addEventListener('error', bad, { once: true }) })
  const target = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: 'PUT' })).json()
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((ok, bad) => { ws.addEventListener('open', ok, { once: true }); ws.addEventListener('error', bad, { once: true }) })
  const cdp = new Cdp(ws)
  await cdp.send('Page.enable'); await cdp.send('Runtime.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride',
    { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
  const origin = `http://127.0.0.1:${PREVIEW_PORT}`
  await navigate(cdp, origin + '/')
  await evaluate(cdp, "localStorage.setItem('currentTaskId','1'); true")

  const report = { env: { packets, sip, viewport: '1440x900', edge: version.Browser }, packet: {}, sip: {} }

  console.log('Measuring packet list…')
  await navigate(cdp, origin + '/packets?task=1')
  await waitForSelector(cdp, '.pkt-tbl tbody tr[data-packet-id]', 120000)
  await sleep(500)
  report.packet.dom = await evaluate(cdp, `({
    rows: document.querySelectorAll('.pkt-tbl tbody tr[data-packet-id]').length,
    allNodes: document.querySelectorAll('*').length,
    tableNodes: document.querySelectorAll('.pkt-tbl *').length,
    ariaRowCount: document.querySelector('.pkt-tbl')?.getAttribute('aria-rowcount')
  })`)
  report.packet.fps = await measureFps(cdp, '.pane-list .pane-body', 2000)
  await navigate(cdp, origin + '/packets?task=1&number=49900')
  await waitForSelector(cdp, '.pkt-tbl tbody tr.active', 120000)
  await sleep(400)
  report.packet.deepLink = await evaluate(cdp, `(() => {
    const row = document.querySelector('.pkt-tbl tbody tr.active');
    const pane = document.querySelector('.pane-list .pane-body');
    const rect = row?.getBoundingClientRect();
    const view = pane?.getBoundingClientRect();
    return {
      packetId: row?.getAttribute('data-packet-id') || null,
      linked: document.querySelector('.pane-head .badge')?.textContent.trim() || null,
      scrollTop: Math.round(pane?.scrollTop || 0),
      visible: Boolean(rect && view && rect.top >= view.top && rect.bottom <= view.bottom)
    };
  })()`)
  console.log('  deep link', report.packet.deepLink)

  await navigate(cdp, origin + '/packets?task=1')
  await waitForSelector(cdp, '.pkt-tbl tbody tr[data-packet-id]', 120000)
  await sleep(300)
  report.packet.keyboard = await evaluate(cdp, `(async () => {
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'j', bubbles: true }));
    await new Promise(r => setTimeout(r, 400));
    const active = document.querySelector('.pkt-tbl tbody tr.active');
    return { active: active?.getAttribute('data-packet-id') || null,
             scrollTop: Math.round(document.querySelector('.pane-list .pane-body')?.scrollTop || 0),
             rows: document.querySelectorAll('.pkt-tbl tbody tr[data-packet-id]').length };
  })()`)
  console.log('  rows', report.packet.dom.rows, 'nodes', report.packet.dom.allNodes,
    'fps', report.packet.fps?.fps, 'keyboard', report.packet.keyboard)

  console.log('Measuring SIP ladder…')
  await navigate(cdp, origin + '/sip?task=1')
  await waitForSelector(cdp, '.ladder-svg', 120000)
  await sleep(500)
  report.sip.dom = await evaluate(cdp, `({
    hits: document.querySelectorAll('.ladder-svg .hit').length,
    svgNodes: document.querySelectorAll('.ladder-svg *').length,
    allNodes: document.querySelectorAll('*').length,
    pager: document.querySelector('.ladder-pager .lt-hint')?.textContent.trim()
  })`)
  report.sip.fps = await measureFps(cdp, '.ladder-scroll', 2000)
  report.sip.pageSwitch = await evaluate(cdp, `(async () => {
    const next = [...document.querySelectorAll('.ladder-pager button')].find(b => b.textContent.includes('下一页'));
    if (!next) return null;
    const t0 = performance.now();
    next.click();
    await new Promise(r => setTimeout(r, 300));
    return { elapsed: Math.round(performance.now() - t0),
             hits: document.querySelectorAll('.ladder-svg .hit').length };
  })()`)
  console.log('  hits', report.sip.dom.hits, 'svgNodes', report.sip.dom.svgNodes,
    'fps', report.sip.fps?.fps)

  console.log('Checking media curve click…')
  await navigate(cdp, origin + '/media?task=1')
  await waitForSelector(cdp, '#c-bitrate canvas', 120000)
  await sleep(600)
  const point = await evaluate(cdp, `(() => {
    const el = document.getElementById('c-bitrate');
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const xCss = rect.left + 52 + (rect.width - 90) * 0.5;
    for (const canvas of el.querySelectorAll('canvas')) {
      const ctx = canvas.getContext('2d');
      if (!ctx) continue;
      const cRect = canvas.getBoundingClientRect();
      const dpr = canvas.width / Math.max(1, cRect.width);
      const px = Math.round((xCss - cRect.left) * dpr);
      const y0 = Math.round(26 * dpr);
      const y1 = Math.round((cRect.height - 26) * dpr);
      let data;
      try { data = ctx.getImageData(px, y0, 1, Math.max(1, y1 - y0)).data } catch { continue }
      for (let i = 3; i < data.length; i += 4) {
        const r = data[i - 3], g = data[i - 2], b = data[i - 1], a = data[i];
        // 蓝色折线（#2563eb 或深色 #60a5fa）像素。
        if (a > 80 && b > 120 && b > r + 25 && b > g + 8) {
          return { x: xCss, y: cRect.top + (y0 + i / 4) / dpr };
        }
      }
    }
    return null;
  })()`)
  report.mediaClick = { point, status: null }
  if (point) {
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: point.x, y: point.y })
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: point.x, y: point.y, button: 'left', clickCount: 1 })
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: point.x, y: point.y, button: 'left', clickCount: 1 })
    await sleep(500)
    report.mediaClick.status = await evaluate(cdp,
      "document.querySelector('.link-hint')?.textContent.trim() || ''")
  }
  console.log('  media click', report.mediaClick)

  await writeFile(OUT, JSON.stringify(report, null, 2))
  console.log('Benchmark written to', OUT.replace(ROOT + '\\', ''))
}

main().catch(error => { console.error(error.message); process.exitCode = 1 })
  .finally(async () => { for (const child of children.reverse()) await stopTree(child) })