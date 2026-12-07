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
const packets = Number(argValue('--packets', 50200))
const sip = Number(argValue('--sip', 5000))
// 仅用于演示“超限即失败”：默认按视口自动计算，CI 不传该参数。
const rowsCap = Math.max(0, Number(argValue('--rows-cap', 0)) || 0)
const pythonArg = argValue('--python',
  existsSync(join(ROOT, 'backend', '.venv', 'Scripts', 'python.exe'))
    ? 'backend/.venv/Scripts/python.exe' : 'python')
// 带路径分隔符的按仓库相对路径解析；裸命令（CI 的 `python`）交给 PATH。
const PYTHON = /[\\/]/.test(pythonArg) ? resolve(ROOT, pythonArg) : pythonArg
// Windows 开发机用 Edge；GitHub Actions 的 ubuntu 镜像自带 Chrome。
const EDGE = [process.env.EDGE_PATH,
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable',
  '/opt/google/chrome/google-chrome', '/usr/bin/chromium',
  '/usr/bin/chromium-browser']
  .filter(Boolean).find(existsSync)
const children = []
// 浏览器/页面 CDP 套接字必须显式关闭，否则 Node 事件循环不退出。
const sockets = []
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
  if (!EDGE) throw new Error('Edge/Chrome not found; set EDGE_PATH')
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
      ALLOWED_HOSTS: '127.0.0.1,localhost', KEEP_TASKS: '50',
      // 基准夹具的 created_at 写死在 2026-11-29，服务启动时的 auto_purge
      // 会按默认 KEEP_DAYS=7 把它的报文索引清掉，导致量测不到行而失败。
      // 种子脚本自己也设了 KEEP_DAYS=0，这里给后端同样关掉保留天数，
      // 让基准只测渲染性能，不受保留策略影响。
      KEEP_DAYS: '0' }
  })
  await waitFor(`http://127.0.0.1:${API_PORT}/api/v1/health`, 'backend')
  run(npm, { args: ['run', 'preview', '--', '--host', '127.0.0.1',
    '--port', String(PREVIEW_PORT), '--strictPort'], cwd: FRONTEND })
  await waitFor(`http://127.0.0.1:${PREVIEW_PORT}/`, 'preview')

  const profile = await mkdtemp(join(tmpdir(), 'gba-bench-'))
  run(EDGE, { args: ['--headless=new', `--remote-debugging-port=${CDP_PORT}`,
    '--remote-allow-origins=*', `--user-data-dir=${profile}`, '--no-first-run',
    '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
    '--force-device-scale-factor=1', 'about:blank'] })
  await waitFor(`http://127.0.0.1:${CDP_PORT}/json/version`, 'edge')
  const version = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/version`)).json()
  const browser = new WebSocket(version.webSocketDebuggerUrl)
  sockets.push(browser)
  await new Promise((ok, bad) => { browser.addEventListener('open', ok, { once: true }); browser.addEventListener('error', bad, { once: true }) })
  const target = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: 'PUT' })).json()
  const ws = new WebSocket(target.webSocketDebuggerUrl)
  sockets.push(ws)
  await new Promise((ok, bad) => { ws.addEventListener('open', ok, { once: true }); ws.addEventListener('error', bad, { once: true }) })
  const cdp = new Cdp(ws)
  await cdp.send('Page.enable'); await cdp.send('Runtime.enable')
  await cdp.send('Emulation.setDeviceMetricsOverride',
    { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
  const origin = `http://127.0.0.1:${PREVIEW_PORT}`
  await navigate(cdp, origin + '/')
  await evaluate(cdp, "localStorage.setItem('currentTaskId','1'); true")

  const report = { env: { packets, sip, viewport: '1440x900', edge: version.Browser }, packet: {}, sip: {} }
  const failures = []
  const fail = (message) => { failures.push(message); console.error('DOM LIMIT FAILED:', message) }

  const packetWindowStats = () => evaluate(cdp, `(() => {
    const pane = document.querySelector('.pane-list .pane-body');
    const rows = document.querySelectorAll('.pkt-tbl tbody tr[data-packet-id]').length;
    const viewport = pane?.clientHeight || 300;
    return {
      rows, viewport, scrollTop: Math.round(pane?.scrollTop || 0),
      // 可视行数向上取整后再加 1（上下可能各露出部分行），加两侧 overscan 10。
      maxRows: ${rowsCap || 'Math.ceil(viewport / 36) + 21'},
      allNodes: document.querySelectorAll('*').length
    };
  })()`)

  console.log('Measuring packet list at top / middle / bottom…')
  await navigate(cdp, origin + '/packets?task=1')
  await waitForSelector(cdp, '.pkt-tbl tbody tr[data-packet-id]', 120000)
  await sleep(500)
  await evaluate(cdp, "document.querySelector('.pane-list .pane-body').scrollTop = 0; true")
  await sleep(350)
  report.packet.domTop = await packetWindowStats()
  await evaluate(cdp, `(() => { const p = document.querySelector('.pane-list .pane-body');
    p.scrollTop = (p.scrollHeight - p.clientHeight) / 2; return p.scrollTop })()`)
  await sleep(350)
  report.packet.domMiddle = await packetWindowStats()
  await evaluate(cdp, `(() => { const p = document.querySelector('.pane-list .pane-body');
    p.scrollTop = p.scrollHeight; return p.scrollTop })()`)
  await sleep(350)
  report.packet.domBottom = await packetWindowStats()
  report.packet.dom = report.packet.domTop
  for (const [label, stats] of Object.entries({
    top: report.packet.domTop, middle: report.packet.domMiddle,
    bottom: report.packet.domBottom
  })) {
    if (stats.rows > stats.maxRows) {
      fail(`packet table ${label} rendered ${stats.rows} rows > ${stats.maxRows} ` +
        `(viewport ${stats.viewport}px + overscan)`)
    }
  }
  report.packet.fps = await measureFps(cdp, '.pane-list .pane-body', 2000)
  await navigate(cdp, origin + '/packets?task=1&number=50100')
  await waitForSelector(cdp, '.pkt-tbl tbody tr.active', 120000)
  await sleep(600)
  const deepTarget = await evaluate(cdp, `(() => {
    const row = document.querySelector('.pkt-tbl tbody tr.active');
    return row?.cells?.[0]?.textContent.trim() || null;
  })()`)
  report.packet.deepLink = await evaluate(cdp, `(() => {
    const row = document.querySelector('.pkt-tbl tbody tr.active');
    const pane = document.querySelector('.pane-list .pane-body');
    const rect = row?.getBoundingClientRect();
    const view = pane?.getBoundingClientRect();
    return {
      packetNumber: row?.cells?.[0]?.textContent.trim() || null,
      packetId: row?.getAttribute('data-packet-id') || null,
      linked: document.querySelector('.pane-head .badge')?.textContent.trim() || null,
      scrollTop: Math.round(pane?.scrollTop || 0),
      rows: document.querySelectorAll('.pkt-tbl tbody tr[data-packet-id]').length,
      visible: Boolean(rect && view && rect.top >= view.top && rect.bottom <= view.bottom)
    };
  })()`)
  report.packet.crossPageStep = await evaluate(cdp, `(async () => {
    const read = () => {
      const row = document.querySelector('.pkt-tbl tbody tr.active');
      const pane = document.querySelector('.pane-list .pane-body');
      const rect = row?.getBoundingClientRect();
      const view = pane?.getBoundingClientRect();
      return {
        packetNumber: row?.cells?.[0]?.textContent.trim() || null,
        visible: Boolean(rect && view && rect.top >= view.top && rect.bottom <= view.bottom)
      };
    };
    const initial = read();
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'j', bubbles: true }));
    await new Promise(r => setTimeout(r, 500));
    const next = read();
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', bubbles: true }));
    await new Promise(r => setTimeout(r, 500));
    const back = read();
    return { initial, next, back };
  })()`)
  if (report.packet.deepLink.packetNumber !== '50100') {
    fail(`deep link opened #${report.packet.deepLink.packetNumber}, expected #50100`)
  }
  if (!report.packet.deepLink.visible) fail('deep link target is not inside the viewport')
  if (report.packet.deepLink.linked) {
    fail('cross-page deep link still prepends a linked row instead of loading its page')
  }
  if (report.packet.crossPageStep.next.packetNumber !== '50101') {
    fail(`J after cross-page link selected #${report.packet.crossPageStep.next.packetNumber}, expected #50101`)
  }
  if (!report.packet.crossPageStep.next.visible) fail('J target is not inside the viewport')
  if (report.packet.crossPageStep.back.packetNumber !== '50100') {
    fail(`K after cross-page link selected #${report.packet.crossPageStep.back.packetNumber}, expected #50100`)
  }
  console.log('  deep link', report.packet.deepLink, 'step', report.packet.crossPageStep)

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
  // 等热区真正渲染出来再测，避免把“还没画完”当成 0 个热区静默通过。
  await waitForSelector(cdp, '.ladder-svg .hit', 120000)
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
  if (report.sip.dom.hits > 120) {
    fail(`SIP ladder rendered ${report.sip.dom.hits} hit nodes > 120`)
  }
  if (report.sip.pageSwitch && report.sip.pageSwitch.hits > 120) {
    fail(`SIP ladder page 2 rendered ${report.sip.pageSwitch.hits} hit nodes > 120`)
  }
  console.log('  hits', report.sip.dom.hits, 'svgNodes', report.sip.dom.svgNodes,
    'fps', report.sip.fps?.fps)

  console.log('Checking media curve click…')
  await navigate(cdp, origin + '/media?task=1')
  await waitForSelector(cdp, '#c-bitrate canvas', 120000)
  await sleep(600)

  const probeCurve = (canvasId, ratio, offsetPx = 0) => evaluate(cdp, `(() => {
    const el = document.getElementById(${JSON.stringify(canvasId)});
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const xCss = rect.left + 52 + (rect.width - 90) * ${ratio} + ${offsetPx};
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
  const clickPoint = async (point) => {
    if (!point) return ''
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: point.x, y: point.y })
    await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: point.x, y: point.y, button: 'left', clickCount: 1 })
    await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: point.x, y: point.y, button: 'left', clickCount: 1 })
    await sleep(500)
    return evaluate(cdp, "document.querySelector('.link-hint')?.textContent.trim() || ''")
  }
  const selectMetric = async (label) => {
    await evaluate(cdp, `(() => {
      const tab = [...document.querySelectorAll('.trend-panel button')]
        .find(b => b.textContent.trim() === ${JSON.stringify(label)});
      tab?.click(); return Boolean(tab);
    })()`)
    await sleep(500)
  }

  report.mediaClick = {}
  for (const [metric, label] of [['bitrate', '码率'], ['jitter', '抖动']]) {
    if (metric === 'jitter') await selectMetric(label)
    await waitForSelector(cdp, `#c-${metric} canvas`, 120000)
    await sleep(400)
    const point = await probeCurve(`c-${metric}`, 0.5)
    const status = await clickPoint(point)
    // 再点在相邻采样之间（同一折线向右偏移几像素），验证折线事件也能吸附。
    const between = await probeCurve(`c-${metric}`, 0.5, 5)
    const betweenStatus = await clickPoint(between)
    report.mediaClick[metric] = { point, status, between, betweenStatus }
    if (!status.includes('曲线')) {
      fail(`${label}曲线采样点点击没有联动反馈（status=${status || '空'}）`)
    }
    if (!betweenStatus.includes('曲线')) {
      fail(`${label}曲线两采样点之间点击没有联动反馈（status=${betweenStatus || '空'}）`)
    }
  }
  console.log('  media click', report.mediaClick)

  report.failures = failures
  await writeFile(OUT, JSON.stringify(report, null, 2))
  console.log('Benchmark written to', OUT.replace(ROOT + '\\', ''))
  // 显式关闭 CDP 套接字：否则浏览器/页面 WebSocket 会一直占着事件循环，
  // 脚本在输出完成后仍不退出（CI 上表现为作业挂起到超时）。
  for (const socket of sockets) {
    try { socket.close() } catch { /* already closed */ }
  }
  if (failures.length) {
    console.error(`DOM budget failed (${failures.length}):`)
    for (const message of failures) console.error(' -', message)
    process.exitCode = 1
  }
}

main().catch(error => { console.error(error.message); process.exitCode = 1 })
  .finally(async () => {
    for (const socket of sockets) {
      try { socket.close() } catch { /* already closed */ }
    }
    for (const child of children.reverse()) await stopTree(child)
  })