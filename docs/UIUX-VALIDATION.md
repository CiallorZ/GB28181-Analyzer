# 中国铁塔风格 UI/UX 改造与验收

## 实施记录

| 阶段 | 改动与验证 |
| --- | --- |
| 0 | 审计当前分支的工作台、任务、证据路由、分析服务和 Tauri 打包流程。变更前前端 lint、58 项测试、构建和体积预算通过。后端初始环境 325 项通过，7 项因平台或工具缺少跳过。 |
| 1 | `frontend/src/styles/tokens.css` 定义品牌、双主题、间距和图表主系列。共享表格及焦点样式位于 `desktop-workspace.css`。普通业务样式通过 CSS 变量跟随根节点的 `data-theme`。铁塔线稿为本地 SVG。 |
| 2 | `App.vue` 提供 48 px 标题栏、216/56 px 导航和 28 px 真实状态栏。主题支持跟随系统、浅色和深色，和折叠偏好分别在本地持久化。详细页面共用当前任务上下文。 |
| 3 | 全部既有页面使用工作站框架。工作台、历史任务、分析结论、SIP、会话详情、媒体、报文、对比及详情、会诊和设置均有实际运行截图。 |
| 4 | 媒体页按真实流选择预览。SIP 会话栏宽度和报文列表高度可拖拽或用方向键调整，协议树和 HEX 分侧滚动。对照双主题实图检查留白、焦点、视频、表头和消息详情。 |
| 5 | 前端 lint、Vitest、Vite 构建和体积预算通过。后端与实际 TShark、FFmpeg、FFprobe 联合运行。Windows 原生发行包验证情况见下文。 |

## 运行截图与功能迁移

1440×900，Windows 上的 Edge。使用仓库的 UDP、TCP RFC4571 验收抓包及 SRS 公开点播抓包。视频封面来自公开抓包重建结果。AI 截图显示真实的未配置状态。 [SRS 抓包文档](https://ossrs.io/lts/zh-cn/docs/v6/doc/gb28181)

| 页面 | 浅色 | 深色 | 检查项 |
| --- | --- | --- | --- |
| 工作台 | [截图](screenshots/uiux/workbench-light.png) | [截图](screenshots/uiux/workbench-dark.png) | 导入、流程演示、最近任务 |
| 历史任务 | [截图](screenshots/uiux/tasks-light.png) | [截图](screenshots/uiux/tasks-dark.png) | 读取真实任务列表 |
| 任务总览 | [截图](screenshots/uiux/results-light.png) | [截图](screenshots/uiux/results-dark.png) | 真实会话、趋势、诊断与重建封面 |
| 分析结论 | [截图](screenshots/uiux/diagnostics-light.png) | [截图](screenshots/uiux/diagnostics-dark.png) | 任务指标、规则命中与证据入口 |
| SIP 信令 | [截图](screenshots/uiux/sip-light.png) | [截图](screenshots/uiux/sip-dark.png) | 选择时序消息并显示详情 |
| 会话详情 | [截图](screenshots/uiux/session-light.png) | [截图](screenshots/uiux/session-dark.png) | 信令与媒体状态、SDP、关联流 |
| 媒体分析 | [截图](screenshots/uiux/media-light.png) | [截图](screenshots/uiux/media-dark.png) | 流趋势与实际重建视频播放 |
| 原始报文 | [截图](screenshots/uiux/packets-light.png) | [截图](screenshots/uiux/packets-dark.png) | 指定编号定位、协议树与真实 HEX |
| 双包对比 | [截图](screenshots/uiux/compare-light.png) | [截图](screenshots/uiux/compare-dark.png) | 选择已完成任务与读取历史 |
| 双包对比详情 | [截图](screenshots/uiux/comparison-light.png) | [截图](screenshots/uiux/comparison-dark.png) | 快照读取、Markdown 和 JSON 导出 |
| AI 专家会诊 | [截图](screenshots/uiux/ai-light.png) | [截图](screenshots/uiux/ai-dark.png) | 未配置密钥提示和本地面板 |
| 系统设置 | [截图](screenshots/uiux/settings-light.png) | [截图](screenshots/uiux/settings-dark.png) | 分类导航与外观持久化 |

## 运行验证

- `npm run lint`、`npm test`（58 项）、`npm run build`、`npm run budget` 均通过。首屏同步 JS 的 gzip 体积从 102.8 KB 增至 104.2 KB，预算为 110 KB。
- `.venv/Scripts/python.exe -m pytest backend/tests -q` 在 TShark 4.6.10、FFmpeg 和 FFprobe 可用时为 333 项通过、1 项跳过。跳过项检查 POSIX 权限位。另有 FastAPI/Starlette 弃用警告。
- `scripts/verify-public-playback.py` 使用 SHA-256 校验后的 SRS PCAPNG，以完整和缩短的观察窗口分析并创建快照。精确对齐的同一 RTP 流分别得到 1669 和 811 个包，两份视频都经 FFprobe 确认是 640×480 H.264，Markdown 和 JSON 报告导出通过。
- 浏览器阻断非回环网络请求后，成功访问本地生产构建、创建分析和对比任务、打开报告、读取报文协议树与 HEX、播放重建视频。播放期间切换主题后同一个视频元素继续存在，重载后恢复主题。24 张截图采集过程中未记录浏览器页面异常。
- 工作台、SIP 和报文页在 1280×720、1366×768、1920×1080、2560×1440、960×600 检查了页面横向溢出。工作台、报文和媒体页通过浏览器设备像素比 1.25 与 1.5 的模拟检查。
- 一次本地验收的完整分析耗时约为 UDP 126 帧 1.80 秒、TCP 43 帧 1.75 秒、SRS 3212 帧 2.98 秒，包含 API 轮询粒度。没有同条件的端到端历史耗时或整进程峰值内存。另用重复拼接公开抓包得到的 102,784 帧压力样本测试，分析耗时 22.76 秒，报文表首次出行 386 ms，翻页 90 ms，第 100,000 帧跨页定位 230 ms。常规页保留 200 行 DOM，跨页选择可额外显示一行已定位报文。

## 后端决策

保留 FastAPI、SQLite 和 Tauri 的部署边界，在现有分析服务内优化热路径。Native Shell v0.7.1 提供桌面渲染和打包，Windows WebView2 能承载 Vue，但更换桌面壳无法减少抓包解析和数据库写入成本。完整 Rust 重写需要逐项复核 SIP、SDP、RTP、RTCP、视频和诊断语义。现阶段选择以批量写入降低实际开销。 [Native Shell 架构](https://nsh.dev/zh-CN/docs/architecture) · [Windows 支持](https://nsh.dev/zh-CN/docs/windows)

- `backend/app/services/analyzer.py` 使用 SQLAlchemy 2 批量映射写入。提交批次和取消检查保持原有行为。以仓库示例解析出的字段重复构造 100,000 行、每 2,000 行提交，SQLite 文件库对照实测如下。

  | 路径 | 3 次耗时 | 中位数 | Python 分配峰值 |
  | --- | --- | --- | --- |
  | 构造 ORM 对象再写入 | 4.294 / 4.184 / 4.186 秒 | 4.186 秒 | 5,761,197 字节 |
  | 批量映射写入 | 2.516 / 2.648 / 3.588 秒 | 2.648 秒 | 4,872,664 字节 |

  分配峰值来自独立的 `tracemalloc` 测量。该基准只测索引写入。TShark 4.6.10 导出的重复字段问题也已修复，UDP 验收抓包返回两个 IP 且第一帧源地址可定位。

- `backend/app/api/sessions.py` 为现有媒体质量接口补充重建状态、编码和 RTCP 字段，视频仍由已有下载接口提供。
- `scripts/verify-public-playback.py` 在清理临时目录前关闭日志句柄，修复 Windows 上验收脚本退出时的文件占用。

## 本地 Windows 制品

浏览器便携包通过 `scripts/build-windows.ps1 -Python .venv/Scripts/python.exe -BrowserOnly` 构建。归档和 SHA-256 文件位于 `build/windows`。解压后双击 `Start-Analyzer.cmd`。`scripts/smoke-windows.py` 校验了归档摘要、启动器、隔离数据目录、同目录单实例、离线资源、示例分析、协议字段偏移和报告下载。另在解包后的实际界面验证了导入、主题恢复和 HEX 高亮。

原生桌面便携包以锁定的 Rust 依赖构建。对实际归档执行 `scripts/smoke-windows.py <ZIP> --analyze-sample` 并通过。冒烟覆盖校验、隔离数据目录、示例分析、原生 WebView2 窗口出现、正常关闭与引擎端口回收。程序内部版本号仍为 1.3.0，本地 ZIP 是当前工作区的候选包。

## DeepSeek 产品走查

| 用户需要 | 本轮实现 |
| --- | --- |
| 看完本地结论后，知道 AI 可以帮忙检查什么 | 任务总览加入综合研判、检查信令、检查媒体与现场排障。SIP、媒体和分析结论页直接打开对应视角。 |
| 发送前知道会发什么、发给谁 | 确认页展示任务摘要、脱敏范围、接收服务主机和当前视角。浏览器测试确认预览期间未发送分析请求。 |
| 等待、失败和重新分析时知道如何继续 | 请求发出后立即进入报告阶段。可以停止接收流式报告。失败反馈保留在会诊流程中，重新分析会再打开摘要确认。 |
| 从 AI 报告回到实际证据 | 提示词要求引用摘要已有证据、标明已观察和待核实、给出检查端和预期观测。媒体摘要补充实际可用的 RTCP、编码及重建状态。 |

[深色任务总览](screenshots/uiux/results-ai-dark.png) · [浅色任务总览](screenshots/uiux/results-ai-light.png) · [深色分析结论](screenshots/uiux/diagnostics-ai-dark.png) · [浅色分析结论](screenshots/uiux/diagnostics-ai-light.png)

信令、媒体、诊断和任务总览均做了 1440×900 双主题走查。浏览器以实际任务和本地脱敏摘要运行，模型响应以受控 SSE 测试数据验证。真实 DeepSeek 联网及报告效果仍待现场验证。前端测试 60 项通过，首屏同步 JS 104.5 KB。更新后的原生 ZIP 已通过解包、示例抓包、报告下载和窗口退出冒烟。

## 终版候选检查

- Windows 工作区普通按钮使用 8 px 圆角，面板使用 10 px，品牌区使用 14 px。按钮、导航、路由、任务进度和会诊抽屉共用交互动效时长。Edge 实测浅色、深色、键盘焦点、减少动态效果及 960 px 窗口布局。
- 实际子进程先输出 256 KiB stderr，再分别正常输出和非零退出。读取可完成，失败尾部错误可展示。本轮后端 334 项通过、1 项因 POSIX 权限语义跳过。SRS 公开样本的两路视频重建、快照导出和协议证据复测通过。
- 重新分析包含 102,784 帧的压力 PCAPNG，单次耗时 21.37 秒，并核对第 100,000 帧跨页定位。运行资源与历史测量不同，因此只记录本次耗时。
- 首屏同步 JS 104.5 KB，预算为 110 KB。前端 60 项测试、lint 与构建通过。当前 Windows 原生 ZIP 已验证解包、启动、抓包分析、导出与关闭，作为本地发布候选。真实 DeepSeek 流式响应、目标设备的实时采集和干净 Windows 环境验收仍是发布前检查项。

## v1.5 视觉降噪与前端底座

### 色彩语义

| 语义角色 | 浅色 | 深色 | 用途 |
| --- | --- | --- | --- |
| `--color-brand` | `#D6232A` | `#D6232A` | 品牌标识与全页唯一主行动按钮 |
| `--color-data-primary` | `#2563EB` | `#60A5FA` | 常规数据折线、选中/激活态、输入聚焦、focus-visible |
| `--color-status-error` | `#DC2626` | `#F87171` | 丢包、黑屏、信令失败等真实异常 |
| `--color-status-warn` | `#D97706` | `#FBBF24` | 预警、需关注 |
| `--color-status-ok` | `#216846` | `#85CDAA` | 规则确认的正常状态 |

旧令牌 `--brand`、`--critical`、`--warning`、`--ok`、`--flow`、`--chart-primary` 保留为语义令牌别名。`--warning` 在浅色使用可读的 `#B45309` 文本变体，`--color-status-warn` 保留琥珀强调色，避免 11–12px 文本对比度不足。工作台只保留 1 个红色主 CTA（导入抓包），总览/SIP 页红色按钮计数为 0；品牌 Logo 与塔形装饰 SVG 仍使用品牌红。SIP 200 OK/ACK、媒体趋势、选中会话与导航激活统一钢蓝；真实失败响应与丢弃诊断仍为告警红。

### 样式真源

- 全局 CSS 入口 4 → 3：`tokens.css`（设计令牌）、`goodui.css`（字体与材料/密度原子）、`theme.css`（骨架、基础原子与共享组件覆盖）。
- `desktop-workspace.css` 合并进 `theme.css`；`insight.css` 下沉为 `InsightView.vue` 的 `<style scoped>`；`verdict.css`、`workstation.css` 以 `<style scoped src>` 加载到实际使用它们的视图/组件，跨子组件规则改用 `:deep()`，不再全局污染。
- 字体栈只在 `tokens.css` 声明；`goodui.css` 只保留离线 `@font-face`。
- 修正间距倒挂：原 `--space-7: 40px`、`--space-8: 32px` 改为 `--space-7: 28px`、`--space-8: 32px`，保留 `--space-9: 48px`，1–9 档严格递增且均为 4px 倍数。未把 `--space-8` 抬到 40px，避免全站留白整体漂移。
- 深色非激活 Bento 面板边框改为 7% 白色，层级由 `--surface: #1f2023` / `--surface-2: #26272b` 两档灰阶承担；结论 Banner、根因链仍以 3px 语义色左边框作为视觉锚点。
- 顺带修复结果页固定导航 `.spy` 的 12px 横向溢出（负边距与 `.page.workstation` 的 16px 内边距不匹配）。

### 键盘与无障碍

- 新增 `frontend/src/utils/useShortcuts.js`：Esc 逐层关闭（ConfirmDialog → AI 抽屉 → 快捷键浮层）、`[`/`]` 折叠导航、Ctrl+1~5 切换总览/SIP/媒体/原始报文/双包对比、`/` 聚焦搜索、J/K 与 ↑/↓ 列表步进、Enter 从诊断/SIP 节点跳转报文、`?` 打开速查浮层。输入框、文本域与 contenteditable 聚焦时不触发除 Esc 外的单键快捷键。
- 复用主干已有的 `ConfirmDialog.vue`：`role` 从 `alertdialog` 统一为 `dialog`，并置于 AI 抽屉之上；ESC 只取消最上层，焦点进入取消按钮、关闭后归还触发元素。AI 抽屉接入同一模态栈，Esc 顺序为“先确认框、再抽屉、最后速查浮层”。
- 全站 `:focus-visible` 统一 2px 钢蓝轮廓；`:focus:not(:focus-visible)` 清除鼠标点击残留轮廓。底部 28px 状态栏右侧新增 `? 快捷键` 入口。

### 双主题回归

```bash
frontend$ npm run build
node scripts/capture-uiux.mjs --skip-build --python backend/.venv/Scripts/python.exe
```

脚本创建隔离的 `build/ui-demo/` 数据目录，用合成任务启动真实后端与 `vite preview`，通过无第三方依赖的 Edge CDP 截图，并自动检查横向溢出、主题与红色按钮数量；随后执行键盘行为断言（确认框角色/初始焦点/Esc、速查浮层、`/`、`[`、Enter 跳转、Ctrl+1）。

产物：[工作台浅色](screenshots/uiux/v15/workbench-light.png) / [深色](screenshots/uiux/v15/workbench-dark.png)、[任务总览浅色](screenshots/uiux/v15/results-light.png) / [深色](screenshots/uiux/v15/results-dark.png)、[SIP 浅色](screenshots/uiux/v15/sip-light.png) / [深色](screenshots/uiux/v15/sip-dark.png)、[采集报告](screenshots/uiux/v15/capture-report.json)。1440×900 下三个视图均无横向溢出，浅/深主题标记正确，红色 CTA 计数为 1/0/0。

### 本轮自动化结果

- 后端：`python -m pytest backend/tests -q` → **489 passed, 8 skipped**（跳过项需要 TShark / FFmpeg / POSIX 权限语义）。
- 前端：`npm run lint`、`npm test` **180 passed**（19 个测试文件）、`npm run build`、`npm run budget` 通过。首屏同步 JS **107.8 KB**，预算 110 KB；同环境重建 `origin/main` 为 **105.4 KB**，增量 **+2.4 KB（+2.3%）**。
- 新增/调整测试：语义令牌与全局 CSS 入口（`semanticTokens.test.js`）、快捷键与模态栈（`shortcuts.test.js`）、确认框 role 与 Esc 分层；同步更新视觉系统间距与命中区断言。

## v1.6 协议深度与排障可视化

### TCP（RFC4571）帧级时间对齐

- `capture.dump_tcp_segments()` 为每个 TCP 方向额外保存 `seg_ts` / `seg_last_ts`；重传/重叠段保留首段内容与最早到达时间。
- `rtp_analyzer.reassemble_tcp_with_spans()` 返回重组缓冲区及每段字节范围/时间，`parse_rfc4571_streams(..., spans=...)` 把完整 RTP 帧的起始字节映射到首个 TCP 分段，写入 `RtpPacket.first_pkt_ts` / `last_pkt_ts`。抓包质量曲线不再按 t0..t1 等比插值，优先使用真实分段捕获时间。
- 新增帧索引：RTP 侧按 RTP 时间戳/marker 聚帧（`build_frame_index`），PS 侧按访问单元（`ps_parser._build_frame_index`）；每帧包含 `frame`、`capture_ts`、`first_pkt_ts`、`rtp_seq`、`rtp_ts`、`video_ts`、`packets`、`bytes`、`keyframe`、`payload_type` 等可扩展字段。索引上限 6000 帧，超限明确标记 `truncated`。
- 索引写入 `MediaStream.extra.frame_index`；`/media-quality` 返回完整索引，任务/会话媒体列表接口会剥离该大字段，避免工作台被拖慢。
- 前端 `MediaView`：点击码率/抖动曲线按 `capture_ts` 找最近帧并 seek 视频；视频 `timeupdate` 反查最近帧并在曲线上画联动标线；无索引/无 `video_ts` 时只高亮曲线并给出明确提示。`VideoPlayer` 新增 `seek` 请求与 `timeupdate` 事件，未就绪时保留待 seek 位置到 `loadeddata`。

### NAT / SDP 端口偏差拓扑

- 新增只读 `GET /api/v1/tasks/{task_id}/nat-topology`，只使用已解析的 SDP 与 RTP 五元组，输出会话级 `declared` / `actual` / `nat` / `mismatches` / `confidence` / `source`、节点与连线。私网声明 + 公网实际时推断 NAT 出口；无 SDP 或无 RTP 时明确列出 `sdp_missing` / `media_missing`，不伪造流向。
- 新增 `NatTopology.vue`：实线为实际 RTP，虚线为 SDP 声明，mismatch 使用告警红；节点/连线可点击或用 Enter/空格查看说明；SVG 带 `aria-label`，并提供可展开纯文本摘要；无会话时显示空态。`InsightView` 新增“地址拓扑”分区，`SessionDetailView` 新增会话级拓扑卡片。
- 拓扑双主题颜色全部走语义令牌（`--color-data-primary` / `--color-status-error` / `--warning`）。

### 跨抓包 NAT 启发式关联

- 新增 `GET /api/v1/comparisons/candidates?task_a_id&task_b_id`：按时间窗（±3 秒）、SSRC / SDP `y=`、Payload Type、设备/通道、会话类型打分，输出两侧会话标识、命中依据、置信度与时间偏差；同一 A 侧最多 5 条候选，无候选时给出“无重叠时间窗”等原因。候选 `auto_bound=false`，不会自动写入快照。
- `comparison.snapshot()` 支持 `confirmed_pairs`：只有工程师显式确认的会话对才以 `method='confirmed'` 进入对比，媒体流仍按原有 SSRC/推断规则对齐，不能凭空绑定。`ComparisonCreate` 新增可选 `confirmed_pairs`（≤50），不改变既有请求结构。
- `CompareView` 选择两侧任务后展示候选列表，默认未勾选；勾选后创建快照才发送 `confirmed_pairs`。`CompareCandidates.vue` 展示命中依据、置信度、时间偏差，并说明未确认不会绑定。

### 测试与体积

- 后端：**509 passed, 8 skipped**（新增 TCP 帧时间 4、PS 帧索引 3、拓扑 6、候选/确认 7，含 API 覆盖）。
- 前端：lint 通过，**191 passed**（新增 `frameIndex`、`natTopology`、`compareCandidates` 三组），build 与 budget 通过。首屏同步 JS **108.1 KB**（预算 110 KB；v1.5 为 107.8 KB，origin/main 基线 105.4 KB）。
- 截图（v1.6 视觉证据，1440×900）：[洞察-拓扑浅色](screenshots/uiux/v16/insight-light.png) / [深色](screenshots/uiux/v16/insight-dark.png)、[双包候选浅色](screenshots/uiux/v16/compare-light.png) / [深色](screenshots/uiux/v16/compare-dark.png)、[媒体联动提示浅色](screenshots/uiux/v16/media-light.png) / [深色](screenshots/uiux/v16/media-dark.png)。键盘行为脚本额外断言：候选默认未确认、勾选后高亮、确认后成功创建 `/compare/:id` 快照。

### 手工验证方式

1. 导入带 TCP RFC4571 媒体的抓包，打开 **媒体分析**；在码率曲线点击任一时间点，右侧视频应跳到对应帧时间，曲线出现“联动”标线；播放视频时标线跟随当前帧。没有重建视频的流仍高亮曲线并提示原因。
2. 打开 **智能洞察 → 地址拓扑** 或 **会话详情 → 地址拓扑**；切换深浅主题，确认声明虚线/实际实线/告警红 mismatch 与文本摘要一致；无 RTP 的会话只显示声明虚线。
3. 打开 **双包对比**，选择两个已完成任务；候选列表默认不勾选，逐一确认后创建快照，对比结果中出现 `method=confirmed` 的人工绑定；不勾选直接创建则不会绑定候选。
4. 回归：工作台导入、SIP 时序（Enter 跳报文）、报文表、AI 面板、既有对比快照打开。

## v1.7 极端性能与交付闭环

### 大报文表与时序图

- `PacketsView.vue` 改为定高虚拟列表（36 px 行高，可视区 ±10 行）：非嵌入视图一次加载最多 50,000 行，只渲染窗口内 `<tr>`，用上下占位行维持滚动高度。过滤/排序/分页变化会重置滚动与索引；选中态、右侧详情、J/K/↑/↓ 步进和 Enter 打开报文的原有行为保留。
- J/K 与方向键在虚拟列表上通过 `workspace-shortcut-step` 交给视图移动完整数据集的选中项，视图再滚动并聚焦对应行；其他页面仍走原有 DOM 行步进。
- `SipLadder.vue` 超过 500 条时把渲染窗口封顶为 120 条（`effectivePageSize`），保留分页、缩放、平移、节点选中与跳原始帧；页脚提示“长会话窗口化”。SipView 的消息明细表额外限制为前 500 行，超出时提示用方法/Call-ID 过滤。
- 基准脚本 `scripts/bench-ui.mjs`（隔离后端 + Edge CDP，默认 50,000 报文 / 5,000 SIP）：

| 指标 | 实测 |
| --- | --- |
| 报文表实际渲染 `<tr>` | 17 |
| 报文表整页 DOM 节点 | 327 |
| 50,000 行程序化滚动 | **60.8 FPS**（2,007 ms / 122 帧，最大帧间隔 17 ms） |
| J 键虚拟列表步进 | 选中 `data-packet-id=1`，DOM 行仍 17 |
| SIP 5000 条当前页 hit 节点 | 120（SVG 863 节点） |
| SIP 时序滚动 | **60.8 FPS**（2,008 ms / 122 帧） |
| SIP 翻页（第 1 → 2 页） | 305 ms，仍 120 hit |
| SIP 页面总 DOM（含消息表上限 500） | 6,280 |

环境：Windows 11、Edge 158.0.4370.45 headless、1440×900、无 GPU。headless 合成器的 FPS 只作参考，DOM 节点数与窗口行数是确定性证据。

### 一键导出脱敏离线 HTML 报告

- `/api/v1/tasks/{id}/report?format=html` 改为调用 `report.build_standalone_html()`：单文件内联 CSS/JS/SIP 梯形图 SVG，包含一眼结论、根因链、阶段表、会话、媒体流、诊断与证据、纯文本范围声明；无外部 CDN、字体或图片引用。
- 脱敏默认开启：IPv4/IPv6 使用稳定端点标签 `EP-A`/`EP-B`（见下文走查整改 P0-1，早期 `[IP]` 占位符已不再使用），20 位国标设备编码 → `[设备ID]`；`Authorization` / `Proxy-Authorization` / `WWW-Authenticate` / 密码类字段**无论开关如何都移除**。界面提供 IP/设备两个开关、认证字段常开只读与风险提示。
- 安全：所有任务/SIP/诊断文本经 `html.escape`；恶意 `<script>`、`<img onerror>` 样本断言不会原样出现。自包含断言禁止 `src/href=http`、`@import`、`url(http)`。
- 体积：代表性演示报告 **13,982 字节**；硬上限 **1,000,000 字节**，超出时按 240→100→40→0 条 SIP、200→100→40→20 条诊断等阶梯裁剪，并在报告内注明“已自动截断”，最终仍以 `</html>` 收尾。
- 前端新增 `ExportReportDialog.vue`：洞察页与工作台结果页入口，支持脱敏开关、生成进度、错误与实际体积提示；确认后直接下载 HTML。

### 100MB PCAP 基准与 JS 门禁

- `scripts/bench-100mb.py` 生成合法 100 MB UDP/RTP pcap 并测量：本机 Windows 11 / Python 3.14.10 / 无 TShark 环境下，生成 74,051 帧耗时 0.141 s；Python RTP 统计与帧索引构建 **0.41 s（180,667 包/秒，索引封顶 6000 帧）**。真实 `extract_udp_rtp_and_rtcp` 因缺 TShark 标记为 `skipped`，未编造数字。
- 新增手动工作流 `.github/workflows/bench.yml`（workflow_dispatch，安装 tshark/ffmpeg）可在具备外部工具的环境运行 100 MB 基准并上传 `build/bench-100mb.json`；不进入常规 PR CI。
- 首屏 JS：v1.6 108.1 KB → 当前 **108.3 KB**，现有 `npm run budget` 门禁保持 **110 KB**（CI 已执行）。走查目标 ≤100 KB 本轮未达成：入口静态依赖为 Vue 43.9 KB + 应用壳 64.2 KB，导出对话框已改为异步 chunk（节省约 1.6 KB）；在不删除 v1.5 快捷键/模态栈与 v1.6 组件的前提下，未找到低风险再压 8 KB 的方案，因此保留 110 KB 并记录后续压缩计划（评估 Vue 3 运行时裁剪、把更多共享组件改为按路由异步、减少首屏同步工具模块）。

### 测试与产物

- 后端 **513 passed, 8 skipped**（新增单文件报告 3、报告 API 1；v1.6 基线 509）。
- 前端 lint、**199 passed**（新增虚拟窗口 4、报告导出 2、窗口化 J/K 1、SIP 窗口 1；v1.6 基线 191）、build、budget 通过。
- 截图：[原始报文虚拟列表浅色](screenshots/uiux/v17/packets-light.png) / [深色](screenshots/uiux/v17/packets-dark.png)、[导出选项浅色](screenshots/uiux/v17/report-dialog-light.png) / [深色](screenshots/uiux/v17/report-dialog-dark.png)。
- 基准原始数据：`build/bench-report.json`、`build/bench-100mb.json`（构建目录，不入库；数值已记录在上表/本节）。

### 手工验证

1. 打开原始报文（大任务）：滚动 50,000 行应保持 60 FPS 左右，DOM 行数约 20；J/K/↑/↓ 可继续步进并按需滚动，Enter 打开详情；修改过滤条件后列表回到第 1 页顶部且选中态清空。
2. SIP 信令 5,000 条：页脚显示“长会话窗口化”，每页 120 条；缩放、拖拽、选中、跳原始报文正常；消息明细表只渲染前 500 行并提示过滤。
3. 洞察/结果页 → 导出报告：默认全脱敏，输入项显示风险提示；生成后离线打开 HTML，确认无网络请求、SIP 梯形图与结论/根因链存在；含恶意文本的抓包不会执行脚本。
4. 100 MB 基准与管理端工作流按上文命令/手动 workflow 运行。

## v1.7 走查整改（产品走查 P0/P1）

针对产品走查驳回的 `cb786f4`，逐项修复并补齐回归测试；本节中的数字均为本地实跑结果。

### P0-1 报告默认脱敏与端点标签

- 两个导出入口（工作台结果页、洞察页）拼接的 `format=html` 链接默认带 `redact_ip=true&redact_device=true`；API 在未传参数时同样默认脱敏。
- 同一报告内 IP 不再并成 `[IP]`：按首次出现分配稳定的 `EP-A`/`EP-B`… 标签，SIP 梯形图仍能画出双向箭头，媒体源/目的、会话两端可区分。
- IPv6 用 `ipaddress` 严格校验，压缩形式与 `[addr]:port` 都覆盖，`10:00:00` 这类时间文本不会再被误判；20 位设备编码保持替换。
- `Authorization` / `Proxy-Authorization` / `WWW-Authenticate` / 密码类 KV 在任何开关组合下都移除；测试覆盖文件名、诊断正文与嵌套 evidence 中的凭证。
- 回归：`backend/tests/test_standalone_report.py` 7 项、`test_api_report.py` 9 项。

### P1-1 媒体曲线双向定位

- 曲线线本身与标记点都开启点击（`triggerLineEvent`），并叠加透明散点命中层，Edge 下点击线可定位；流按系列名解析，不再依赖单一下标。
- 统一时间基准：曲线 x 轴是抓包绝对秒，帧索引 `capture_ts` 相对流起点，`streamOrigin()`/`chartTsForFrame()`/`seekForChartTime()` 双向换算；`/media-quality` 下发 `start_time`。
- 无索引、无视频、索引截断（6000 帧）分别给出明确文案与曲线/流内时间。
- 回归：`frontend/tests/frameIndex.test.js` 5 项；UI 基准点击曲线得到 `曲线 20.400s（流内 19.800s）`。

### P1-2 拓扑证据与无障碍

- 实线只在 RTP 五元组完整时出现；缺任一端时摘要明确“声明地址未经实际流量验证”。
- SDP 私网 + 实际源公网才推断 NAT；私网对私网只报“地址不同”，不画 NAT 节点。
- 声明（SDP）与观察（五元组）分别标注；仅当声明地址既不匹配源也不匹配目的时才记 mismatch。实际 RTP 源与 SIP 设备不一致时不从 SIP 设备拉实线。
- 所有节点与控制线可 Tab 聚焦，Enter/Space 与鼠标给出同一说明；证据不足用中性/警告色，不用警示红。
- 回归：后端 `test_nat_topology.py` 9 项、前端 `natTopology.test.js` 4 项（含 `role="button"` 全部 `tabindex=0`）。

### P1-3 候选必须人工确认

- ±3 秒窗口改为先按抓包绝对起点对齐；任一侧缺起点时返回空候选并说明“无法对齐”，不生成配对。
- 只有精确 Call-ID / 设备通道允许自动对齐；启发式候选保持 `auto_bound=false`，工程师确认后才以 `method=confirmed` 进入快照。
- 回归：`test_cross_capture_pairing.py` 11 项（含错位起点、缺起点、未确认不自动对齐）、`test_comparisons.py` 相关用例。

### P1-4 键盘与虚拟列表落点

- Ctrl+1~5 在 input/select/contenteditable 及 IME 组合输入中不切页、不抢焦点，离开编辑区后快捷键恢复。
- 深链 `/?task=1&number=49900` 先算索引与 `scrollTop` 再聚焦，目标行进入视口并高亮、显示同帧详情；J/K、方向键从该行继续，升序/降序/过滤列表一致。
- 回归：`shortcuts.test.js` 11 项；UI 基准落点 `packetId 49821, scrollTop 1793459, visible true`。

### P1-6 性能门禁必须阻断

- `bench-100mb.py --require-extract`（提取失败退出 2）与 `--max-seconds 60`（超基线退出 3）；CI e2e job 安装 TShark/FFmpeg 后真实执行，失败即红。
- 虚拟窗口行数（≤30 行 / 实测 17 行 327 节点）与长 SIP 120 条/窗口均为自动断言；首屏 JS 门禁保持 110 KB。
- 回归：`virtualList.test.js`、`sipLadder.test.js`；本地无 TShark 时验证退出码为 2，未静默跳过。CI e2e（ubuntu-latest + tshark）实跑 100 MB：提取 **2.838 s / 74,051 RTP 包（35.2 MB/s）**，Python 帧索引 0.299 s，未触发 60 s 容忍，工件 `bench-100mb.json` 已上传。

### 本轮全量结果

- 后端 pytest **524 passed, 8 skipped**；ruff 全绿。
- 前端 lint、**203 passed**、build、budget 通过；首屏同步 JS **108.4 KB**（预算 110 KB）。
- 真实 TShark 100 MB 提取已在 CI e2e job 通过（2.838 s，74,051 包），本地 Windows 无 TShark/FFmpeg 故未重复；双主题截图已在本轮刷新（见下）。

## v1.7 走查整改（第二轮）

产品走查对 `fad9aca` 的复验仍驳回 5 项（P1-3 已通过）；本轮在同一分支逐项修复。

### P0 报告脱敏补齐所有地址/认证形态

- 认证头按家族匹配：`Authorization`、`Proxy-Authorization`、`WWW-Authenticate`、`Proxy-Authenticate`、`Authentication-Info`、`Proxy-Authentication-Info` 及同类 `*-Authenticate` / `*-Authorization` 在**四组** IP/设备开关组合下都移除；`=` 或行内写法（含 `Bearer xxx` 空格值）整段移除。
- 地址清洗：IPv4 允许紧邻扩展名（`现场-192.168.1.10.pcapng` → `现场-EP-A.pcapng`），但仍拒绝把 `1.2.3.4.5` 拆成地址；媒体表的无方括号 `2001:db8::1:50000` 先剥离末段端口再用 `ipaddress` 校验，输出 `EP-B:50000`；`[addr]:port`、IPv4/IPv6 CIDR（`192.168.0.0/24`、`2001:db8::/32`）同样替换。`10:00:00` 等时间文本保持原样。
- 同一份样本同时覆盖文件名、媒体表、诊断正文、嵌套 evidence，并通过 HTML API 与两个前端下载入口验收。
- 回归：`test_standalone_report.py` 8 项（新增四组开关/各形态用例）、`test_api_report.py` 9 项（同一 API 样本 + 三种关断组合）、`reportExport.test.js` 3 项（默认 URL 全脱敏）。

### P1 媒体曲线采样点与两点之间定位

- `onChartClick` 在折线事件不带 `value` 时，用点击像素 `convertFromPixel` 反算 x；再用 `nearestSample` 吸附到最近采样，两点之间点击也能定位。
- 新增 `resolveChartTime` 状态机：`no_index` / `no_video` / `out_of_range`。截断索引超出末帧覆盖范围时返回 `out_of_range`，不画联动标线、不把末帧当作当前帧；覆盖范围内则保留 `· 帧索引已截断（仅覆盖前 N 帧）`。
- UI 基准：码率与抖动曲线各点击采样点和右移 5px 的两点之间，均返回 `曲线 20.400s（流内 19.800s）`；无重建视频时明确提示只高亮曲线。
- 视频 → 曲线方向抽为 `videoLinkForTime`：播放器 `timeupdate` 映射到最近帧、同一帧不重复刷新、已联动到其他流时不抢状态，单测覆盖；真实 MP4 播放回拖仍需 FFmpeg 生成的样本。
- 回归：`frameIndex.test.js` 9 项（吸附、截断越界、no_index/no_video、视频回拖）。

### P1 拓扑区分观察与推断

- 只有实际五元组对应的线段画实线；NAT 推断样本（公网源 → 与 SDP 相同的私网目的）只保留 **一条** 实线 `NAT 节点（实际源）→ 媒体接收端（实际目的）`。
- SDP 声明端 → NAT 改为 `inferred` 虚线，标注“推断 NAT 映射（推断/疑似）”；SDP 声明路径本身为虚线并标“声明”。设备节点改名 `前端设备（SDP 声明）`，NAT 节点标 `NAT 出口（推断）`。
- 控制线、推断段、实线段均 `tabindex=0` + `role=button` + Enter/Space，控制线不再 `aria-hidden`；说明与证据等级（已观测/推断/声明）一致。
- 回归：`test_nat_topology.py` 10 项（新增“公网源到 SDP 私网目的”样本）、`natTopology.test.js` 5 项（控制线键盘、推断/实线 aria）。

### P1 跨页深链与步进

- 新增 `pageForPacketNumber`：升序/倒序按总条数反推目标页；筛选或时间选区改变成员时返回 null，退化为单条定位。
- 目标不在当前页时先加载目标页，再进入视口、高亮、聚焦并打开详情；J/K 继续使用该页数据，不再被插到页首的错误行带走。
- UI 基准（50,200 条）：深链 `#50100` 落在第 2 页且可见，`linked=null`；J → `#50101`，K → `#50100`。
- 回归：`packetPaging.test.js` 4 项覆盖升序、倒序、过滤、越界。

### P1 实际 DOM 超限阻断

- `bench-ui.mjs` 在固定 1440×900 下测量报文表顶部/中段/底部真实行数，并测长 SIP 翻页后热区；超过“可视区 + 两侧 overscan（上限 28 行）”或 120 热区时非零退出。
- 实测：顶部 17 行 / 327 节点、中段 28 行 / 428 节点、底部 17 行 / 327 节点；SIP 120 热区 / 863 SVG 节点；FPS 60.5 仅作参考。
- 演示失败路径：`--rows-cap 10` 时脚本以非零码退出并输出 `DOM LIMIT FAILED`（默认 CI 不传该参数）。
- CI：前端 job 安装后端运行依赖后执行 `node scripts/bench-ui.mjs --skip-build --packets 50200 --sip 5000 --python python`，超限即红；保留 110 KB 首屏门禁与 100 MB 提取断言。

### P2 视觉回归与默认脱敏样本

- 用 `scripts/capture-uiux.mjs --extra` 在 1440×900 下重新采集 `docs/screenshots/uiux/v17/`：工作台/结果/SIP/洞察/诊断/媒体/任务/原始报文/导出对话框/双包候选，各浅深两套，均 `overflow=false`；键盘断言（确认框、速查、`/`、`[`、Enter、Ctrl+1、候选确认）全部 PASS。
- 新增默认脱敏离线样本 [v17-offline-report-redacted.html](samples/v17-offline-report-redacted.html)（14,523 字节）：含 SIP 梯形图与结论，无 `192.168`/`10.12.0.18`/20 位设备编码/`Bearer`/外部 `src=http`，双击可离线打开。
- 首屏 JS 保持 108.4 KB / 110 KB 门禁；≤100 KB 目标仍未达成（原因见上文 v1.7 节）。

## 待补验收
- AI 联网提交、流式报告与停止生成需要已配置的服务及明确的发送确认。本次只验证了本地界面和现有自动化测试。
- 未操作真实网卡采集、批量删除本地业务数据，也未执行逐组件对比度审计。
- 参考图的布局仍有差异。诊断事件沿用可展开规则分组，会诊沿用侧边面板，报文列表和 SIP 会话栏使用可键盘操作的分隔条。协议字段须经字节校验才能联动 HEX。通用列宽拖拽尚未覆盖。
