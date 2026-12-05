# 变更记录

## [Unreleased]

## [1.9.1] - 2026-12-05

### 第七轮迭代：分析引擎按 GB/T 28181 标准校准（分支 `rem/engine-spec-review`，基底 main 7973fa4）

- SIP 会话拆分改按 (Call-ID, To-Tag) 双键（F1）：被叫方 BYE 不再被拆成孤会话，会话结束原因与 SIP-007 恢复正常判定；多 Dialog 端到端回归覆盖分叉 INVITE。
- SDP-003 改为比对 INVITE offer 与 200 OK 应答的 `y=` 字段（F2）：Subject 头第二字段是媒体流序号不是 SSRC，不再拿它比对；判定降为 WARNING/疑似。SDP-005 与媒体归属（F3/F4）同步去掉 Subject 比对，媒体流改跟 INVITE offer 的 SSRC。
- 新增 SIP-009（F5）：MESSAGE 正向完成记录（保活/设备控制/设备信息/设备状态/订阅/通知）按事务聚合计数，不再计入结论判定；`build_verdict` 只按非观察项定结论。
- 新增 SIP-010（F6）：32 秒窗口内同一请求重复未响应报异常，REGISTER/INVITE/ACK 除外；文案不写「离线/下线」。
- SIP-005 标记为仅观察项，不再进入结论。
- 随带修了 3 处 CI 掩盖的失败：100MB 压测的 3 元组解包、`cross-spawn` 锁到 ^7.1.0（npm audit 门禁）、SipView 模板 `{{ sip.value.length }}` 应为 `{{ sip.length }}`（SIP 超 500 条时整个视图崩溃）。

- 验证（本轮实测）：后端 pytest 741 passed / 5 skipped、ruff clean；前端 Vitest 346 passed；CI 8 项全绿；真机抓包（2026-11-24，279 包）重跑：结论 attention，SDP-003 已消失，SIP-009 保活 8/8、设备信息 20/20、设备状态 20/20、订阅 1/1、通知 10/10。

## [1.9.0] - 2026-12-03

### 第六轮迭代（分支 `rem/round-6-ux-fixes`，基底 main 2f11f9f）

- Windows 便携包的 exe 终于有了程序图标（R6 第 1 点）：之前 `GB28181-Analyzer.exe`（Rust 桌面壳）与 `engine/AnalyzerEngine.exe`（PyInstaller 引擎）都没嵌图标，资源管理器里显示未知图标。现在桌面壳用 `winres`（`desktop/build.rs`，仅 Windows 目标）把 `desktop/icons/icon.ico` 嵌进 exe，引擎由 `build-windows.ps1` 传 `--icon`；NSH 壳（`shell/AnalyzerShell.exe`，运行中窗口/任务栏的图标）由 `desktop-nsh/nsh.json` 的 `icon` 键指定 `desktop-nsh/icon.png`（由 `desktop/icons/icon.ico` 的 256×256 图层 Lanczos 放大到 1024×1024 导出，与 exe 图标同款），`nsh package` 在 Windows 打包时嵌进 exe 并写出 `shell/nsh/icon.ico`。安装器不用改：`.iss` 的快捷方式与 `UninstallDisplayIcon` 都指向带图标的 exe，自动跟上。`smoke-windows.py` 新增断言：两个自产 exe 含 `RT_GROUP_ICON` 资源、桌面包含 `shell/nsh/icon.ico`，缺失即失败。注意：`desktop/icons/icon.ico` 本身是现成的正式应用图标（16–256 七种尺寸、32 位，与前端 `brand/analyzer.svg` 同款），未重画。图标嵌入只能在 Windows 打包/CI 里验证，本机 Linux VM 无法实测 exe 图标，待真机/CI 验证。
- 不同窗口大小下各模块缩放协调（R6 第 2 点）：SIP 阶段条 ≤680px 改纵向时间线、会话详情时序图去掉 460px 底宽下限、任务表 ≤720px 改堆叠卡片（表头隐藏、每行一张卡，9 列信息一列不少，报文/大小/会话/异常/创建前加小字标签）；读数区加 1400px 断点，6→4→3→2 逐级收；CaptureFlow 1080px 以下先收 2 列、560px 以下改单列纵向时间线。窄屏检查新增已完成任务的工作台瀑布截图，v18 18 张深/浅截图页面级溢出全 false、19/19 键盘行为断言通过。剩余 4 处宽表/宽图（点播示意 SVG、SIP 消息表、报文表、会话详情媒体流表）保留卡片内横向滚动，未改堆叠。
- 工作台首页点播信令交互按 GB/T 28181-2016 §9.2.2.1 重做（R6 第 3 点）：新建 `frontend/src/utils/playbackPhases.js`，8 步端到端简化时序——INVITE（带 SDP s=Play、c=接收地址、y=SSRC）→100 Trying→180 Ringing（标可选）→200 OK（SDP Answer、y=SSRC）→ACK→RTP/PS→BYE→200 OK，每步含方向、会话状态与关键字段；组件内注明这是端到端简化示意，省去了 SIP 服务器与媒体服务器之间的三方呼叫控制中转。`PlaybackIllustration.vue` 按此重写并接入 `PrecisionWorkspace`（有会话时才出现，走异步 chunk，不进首屏）；`SipLadder` 回放说明改为当前帧实况。未改任何分析结论口径。
- 菜单栏与箭头图标重画并加点击动效（R6 第 4 点）：home、history、codec、signal、wave、file、compare、settings 菜单图标与 back、forward、next、prev、down、open 箭头图标及 info、storage 全部按 24×24 网格、描边 1.5px、圆角端点与连接、只用 currentColor 重画；按下时图标缩 0.96（150ms ease-out），当前页图标描边加粗到 2px 作激活态。
- 页面切换加过渡动画（R6 第 5 点）：进入 250ms ease-out（opacity + 4px blur + 8px 上移），退出 150ms、比进入短（opacity + 4px blur + 固定 -12px 上移），只动 opacity/translate/filter；减弱动效下无过渡、无模糊。
- 分析引擎 SIP-004 误判修复（R6 第 6 点）：「重复 SIP 请求」判定改为只有同一 CSeq 出现多份、且 Via 分支或 Call-ID 不同才报；CSeq 递增的先后请求（注册鉴权 401 后重发、查询、云台控制、检索、目录分片推送、re-INVITE）属正常事务序列，不再报；CSeq 缺失时按不报处理（宁可漏报）。诊断证据只统计命中的副本，文案同步写明「CSeq 相同」与「CSeq 递增属正常序列」。新增 10 个回归测试：五类正常流程 + re-INVITE 全部 0 诊断、结论 healthy；真阳性对照（同 CSeq 换分支、REGISTER 32 秒无响应、孤 200 OK）报警行为不变。

- 验证（本轮实测）：后端 pytest 711 passed / 5 skipped（1 条已知 StarletteDeprecationWarning）、ruff clean；前端 ESLint 0、Vitest 346 passed、vite build 通过、首屏同步 JS 98.3 KB（gzip，目标 100 KB、硬门禁 110 KB）；窄屏未重跑（版本号改动不碰布局，沿用 v18 结论）。

## [1.8.1] - 2026-12-03

### 热修复：Windows 启动崩溃

- Windows 便携包启动即崩已修（P0）：`backend/app/api/tasks.py` 顶层的 `import resource` 是 Unix 专属标准库，Windows 上不存在，PyInstaller 打包后启动即报 `ModuleNotFoundError: No module named 'resource'`（调用链 `windows_launcher.py ← app/main.py ← app/api/intake.py ← app/api/tasks.py:13`），v1.8.0 的 tag CI 因此在 Windows 冒烟测试 14 秒超时失败、未产出任何附件。改为 `try/except ImportError` 兜底：Windows 上 `resource` 为 `None`，报告导出基线用的峰值 RSS 由新辅助函数 `_peak_rss_kb()` 返回 0，日志照常打；Linux 上行为不变（仍读 `ru_maxrss`）。不引入新依赖（不加 psutil）。启动链另做全量审计：除 `resource` 外无其他 Unix 专属模块（fcntl/pwd/grp/termios/posix 均无），无 `os.uname`/`os.fork`/`signal` 调用，`creationflags` 一律用 `getattr(subprocess, 'CREATE_NO_WINDOW', 0)` 兜底（settings.py 的 winget 路径本身只在 win32 下可达），进程终止用跨平台的 `process.kill()`；`native_scan.py` 的 DLL 加载有 win32 + `_MEIPASS` 双重守卫。Windows 模拟验证（import hook 使 `import resource` 抛 ImportError）：`windows_launcher` 与 `app.main` 整链正常导入，`_peak_rss_kb()` 返回 0，任务路由已注册。
- v1.8.0 的 Release 已按 `docs/RELEASE.md` §5 撤回：其 tag CI 的 Windows 构建是坏的，从未发布过 Windows 可运行包；请用 v1.8.1。
- 版本号同步到 1.8.1（7 处，与 1.8.0 同口径）。

## [1.8.0] - 2026-12-01

### 终版打磨（分支 `rem/release-final-v1.8`，基底 main c05931f）

- 多 Dialog 端到端打通（B-01，P0）：`build_dialogs` 按 `(Call-ID, To-Tag)` 拆分，分叉出的每个 INVITE Dialog 各成一场会话；`analyzer.py` 回填改按 Dialog 映射（`SipMessage` / `SipDialog` / `PacketIndex` 三处同步）；分叉会话的媒体归属口径写进代码注释与会话 notes（全局贪心独占下共享 SSRC 的流只归一场，后到的腿标注“按 SSRC + 时间窗人工复核”）。注意：真实分叉抓包端到端验收仍须在有 TShark 的机器上做（见“已知限制”）。
- 任务缓存版本号改为单调 `revision`（B-03）：`AnalysisTask` 新增 `revision` 字段，完成提交时同一事务内递增；`TaskDetail` 透传；前端 `taskRevision` 改取 `revision`（旧库无该字段时回退 `completed_at`）；旧库启动时自动补列。
- 采样边界写进结论与报告（B-04，验收 B2）：UDP 载荷预算命中标志并入 `media_limits`（与 TCP 同级，CAP-001 / verdict / root_cause 自动覆盖）；`analysis_scope` 增加结构化 `sampling` 字段；任务级报告“六、分析范围”、会话级导出“六、抓包观察范围”、离线 HTML 在采样命中时加具体说明（取样窗口与受影响的结论项）；短流不出现多余文案。
- 取消窗口期收窄（B-06a）：`run_analysis` 删除旧结果前加一次 `checkpoint()`。
- `KEEP_TASKS=0` 不再自清刚完成的任务（B-06c）：`auto_purge` 的 `keep_tasks == 0` 分支排除本次刚完成的任务；该配置生效时记一条 warning 日志。
- 首屏同步 JS 压到 99.6 KB（F-01，≤100 KB 目标达成）：`WorkbenchView` 的 `VideoPlayer`、`AiSummarySection`、`CaptureEvidence`、`CaptureFlow`、`CaptureIntake`、`ConfirmDialog` 六个子组件改为异步加载；110 KB 门禁余量 10.4 KB，但距 100 KB 目标仅 0.4 KB 余量，下次常规功能追加很可能顶破。另修复视觉重构遗留：`PrecisionWorkspace.vue` 的 `verdictActions` 定义被误删导致工作台“下一步检查”恒为空，现恢复为全量透传。
- 设置页 `?tab=dependencies` 深链（F-06）：三处依赖横幅改为 `/settings?tab=dependencies`，`SettingsView` 挂载时读 query 置 `activeTab`，非法值忽略。
- verdict hero 截断提示（F-08）：行动建议 / 主导规则 / 阶段数超限时补“还有 N 条，见诊断页/完整报告”并链到对应页；阶段计数改为 `N / 总数`。
- 对比度回归断言（F-05，测试部分）：`semanticTokens.test.js` 新增 WCAG 断言，双主题主文字/次级文字/状态色对 `--surface` 的比值下限 4.5:1；逐屏实测仍待做。
- 390px 窄屏采集（F-07）：`capture-uiux.mjs` 新增 `--narrow` 模式，8 个关键页 × 深/浅共 16 张，断言无页面级横向溢出；实跑 16 张全部 `scrollWidth=390、overflow=false`，截图归档 `docs/screenshots/uiux/v17-narrow/`。
- 打包与发布链路收尾（PKG）：README 首屏下载链接同步为 v1.8.0；`smoke-windows.py` 新增 `--desktop-window` 开关并接线 `desktop_smoke`（发版前人工在 Windows 开发机执行）；浏览器便携包降级为开发选项（WINDOWS.md 改写，Release 页只提供桌面版）；`release.yml` 增加 tag 与 `__version__` 一致性校验、触发模式收紧为 `v[0-9]+.[0-9]+.[0-9]+`；`test_version.py` 增加 `package-lock.json` 两处断言；`build-windows.ps1` 增加 Python 3.12 / Node 20 / PyInstaller 6.19.0 版本断言、NSH 缓存复核、成功后清理 GUID 暂存目录；`windows.yml` 的产物上传移到冒烟验证之后；`smoke-windows.py` 健康断言改为成员断言、`analyze_sample` 期望值抽成顶部常量；离线单文件包定性为实验性、不发布；`ci.yml` 注明 Node 22 是有意的、`npm audit` 补 `--registry`。
- 版本号同步到 1.8.0（7 处：backend `__version__`、package.json、package-lock.json 两处、nsh.json、Cargo.toml、Cargo.lock；`test_version.py` 覆盖全部 7 处，见 `docs/RELEASE.md` §1）；CHANGELOG 按 Keep-a-Changelog 把 `[Unreleased]` 移到顶部，旧 `[Unreleased]` 内容并入 `[1.7.0]` 记录。

### 第二阶段打磨（S-05～S-11、M 级、WinUI 3 路线 (c)、D-04/D-06/D-07）

- 摘要认证挑战不再判失败（S-08）：401/407 只记为挑战，不记终态；后续 2xx 才定终态；只有挑战而无终态的会话仍判失败并回退到挑战码。构造报文回归覆盖 401→200 成功（有/无 BYE）与纯 401 失败。
- 离线 HTML 采样口径（S-07）：0 条流时不再写“共 0 条流”，复用 `_sampling_lines()` 的方向措辞（有 TCP 预算命中证据才写 TCP 方向，否则中性措辞）。
- 异步失败不再挂住确认框（S-09）：`ConfirmDialog` chunk 加载失败时待确认的 Promise 按取消结算；其余七个工作台异步组件（S-10/M-16）与 `AiPanel`/`AiExpertPicker`（M-10）补齐加载中/失败态与 10 秒超时。
- NSH 解压目录校验（S-11）：`build-windows.ps1` 初始化 `$needSdk`；第三轮 S-11(b) 已补哈希链 sidecar，见下节；(c) 版本探针与 (d) 签名校验仍待 Windows 机确认，见“已知限制”。
- InsightView 截断挂载测试（S-05）：7 条阶段只渲染 5 条 +“还有 2 个阶段”与“5 / 7”计数，全过滤时回退到 5 条派生阶段。
- 分叉与重定向文案（M-01/M-09/M-13）：分叉媒体归属 note 点名独占认领的会话、后腿 Dialog 的 `invite_time` 从借来的 INVITE 回填；3xx 判“已重定向”、487 判“已取消”，诊断 SIP-003 文案随之变化；re-INVITE 2xx 带更大 CSeq 时刷新 SDP 应答。
- 保留策略排除口径（M-11）：`auto_purge` 的 `exclude_task_id` 从只护数量分支改为本次调用全局（数量/天数/磁盘预算三支都护）；`purge_preview` 故意不动——它是“下次触发”的预测。
- 采样结构化字段（M-14）：`analysis_scope.sampling` 补 `tcp_budget_hit`；发布链路友好化（M-06）：`release.yml` 版本校验失败时打印可读 `::error::` 而非 Python 报错。
- M-03/M-04/M-08 只记在案不做大改：取消窗口期、分桶键只用 To-Tag、待处理组只并入第一腿均为已知取舍，见代码注释。M-05：390px 窄屏键盘行为断言接不上（`capture-uiux.mjs` 窄屏模式有意跳过桌面选择器假设），须做移动端感知的变体，见发布检查单。
- WinUI 3 路线 (c) 最小收敛：首跑向导 `OnboardingView`（4 步懒加载路由 `/onboarding`：欢迎 → 依赖检查 → 试跑示例 → 完成，`utils/sample.js` 抽取，首次启动自动进引导，设置页可“重新显示新手引导”）；Fluent 只动 token（Segoe UI Variable 字体栈、浅色面中性化、浅色面板阴影去暖）；桌面壳标题栏去深红改中性面（32px/12px 字）、失败页给原因与日志路径、关窗确认补导出中断提示、启动错误按超时/已有实例/系统错误分因提示不再一律追加 WebView2 提示；命名互斥体 `GB28181AnalyzerSingleInstance`（与安装器 `AppMutex` 同名）拦截重复启动；Inno Setup 6 安装器（`scripts/installer/gb28181-analyzer.iss`，单用户、覆盖安装、标准卸载不删用户数据，`scripts/build-installer.ps1` 编译，`build-windows.ps1 -StageOnly` 供暂存包）。CI/发布接线（W-04）本阶段故意不做，见发布检查单。
- D-04 深色品牌红：核对确认品牌红从不用作正文色（仅 `.btn.brand` 底色配白字 5.08:1 与装饰），token 保持不变，见“已知限制”。
- D-06：设置页存储标签在 `KEEP_TASKS=0` 时醒目提示“刚完成的任务本次不删，下次自动清理触发时仍会删（只留数据库里的统计结果）”。
- D-07 首屏预算：第二阶段末 99.7 KB（第一阶段 99.6 KB）。首跑门禁与异步加载态新增约 0.3 KB，`AsyncLoadError` 与 `BackButton` 异步化补偿约 0.2 KB；静态 import 已无可压大头。预算口径：100 KB 是目标、110 KB 是硬门禁；下次功能追加顶破 100 KB 时，允许破目标但须在 CHANGELOG 披露并同步收紧后续预算，或指定某个组件异步化作为补偿。以 `npm run budget` 为准（Vite 构建报告的 gzip 口径略有出入，不作仲裁依据）。

### 第三阶段打磨（第三轮，R3-P1/R3-P2、架构-①/②/③）

后端（加固）：

- R3-P1-01：补通用 `Exception` handler，未预料异常走统一错误体 `{error, status, code}`（不回显异常原文，DEBUG 可附 detail），不再返回 Starlette 纯文本 500。
- R3-P2-07：`stream_capture` 脏 IP 返回 422“媒体端点地址无效”。
- R3-P1-03：TCP 空洞补零加 16 MiB 全局预算，超限截断重组、后续段按新基准续接，截断情况记 `tcp_gap_truncated` 进 media_limits；spans 时间映射同步按实际缓冲位置记录。
- R3-P1-04：RFC4571 对齐扫描加全局工作量预算（累计 2,000,000 帧次），超限即停并返回当前最优（或 None + media_limits 说明“对齐扫描超时，未确认媒体流”）；偏移循环内每 1024 个偏移检查取消。
- R3-P1-05：CSeq 超 2³¹−1 时记 parse_errors 且置 None，不再让单条畸形报文以 OverflowError 杀死整次分析；扫查结论：status_code（3 位数字）、packet_number（帧号）、RTP 序号/SSRC（定长字节）均有界；另修 SDP `m=` 超范围端口只记错不置 None 的同类口子（现置 None，不再经 negotiated_port 入库溢出）。
- R3-P2-09：`_remove_emulation` 改 `bytes.replace`（C 实现）；`analyze_es` 两遍循环每 4096 个 NAL 检查取消。
- R3-P2-10：tshark 端口/时间数值解析改走安全转换（`_to_int`/`_to_float`），单行坏值不再杀死整段提取。
- R3-P2-11：写操作遇 `database is locked` 有限重试（3 次指数退避，总等待约 1.5 秒）；`_update_active`/`_mark_failed` 同样重试；health 暴露 `db_locked_count`。
- R3-P2-12：启动期 `init_db()` 磁盘满时记明确日志并以 degraded 状态启动，不再直接退出；health 带 `db_startup_error`。
- R3-P2-13：AI 流式循环加总时长上限（自 open 起 300 秒）与空闲上限（60 秒无 `data:` 行即中断），按现有“模型连接中断”口径报错。
- R3-P2-14：普通上传磁盘满返 507“剩余空间不足以保存上传文件，释放空间后可重试”，与断点续传同口径。
- R3-P2-15：TCP 32 位序号回绕按首段序号做有符号展开重组，跨回绕点记 `tcp_seq_wrapped` 进 media_limits（同一方向序号跨度 < 2³¹ 的假设）。
- R3-P2-01：无 To-Tag 的非 1xx 终态响应被并入已有终态的腿时，在该 Dialog 与会话 notes 里记一条提示（拒绝不再静默消失）。
- R3-P2-03：Dialog 行注明“共享报文的重传只记首腿”，后腿重传数为 0 不代表无重传（记进 Dialog 与会话 notes）。
- R3-P2-18：`extract_fields` 回退分支降级时记一条带 task_id 的警告日志。
- R3-P2-21：`bench-100mb.py` 去掉 docstring 里不存在的 `--python` 选项；系统解释器缺依赖时 extract 记 `skipped` + 原因“依赖缺失”，不再记 failed。
- 架构-②：正常退出时清理运行中任务与子进程——lifespan 补 shutdown 段（取消全部 Control → `runner.shutdown(wait=False)` → 仍 ANALYZING/排队 PENDING 的任务置 FAILED，复用启动时的僵尸清理逻辑 `_cleanup_stale_tasks`）；全程 try/except，不阻塞退出。本项只覆盖正常退出（Ctrl+C、关窗经 stdin 信号、uvicorn 停服），不覆盖 SIGKILL 场景。`runner` 支持 shutdown 后懒重建线程池。
- 架构-③：AI worker 不再跨线程传请求 Session——`services/ai.py` 在 context is None 且 db is None 时自建短生命周期 SessionLocal（用完即关），`api/ai.py` 两个 SSE worker 传 `db=None`；签名保持兼容。

后端（性能与架构）：

- R3-P1-06：SIP/RTP 全量物化收口——`_load_sip` 返回前把内存里的 `info.body` 截断到与入库一致的 20,000 字节（`SIP_BODY_KEEP_BYTES`）；`_run` 在 `_backfill_session_links` 返回后预先算好下游瘦身输入再 `del sip_msgs`，SIP 峰值不再与 RTP 峰值重叠。终版前不做流式重构；发布说明保留“大抓包内存占用较高”的已知限制。
- R3-P1-07：纯 Python 阶段取消检查点——新增 `_PeriodicCheckpoint`（每 2,000 条或每 1 秒），接在 `_load_sip` 循环（进度 30%→44%）、报文索引扫描（15%→29%）、`build_dialogs`/`build_sessions` 前后、`_analyze_rtp` 的 UDP 解析/分组/TCP 方向/到达时间修正循环与逐流保存循环（60%→74%）；取消不再等整段跑完（20,000 条 SIP 实测 6.41 秒、100,000 条外推约 32 秒且进度静止的问题由此缓解）。
- R3-P1-08：`call_id`/`session_id` 复合索引——补 `ix_packet_task_callid (task_id, call_id)`、`ix_packet_task_session (task_id, session_id)`，`SipMessage` 补 `ix_sip_task_dialog (task_id, dialog_id)`；`ensure_indexes` 会给旧库补建；EXPLAIN QUERY PLAN 实测（3 任务 × 500 行 + ANALYZE）三条查询均走新覆盖索引，不再扫全任务逐行过滤。
- R3-P1-09（后端）：会话 SIP / 时间线分页——`session_sip` 加 `page`/`page_size`（上限 500，与前端 `MESSAGE_ROW_LIMIT` 封顶对齐，默认前 500 条）；`session_timeline` 默认 30 条，`page`/`page_size` 分页追加；响应带 `total`/`page`/`page_size`；会话导出（`/report`）保持全量。
- R3-P1-10：报文详情 PDML 缓存与回退标注——`_build_layers` 的 PDML 结果按 `(task_id, packet_number)` 做进程内 LRU 缓存（上限 128 条，只缓存解析成功的非空结果，返回深拷贝）；`extract_raw_packet_at` 上报是否走了回退，无偏移回退全量扫描时 `PacketDetail.raw_note` 标注“无偏移回退全量扫描”，引导重分析一次拿到偏移。
- R3-P1-11：码率序列封顶降采样——`task_metrics`/`session_metrics` 加 `max_points` 参数（默认 1,200 点/流，上限 10,000），超限按时间桶聚合（桶内时间与值的均值）降采样，响应带 `downsampled` 标志；`session_metrics` 限流数 12 条（与 `task_metrics` 同口径），超限且未用 `stream_id` 筛选时报 422 提示按流筛选。
- 架构-①（后端）：时间戳 UTC 带 Z 序列化——一处公共口径 `core.timeutil.utc_iso_z` + `schemas/task.py` 的 `UtcDateTime`，覆盖 `TaskBrief.created_at`、`TaskDetail.started_at`/`completed_at`、`FileInfo.capture_start`/`capture_end`；`api/comparisons.py` 的指纹 `completed_at` 与快照 `created_at` 走同一口径；导出 JSON 载荷与保留策略的 purge 标记同步收尾；全仓不再有裸 `isoformat()` 调用点（审计日志的 `time` 本身带 `+00:00`，不在此列）。

前端：

- R3-P2-04：`askConfirm` 单槽位守卫——已有待结算的确认时，第二次并发调用直接按取消结算（返回已 `resolve(false)` 的 Promise），不再覆盖第一次的 `resolve`；第一次仍由用户操作或加载失败 `onError` 结算。新增 `frontend/src/utils/confirmSlot.js`。
- R3-P2-05：工作台轮询放弃逻辑——`loadTask` 连续失败 5 次后停轮询并写终态文案“多次读取分析进度失败，已停止轮询，请刷新页面重试。”；404（任务已被删除）立即写“任务已被删除”并停轮询，不再每秒打无效请求。`client.js` 拦截器把 HTTP 状态挂在错误对象上（不改 message），并导出 `isTaskDeleted` 供轮询判定，message 兜底仍认后端 404 文案“任务不存在”。
- R3-P2-06：`AsyncLoadError` 配内联最小 `errorComponent`（纯文本，不依赖外部 chunk）：它的 chunk 失败时八个异步组件的失败态仍有字可看。未改回静态 import，不吃首屏余量。
- R3-P2-24：诊断页常驻“已加载 N / 共 M 条”；追加超过 1,000 条时提示改用严重度/规则筛选缩小范围。
- R3-P1-09（前端接线）：会话 SIP / 时间线按 `page`/`page_size` 取数（上限 500）；时间线默认仍 30 条，“显示全部”改为分页追加（100 条/页）。前端按 `total` 有无自动适配：有 `total` 进入分页模式，无 `total` 走本地展开、不追加；追加页用稳定键去重，0 条新增即视为已加载全部。会话 SIP 超 500 条时提示总数（会话详情与 SIP 页两处）。
- 架构-①（前端）：时间戳按 UTC 解析渲染——抽共享 `utils/time.js` 的 `utcTime`（无后缀补 `Z`、按 UTC 分量渲染），任务列表、对比趋势历史、对比详情三处展示点统一走它；全仓扫过其余 `new Date(x).toLocaleString`：设置页审计时间自带 `+00:00` 后缀、CaptureIntake 已在解析前补 `Z`，均不是同一类问题，未改。后端序列化带 `Z` 是后端项；本前端解析兼容新旧两种格式。
- M-05：窄屏键盘行为断言接入 `scripts/capture-uiux.mjs` 的 `verifyBehaviour(narrow=true)`，窄屏不再跳过：`[` 改为状态断言（`.compact` 类翻转）+ 侧栏切换按钮 `display:none`（≤1100px 侧栏已是 56px 图标态）；新增 `j`/`k` 在堆叠后会话列表里移动选中项、 `/` 聚焦后输入过滤词消息列表随之过滤（双向验证，清空后恢复）两条窄屏特有断言。本机无浏览器未实跑，须 Windows 机实跑 `capture-uiux.mjs --narrow` 后才能标完成。

打包：

- S-11(b)：`build-windows.ps1` 加 NSH 哈希链 sidecar——首次解压（zip 已验签）后立即算 `nsh.exe` SHA256 存 `build/windows/nsh.exe.sha256`（放 zip 同级目录，不放解压目录内）；后续构建先比对 sidecar，不符删缓存、从已验 zip 重解；sidecar 缺失视为“未校验”并告警、删缓存重建，不静默信任；zip 仍在且已验过时只重解、不重下。(c) 版本探针与 (d) 签名校验须 Windows 机先确认输出/签名状态，本阶段不做。
- 首屏预算披露（M-07 仲裁口径，以 `npm run budget` 为准）：首屏同步 JS 由 99.7 KB 升至 **100.0 KB**（`index` 56.1 KB + `vue` 43.9 KB，打印值一位小数）。精确值：gzip 合计 **102,382 / 102,400 字节**，距 100 KB 目标线（100×1024）还剩 **18 字节——未顶破目标，但已贴线**，下次任何静态代码增量都会顶破。补偿（指定）：若后续静态代码增量顶破 100 KB 目标，将 `WorkbenchView` 的结果瀑布区拆为异步子组件（`WorkbenchView` 本体 1,700+ 行是静态图剩余大头）；在此之前收紧后续预算，不再往首屏静态图加代码。110 KB 硬门禁未受影响（余约 10 KB）。

### 第四阶段打磨（后端线，R4-B；分支 `rem/r4-a-backend`，基底 `rem/release-final-v1.8` 910722e）

后端（对抗性复查 + R3 延后项收尾）：

- R4-B-01：TCP 序号空洞可见性——`reassemble_tcp_with_spans` 的 `info` 新增 `gap_count` / `gap_bytes`（未超 16 MiB 预算的空洞以前被静默补零，对齐扫描只返回空洞一侧的帧）；`_analyze_rtp` 据此记 `tcp_seq_gap` 进 media_limits。
- R4-B-02：RFC4571 扫描中断文案按是否找到对齐区分——无对齐时不再写“已返回扫描中断前找到的最优对齐”，改写“未找到可用对齐，该方向未确认任何媒体流”。
- R3-P1-02（M-03 收紧，未归零）：删除旧结果、提交之前用独立会话重读任务状态（同一会话重读会被删除事务快照挡住），读到 CANCELLED 就回滚、保留旧结果。残留窗口：取消恰落在删除执行期间时，它的写会被删除事务的写锁挡住、提交推迟到删除提交之后，重读看不见（已实测），彻底归零需分阶段提交/带版本号的结果写，冻结期不做。
- R3-P2-08：COMPLETED 被取消守卫挡住且 summary 已完整入库时记一条日志（结果已存库、终态保持 CANCELLED）；口径未改，终态仍是 CANCELLED。
- R3-P2-17：报文索引新增 `ix_packet_task_dstip` + `ix_packet_task_time` 复合索引；模型去掉 PacketIndex 8 处单列 `index=True`；`ensure_indexes` 先建后删（删失败只记警告）。另修一个 R3 夹具漏洞：`ensure_indexes` 在缺列时曾因 SQLite 双引号回退建出无用的表达式索引而不报错，现缺列时跳过并告警；R3 的旧库迁移测试改为先补列再建索引，并用 `index_xinfo` 断言键列全是真实列。OR 过滤仍只用 task_id 前缀（OR→UNION 不做，毫秒级收益、中等风险）。
- R3-P2-19：三遍 tshark 扫描（报文索引 / UDP RTP 抽取 / TCP 分段抽取）的耗时打进分析日志作重构基线；合并扫描本身不做。
- R3-P2-22：`auto_purge` 磁盘预算分支用本次实际释放量增量扣减，不再每删一个任务重走 DATA_DIR；任务列表一次 `selectinload(AnalysisTask.files)` 预取。
- R3-P2-23：`task_report` 四种格式导出均记耗时/行数/峰值 RSS 增量日志；分批取数或流式重建仍延后。
- R3-P2-25：`build_frame_index` 新增 `already_sorted` 标志，`analyze_stream`（唯一调用方，入口已按同一键排好序）跳过重复 `sorted`。
- R3-P2-26：`nat_topology` 瘦身查询（会话只取 7 列；每会话只取 packet_count 最大的一条流；SIP 只取带 SDP 连接地址的消息且只取用到的列），端点响应与旧全量加载逐字节一致。
- R3-P1-06 低风险收口（全量流式重构仍延后）：`_load_sip` 的 `rows` / `by_cid`、`_analyze_rtp` 的 `udp_pkts` / `udp_rtcp` / `parsed` / `groups`、TCP 每方向的 `segs` / `seg_ts` / `buf` / `seg_spans` 处理完立即释放；实测（UDP 2 万包 + 3 方向 × 20MB，独立进程峰值 RSS）：209.5 MiB → 190.0 MiB。
- 实测：后端 pytest 691 passed / 5 skipped（基线 664，新增 27 个测试；5 个 skip 仍是需 tshark 的 e2e），覆盖率 83%（基线 81.24%），ruff check 通过。新发现 P0=0、P1=0、P2=10（3 项已修复、7 项记在案，见 `GB28181-Analyzer-UX-final/review-4-backend.md`）。
### 第四阶段打磨（前端线，R4-F-01～R4-F-10；详见 `~/workspace/GB28181-Analyzer-UX-final/review-4-frontend.md`）

- R4-F-01 首屏预算留余量（最高优先级，D-07 既定补偿方向落地）：`WorkbenchView` 结果瀑布区编码/诊断/报文三块正文拆为异步子组件（只拆正文、不拆外壳，章节 id、滚动监听、章节跳转、入场 stagger 不受影响），`App.vue` 的 `ShortcutsHelp` 改为异步（不加 v-if，保留关闭时 focus 恢复分支）；均沿用既有 `asyncView` 加载中/失败态/10 秒超时。实测演进 102,382 → 101,561 → 101,330 → 101,138 → 100,143 字节；后续 F-04～F-08 的静态代码增量占回 127 字节，最终 **100,343 字节**（`index` 55,405 + `vue` 44,938），距 100 KB 目标（102,400）余 **2,057 字节**，距 110 KB 硬门禁余 12,297 字节，≥1 KB 余量目标达成。口径仍以 `npm run budget` 为准。
- R4-F-02 设置页同路由深链：`SettingsView` 只在 `onMounted` 读一次 `route.query.tab`，在设置页内再跳 `/settings?tab=…` 时组件复用不重挂载、tab 切不过去；抽 `applyTabFromQuery` 供挂载与 `watch(() => route.query.tab)` 共用，非法值仍忽略、缺失值仍默认。tab 点击本身不写回 URL（刷新丢 tab），属后续增强，本轮未做。
- R4-F-03 `session_metrics` 422 后自动取前 12 条降级展示（复审延后项；原只有“重试”，重试会原样再 422）：新增 `utils/sessionMetrics.js`（`loadSessionMetrics`）；`client.js` 的 `sessionMetrics` 接受 `stream_id` 参数（`URLSearchParams` 可重复参数写法，与 `taskMetrics` 同口径）；超限时降级提示“该会话共 N 条媒体流，单次最多返回 12 条，此处仅展示前 12 条”。流选择器作为备选方案未做。
- R4-F-04 报文列表 50k 大窗口加载提示（R3-P2-16）：`PacketsView` 加载态补“单次最多读取 50,000 行，大任务可能需要几秒。”（仅非嵌入视图；嵌入只取 8 行不显示）。分段预取（先取 5,000 行再后台补齐）改动面大，留后续。
- R4-F-05 诊断页 R3-P2-24 挂载复核：新增挂载实测，证实“已加载 N / 共 M 条”真实生效（首屏 200/2500 → 点加载更多 → 400/2500；追加到 1,200 条以上时出现“改用筛选”提示）。
- R4-F-06 `pickErrorMessage` 硬化：R3-P1-01 落地后后端错误一律是 `{error, status, code}` 或 `{"detail": 字符串}`，422/404/500/507 都已走到可读中文；缺口只剩代理层/中间件返回纯文本错误体时取不到字段、回退到英文 axios 文案。补两处：短中文纯文本直接展示；英文纯文本按状态码兜底（400/422 请求参数有误、404 请求的资源不存在、500 服务内部错误、507 存储空间不足）。
- R4-F-07 轮询停轮断言收紧：`workbenchPoll.test.js` 旧断言只查“该行之后的文件任意位置含 stopPoll”，改为分支内 200/250 字符窗口断言，并补世代号守门断言；复核结论（代码走查 + 断言）：5 次停轮、404 立停并写“任务已被删除”、世代号守门续约均正确。`WorkbenchView` 挂载实测未做（挂载需全套 api/pinia/图表），见报告。
- R4-F-08 三处 `askConfirm` 同款单槽位守卫（R3-P2-04 同类）：`OnboardingView`、`SettingsView`、`TasksView` 的 `askConfirm` 仍是单变量 `let confirmResolve` 写法，第二次并发调用会覆盖第一次的 resolve、第一次 Promise 永远挂起；统一换成 `createConfirmSlot`（第二次直接按取消结算）。
- R4-F-09（记在案未修，P2）：`InsightView` 的 `stagesTotal` 按原始 `verdict.stages.length` 计，而 `stages` 经 `normalizeStage` 过滤无效项；部分滤掉时余数可能多算被滤掉的条数（罕见畸形数据边缘情形）。
- R4-F-10 `capture-uiux.mjs` 窄屏收尾崩溃：`behaviour = await verifyBehaviour(...)` 未声明，ESM 严格模式下抛 ReferenceError，采集在键盘断言全部通过后退出码 1，`capture-report.json` 未写出，盘上留的是旧 worktree 的陈旧报告。改为 `const` 声明后重跑 EXIT=0：16 张 390px 截图 `overflow` 全 false（`scrollWidth=390`）、19 项窄屏键盘断言全 PASS、红按钮 0 个；超宽元素（工作台/报文/任务表、SIP 时序图、会话梯形图）均在各自的横向滚动容器内（`.card-body/.sec-body overflow-x:auto`、时序图容器、`.ladder-scroll overflow:auto`），不构成页面级溢出。截图与报告已刷新归档 `docs/screenshots/uiux/v17-narrow/`。
- 第四阶段前端测试实测：ESLint 0 错误 0 警告；`vite build` 通过（10.96 秒）；`npm run budget` 100,343 字节（见上）；Vitest 全量 **316 passed / 39 文件**（R3 基线 282 passed / 35 文件，本轮新增 34 例）。
### 第五阶段打磨（前端，R5-F-01～R5-F-05；分支 `rem/r5-b-frontend`）

- R5-F-01 会话诊断 `page_size` 静默丢弃：`client.js` 的 `sessionDiagnostics` 是一元签名，`SessionDetailView` 传的 `{ page_size: 200 }` 被丢掉，实际只取后端默认 50 条；改为与 `sessionSip`/`sessionTimeline` 同口径的 `(id, params)`。新增 `sessionDiagnostics.test.js`，断言 `page_size: 200` 真的发到请求上。
- R5-F-02 `App.vue` 的 `AsyncLoadErrorComp` 自身无失败态：它是 `AiPanel` 与 `ShortcutsHelp` 的 `errorComponent`，自身却是裸 `defineAsyncComponent`（无 `errorComponent`、无 `timeout`），chunk 一旦失败两个面板的失败态全都渲染不出来；配与 `WorkbenchView` 同款的内联最小失败态（纯文本，不依赖外部 chunk）与 10 秒超时，不改回静态 import。源码断言见 `asyncComponents.test.js`。
- R5-F-03 `BackButton` 无失败态：`WorkbenchView` 的 `BackButton` 是裸异步组件，chunk 失败时面包屑区域静默留白；配 `errorComponent: AsyncLoadErrorComp` 与 `timeout: 10000`（与 `asyncView` 同口径），不改回静态 import。源码断言见 `asyncComponents.test.js`。
- R5-F-04 懒加载路由 chunk 失败无反馈：全仓无 `router.onError`，12 条懒加载路由 chunk 加载失败时导航静默拒绝、页面无反馈；`router/index.js` 新增 `router.onError`，`isChunkLoadError` 按动态 import / chunk 失败文案识别，命中时在 body 挂一次性固定横幅（`role="alert"`，文案与 `AsyncLoadError` 同款）并附刷新页面按钮，非 chunk 错误不处理。新增 `routerChunkError.test.js`（12 例：分类、横幅文案、刷新入口、去重、非 chunk 错误不弹）。
- R5-F-05 设置页 `tab` 缺失不回默认：`applyTabFromQuery` 在 `tab` 缺失时什么都不做，同路由跳裸 `/settings` 时分区保持上一次而非回到默认；选方案 (a)，`tab` 缺失时显式置 `activeTab = 'interface'`，非法值仍忽略、保持当前分区不动。`settingsDeepLink.test.js` 补同路由跳裸 URL 用例。
- 第五阶段前端测试实测：ESLint 0 错误 0 警告；`vite build` 通过（10.79 秒）；`npm run budget` **100,772 字节**（`index` 55,834 + `vue` 44,938），较第四阶段末 100,343 增加 429 字节（`router.onError` 横幅逻辑与三处异步失败态接线），距 100 KB 目标（102,400）余 **1,628 字节**，距 110 KB 硬门禁余 11,868 字节，未顶破 100 KB 目标，无需 D-07 补偿披露；Vitest 全量 **333 passed / 41 文件**（基线 316 passed / 39 文件，本轮新增 17 例）。R4-F-09（阶段余数多算）维持记在案不重写。
### 第四阶段打磨（R4，打包链路复验，分支 `rem/r4-c-packaging`）

- R4-P-01（P0）：`build-windows.ps1` 的 `param` 块在 `[switch] $BrowserOnly` 后缺逗号，PowerShell 解析器报 `Missing ')' in function parameter list`，脚本完全无法运行——`windows.yml` CI、`build-installer.ps1`（`-StageOnly`）与本地构建全堵。缺失自 `2ff36e3` 加 `-StageOnly` 时引入；PowerShell 7.4.6 解析器实测确认修复前失败、修复后通过。
- S-11(c) 版本探针（R4-P-02）：`build-windows.ps1` 在调用 `nsh package` 前加警告级探针，`nsh --version` 输出含 `0.7.1` 即通过，否则只告警不阻断；输出格式尚未在真机核实（VM 内无可执行的 `nsh.exe`，只从官方 zip 解出的 `nsh.exe` 字符串里见到 `nsh 0.7.1 (f78eace)` 与 `--version` 选项），真机确认输出格式后收紧为硬断言。
- S-11(d) 签名校验已证伪：官方 0.7.1 `nsh.exe` 的 PE 证书表为空（未签名），Authenticode 校验此路不通，无需再上真机确认签名状态。
- R4-P-04（P2）：`scripts/smoke-windows.py` 的 `expect_ready` 超时报错写“15 秒内未启动”，实际 deadline 是 14 秒，文案已改回 14 秒。
- R4-P-03（P1，文档）：`docs/WINDOWS.md` 安装器小节曾写“发布页同时提供 `*-setup.exe`”，与现状不符——`release.yml` 不发布安装器（W-04 故意未接线），本版安装器须在 Windows 开发机本地生成；另“开始菜单与桌面图标可选”不准确，开始菜单图标固定创建、只有桌面图标可选。两处措辞已修正。

### 第五阶段打磨（后端，R5-B；分支 `rem/r5-a-backend`，基底 `rem/release-final-v1.8` 7e61b23）

- R5-B-01（P1）：RFC4571 内层帧循环加取消检查点——`parse_rfc4571_streams` 内层 `while` 全程无检查点，外层每 1,024 偏移的检查点在 2,000,000 帧次预算耗尽前轮不到（10MB 全异 SSRC 缓冲无取消约 11.47 秒才响应）。现按 `frame_ops` 每 65,536 调一次 `checkpoint()`，0.5 秒后取消 < 3 秒内中断（回归测试断言）。
- R5-B-02（P2）：PDML 缓存键加入文件身份——`_build_layers` 键 `(task_id, packet_number)` 不含文件信息，触发面：同一任务换文件重分析后点开报文详情，仍返回旧文件的协议树。现键为 `(task_id, path, packet_number, 大小/mtime 指纹)`：换路径与同路径覆写都失效重扫，stat 失败时退化到只含路径的键。
- R5-B-03（P2）：`_load_sip` 坏值行记 None 并计数进诊断——`meta` 构造的 `int(r[3] or r[4])` / `float(r[1])` 在 `try` 之外，坏值行被 `continue` 静默丢弃、无计数。现改走 `capture._to_int` / `_to_float`（与 `extract_*` 同口径的容错转换）：端口坏值记 `None`、行保留（udp/tcp 两列各试一次）；帧号/时间戳是定位与排序依据，坏值只能跳过该行，计数经 `counters` 由 `_run` 第 7 步记入 `limits` → CAP-001 诊断，另记一条带任务号的警告日志。
- R5-B-04（P2）：TCP 回绕标志去到达顺序依赖——`wrapped` 旧判定“展开值 ≥ 2^32”只在首段（anchor）取自回绕前才成立，回绕后的段先到时漏报。现跟踪展开后起始序号的 min/max，`floor(min/2^32) != floor(max/2^32)` 即窗口内含回绕点，两种到达顺序结果一致。
- R5-B-05（P2）：`session_metrics` 对不存在的会话返回 404——此前返回 200 空列表，与同文件 `session_sip` 的 404 不一致。现加同款 `db.get` + 404 守卫。只修这一处；`task_metrics` / `session_media` 同款旧模式未动，见“已知限制”。
- R5-B-06（P2）：报告 MD/HTML 正文时间补 `' UTC'` 后缀——`_time` 此前裸 `strftime('%Y-%m-%d %H:%M:%S')` 无时区标注，JSON 分支已走 `utc_iso_z` 带 Z。核查：无现有测试断言旧格式，无需同步更新。
- R5-B-07（P2）：`analyze_stream` 各 O(n) 循环加取消检查点——去重/乱序/缺口/到达间隔循环与 `unwrap_sequences`、`compute_jitter`、`_bitrate_series`、`_detect_ts_anomalies`、`build_frame_index` 全程零 `checkpoint()`，单流 20 万包 1.60 秒不可取消。现本地一份 `_PeriodicCheckpoint`（parsers 层不反向依赖 services）：每 8,192 次 tick 调一次 `checkpoint()`；单次迭代微秒级，8,192 次约 8 毫秒，故不用 services 版的 1 秒时间分支。开销实测：20 万包单流中位数 1.56 秒 → 1.72 秒（+10%，adversarial 形状；常规包量按比例可忽略）。回归测试：单流 20 万包 + 0.5 秒后 cancel，断言抛 `Cancelled` 且耗时 < 1.0 秒。
- 实测：后端 pytest **701 passed / 5 skipped**（R4 基线 691 passed / 5 skipped，本轮新增 10 个测试；5 个 skip 仍是需 tshark 的 e2e），覆盖率 **84%**（R4 基线 83%），`ruff check app tests` 通过，`py_compile` 全量通过。
- 峰值 RSS 走查重测：同一名义负载（UDP 2 万包 + 3 方向 × 20MB）独立进程两次峰值 RSS 为 **272.3 / 272.2 MiB**，与 R4 的 190.0 MiB 是不同负载形状/探针下的数字，不直接可比，不作回归判定；R4 数字不动，见“已知限制”的限定措辞。

### 第五阶段打磨（打包与发版，分支 `rem/r5-c-packaging`，基底 `rem/release-final-v1.8` 7e61b23）

- D-01 保持现状：`windows.yml` 的验收步每次构建都跑 `choco install wireshark`（未钉版本），不改只在打 tag 时跑。
- D-02 覆盖口径：重分析覆盖旧结果，不可撤销——确认框现写“旧的分析结果将被覆盖。此操作不可撤销”（`TasksView` / `WorkbenchView`）；取消恰落在删除执行期间仍可能丢失旧结果，见“已知限制”。
- D-03 默认值不变：保留策略 5 个任务 / 7 天 / 2 GiB（`KEEP_TASKS=5`、`KEEP_DAYS=7`、`DISK_BUDGET_MB=2048`）。
- 安装器本版不进 Release：`release.yml` 不发布 `*-setup.exe`，安装器仅在 Windows 开发机本地生成（见 `docs/RELEASE.md` §3、§4 清单）；W-04/W-16 接线待 W-12 真机通过后再做。
- PowerShell 语法检查已接进 `windows.yml`（R4-P-01 的教训）：checkout 之后、setup-python 之前新增一步（`shell: pwsh`），对 `scripts/*.ps1` 跑 `Parser::ParseFile`，只做语法解析、不执行脚本，有错即失败。注意：本机无 pwsh，该步未实跑；首次真实运行是打 tag 的 CI，失败方向是 fail-closed——有错会堵住发布，不会静默放行。
- 另收：`ci.yml` 的 tag 触发收紧为 `v[0-9]+.[0-9]+.[0-9]+`（与 `release.yml` 一致）；`windows.yml` 构建便携包步补显式 `shell: pwsh`；版本号同步点数修正为 7 处（见上节）；发版程序性门禁：打 tag 后先确认 `ci.yml` 在该 tag 上全绿再对外宣布下载链接，若红按 `docs/RELEASE.md` §5 失败流程撤回（`release.yml` 本身未改）。

### 已知限制（终版仍保留，见发布检查单）

- 多 Dialog 端到端：构造种子测试通过，但真实分叉抓包验收未做（须主人用真实分叉抓包验证）；e2e 固定断言（`session_count == 1` 等）在本机因无 tshark 全部跳过，须 Windows 机复跑。
- 大抓包流式化未做：SIP/RTP 仍有全量物化残留（`_load_sip` 的 `out`、`_analyze_rtp` 全量分组、`dump_tcp_segments` 全量字典）；227 MiB 量级抓包峰值内存无新增实测，发布说明保留“大抓包内存占用较高”的已知限制。第四阶段低风险收口实测：合成负载（UDP 2 万包 + 3 方向 × 20MB）峰值 RSS 209.5 → 190.0 MiB（−9.3%）——合成负载、形状有关，不作通用基线；第五轮走查重测同一名义负载为 272.3 / 272.2 MiB，负载形状/探针不同，不直接可比、不作回归判定。全量流式重构仍延后。
- 干净 Windows 首跑、大抓包基准、verdict hero 真实数据目视、逐屏对比度实测、390px 逐页目视、Docker 实跑、RTCP 打开耗时数据均未在本机验证，须在用户 Windows 机按发布检查单逐项验证。
- 深色下品牌红 `--brand`（#d6232a）：已核对全仓，品牌红从不用作正文色——唯一大面积用法是 `.btn.brand` 底色配白字（对比度 5.08:1，过 AA），其余只作边框/渐变/装饰；引用的约 3.2:1 是红字配深色 `--surface` 的假想组合，实际不存在。token 保持不变。
- `purge_preview` 的预测是“下次触发时”的口径：刚完成的任务本次不删，但下次自动清理触发时仍会删，所以预测为“将被清理”是正确的，不是口径差；设置页已有 D-06 提示说明这一点。
- NSH 缓存残留：解压目录校验方式为 zip 哈希 + 解压后 sidecar 哈希链（`build/windows/nsh.exe.sha256`）+ 版本探针（警告级，期望输出含 0.7.1，输出格式待真机确认后收紧为硬断言）；(d) Authenticode 签名校验已证伪——官方 0.7.1 `nsh.exe` 无证书表（未签名），此路不通；(a) 官方哈希写死仍不可行（官方未公布）。
- 取消窗口期残留（R3-P1-02 / M-03）：取消若恰落在删除提交的瞬间，旧结果可能丢失，需重新分析恢复（源文件不受影响）。第四阶段已收紧：删除提交前用独立会话重读任务状态，读到 CANCELLED 就回滚、保留旧结果；残留窗口只剩“取消恰落在删除执行期间”（取消的写会被删除事务的写锁挡住，已实测）。彻底归零需分阶段提交/带版本号的结果写，终版前不动。不要把 B-06a 写成“已解决取消丢旧结果”。
- `task_metrics` / `session_media` 对不存在的任务/会话仍返回 200 空列表（R5-B-05 只修了 `session_metrics` 一处），与 `session_sip` 的 404 不一致，待后续统一。
- 首屏预算余量：100,772 字节（`index` 55,834 + `vue` 44,938），距 100 KB 目标余 1,628 字节，距 110 KB 硬门禁余 11,868 字节；预算口径见上节 D-07。
- 首轮评审跟进修复（S-01/S-02/S-03/S-04/S-06）：分叉 486 腿结束原因由“抓包结束”改为“被拒绝”，不再附带假的抓包截断警告（单 Dialog 纯 486 同理）；采样命中但无成流时报告写“部分 TCP 方向取样截断（未形成完整媒体流）”而非“共 0 条流”；`KEEP_TASKS=0` 两处注释改写为新口径（刚完成的任务本次不删、下次触发仍会删）；NSH 缓存 zip 被删后删缓存重下（原只在 zip 仍在时复核）；工作台六个异步组件补加载失败态（失败提示 + 刷新按钮）与 10 秒超时。

## [1.7.0] - 2026-11-30

### v1.7 极端性能与交付闭环

- 原始报文改为定高虚拟列表：一次加载最多 50,000 行、只渲染可视区 ±10 行；J/K/↑/↓、Enter、选中态与详情联动保留。50,000 行基准 60.8 FPS、17 个行节点 / 327 个整页节点。
- SIP 长会话窗口化：超过 500 条时渲染窗口封顶 120 条，保留分页、缩放/平移与跳原始帧；5,000 条基准 60.8 FPS、120 hit / 863 SVG 节点，翻页约 305 ms；消息明细表限制前 500 行。
- 新增单文件脱敏离线 HTML 报告：内联 CSS/JS/SIP 梯形图 SVG，默认隐藏 IP 与 20 位设备编码，认证/密码字段始终移除；所有动态文本转义、无外部资源、1 MB 上限自动截断并注明。代表性报告 13,982 字节。
- 新增 100 MB PCAP 基准脚本与手动 workflow；本机无 TShark 时如实标记 extract skipped，Python RTP 统计/帧索引 0.41 s（74,051 帧，约 180,667 包/秒）。
- 首屏同步 JS 108.3 KB，保留 110 KB 门禁（≤100 KB 目标未达成，原因与后续压缩计划见 PR/docs）。

### v1.6 协议深度与排障可视化

- TCP 帧级时间对齐：TCP 分段记录捕获时间，RFC4571 帧映射首个分段；新增 RTP/PS 帧索引（帧号、抓包时间、RTP 序号/时基、关键帧），媒体页曲线与视频双向定位，无索引优雅降级。
- NAT / SDP 拓扑：只读 `/tasks/:id/nat-topology` 与 `NatTopology.vue`，实线/虚线对照实际 RTP 与 SDP 声明，标出 IP/端口 mismatch 与 NAT 出口；接入洞察与会话详情，支持键盘、文本替代与双主题。
- 跨抓包候选配对：只读 `/comparisons/candidates`，按 ±3 秒时间窗 + SSRC / SDP y= / Payload Type / 设备通道打分；候选默认不绑定，工程师确认后以 `confirmed_pairs` 写入快照。

### v1.5 视觉降噪与前端底座

- 品牌红收敛到 Logo 与唯一主 CTA，常规数据/交互/焦点统一精密钢蓝，新增 `--color-*` 语义令牌并保留旧令牌别名；修正 `--space-7/8` 阶梯倒挂，深色 Bento 面板改用 7% 白线 + 两档灰阶。
- 全局 CSS 入口 4 → 3，`desktop-workspace.css` 合并进 `theme.css`，`insight.css` 下沉到视图 scoped 样式，`verdict.css`/`workstation.css` 按使用方 scoped 加载；字体栈只由 `tokens.css` 导出。
- 新增 `useShortcuts`（Esc 分层关闭、`[`/`]`、Ctrl+1~5、`/`、J/K、Enter 跳转、`?` 速查）；ConfirmDialog 统一为 `role="dialog"` 并置于 AI 抽屉之上；底部状态栏加入快捷键入口。
- 新增 `scripts/capture-uiux.mjs` 与隔离合成数据种子，覆盖工作台/总览/SIP 双主题截图、横向溢出、红色 CTA 计数与键盘行为断言；修复结果页固定导航 12px 横向溢出。

> 注：以下为 v1.7.0 发布时的走查整改记录（原 `[Unreleased]` 节并入此处）；其中 B-01（Dialog 端到端）、B-03（缓存版本号）、F-06（设置页深链）三项已在 v1.8.0 修掉，见上节。

### v1.7 走查整改（第二轮）

- 报告：认证头家族（Authorization / Proxy-Authorization / WWW-Authenticate / Proxy-Authenticate / Authentication-Info / Proxy-Authentication-Info 及同类）在四组开关下无条件移除，含行内 `=` 与 Bearer 空格值；IPv4 紧邻扩展名、裸 IPv6:端口、IPv4/IPv6 CIDR 均按 `ipaddress` 校验后替换，时间文本不误判。
- 媒体：折线事件缺 `value` 时按点击像素反算时间并吸附最近采样，两点之间点击也可定位；截断索引超出覆盖范围返回 `out_of_range`，不画错误标线、不吸附末帧。
- 拓扑：唯一实线必须来自实际五元组；SDP 声明端到 NAT 的推断路径改虚线并标证据等级；控制线与推断/实线段均可键盘操作。
- 报文：跨页深链先加载目标页，50,200 条下 `#50100` 可见，J/K 正确步进到 `#50101` / `#50100`；筛选/倒序由页码函数与测试覆盖。
- 基准：`bench-ui.mjs` 实测顶部/中段/底部报文行数、SIP 120 热区，超限非零退出并接入前端 CI job。
- 媒体视频方向：`videoLinkForTime` 单测覆盖播放时间回拖、同帧去重与跨流保护；截图与默认脱敏离线样本随附 `docs/screenshots/uiux/v17`、`docs/samples/v17-offline-report-redacted.html`。

### v1.7 走查整改（产品走查 P0/P1）

- 报告：默认脱敏；IP 改为稳定的 `EP-A`/`EP-B` 端点标签，双向 SIP 箭头与媒体源/目的可区分；IPv6 经 `ipaddress` 严格校验（含压缩与 `[addr]:port`）；认证/密码字段在任何开关组合下移除；每条返回路径重新核对 UTF-8 字节数，超 1,000,000 字节时阶梯裁剪并以可读最小骨架兜底、明确标注截断。
- 媒体：曲线线与标记点可点击，透明命中层兼容 Edge；曲线绝对时间与帧索引相对 `capture_ts` 按流起点换算；无索引/无视频/索引截断均有明确降级文案。
- 拓扑：实线仅限完整 RTP 五元组；NAT 只在 SDP 私网 + 实际源公网时推断；声明与观察分列；证据不足用中性色；节点与连线支持 Tab + Enter/Space。
- 跨抓包候选：±3 秒窗口先对齐抓包绝对起点，缺起点直接返回空候选；只有精确 Call-ID/设备通道可自动对齐，启发式候选必须人工确认。
- 键盘与列表：Ctrl+1~5 在编辑区与 IME 组合输入中不生效；深链定位先滚动再聚焦，目标行进入视口并显示详情，J/K 与方向键从该行继续。
- 性能门禁：100MB 基准 `--require-extract`/`--max-seconds` 显式失败并接入 CI；虚拟窗口与长 SIP 窗口上限成为自动断言。
- 回归：后端 524 passed / 8 skipped，前端 203 passed，首屏 JS 108.4 KB（预算 110 KB）。


- 产品走查 v1.4.6（PR #21，`docs/PRODUCT-REVIEW-v1.4.6.md`）逐项落地：P0 取消排队任务后队列容量立即释放；P1 导入前依赖指引、总览到原始证据的路径统一、会话 SIP 查询按 Dialog 隔离、会话级导出；P2 视觉收敛与大抓包基准观测。首屏 106.6 / 110 KB，前端测试 183 项通过。
- 第三轮 code review 发版拦截与次要问题修复：B1——`TaskRunner.submit` 的 `add_done_callback` 移出锁外（已完成 Future 的回调会同步触发，持锁挂回调会死锁），补 200 次瞬间返回提交/取消回归用例；S1——会话 SIP 兜底分支只补入无 To-Tag 的请求，100 Trying 不再串入两场会话（测试补帧 22）；S2——深色/对比度措辞收紧为实际工作；S3——工作台重试只在统计成功时清错误条，媒体三段失败各记各的 key；M1——删会话导出死代码分支，注释 400 改 422；M2——冒烟脚本 `max()` 前过滤 `packet_id` 为 None 的报文；M5——CHANGELOG 的 Dialog 隔离条目改为“修复（查询层）”；M3——RTCP 区展示 `elapsed_ms` 打开耗时。M4（分块加载源码文本断言）保持现状，未补 jsdom 挂载级用例。首屏 106.7 / 110 KB，前端测试 183 项通过；后端 pytest 须在 Windows 开发机复跑（含 B1 新回归用例）。
- 修复：取消排队任务后队列容量不释放（P0，单 worker 运行 1 个任务、另 7 个排队任务全部取消后内部仍登记 8 个任务，新提交与重试均失败）。现统一处理 Future 完成与取消后的登记清理（done 回调兜底、取消成功立即释放、`_run` 的 `finally` 保留），清理时核对 Future 身份，避免旧回调影响重提交的任务；API 层取消排队任务后也立即释放 `_running` 占位，重试不再报 409。重复取消已取消的排队任务第二次 `runner.cancel` 现返回 False（原来登记泄漏在位返回 True，无现有测试依赖旧返回值）。
- 缺少 TShark 时在首页导入按钮旁给出可执行指引（去设置 · 运行依赖配置 TShark 或一键安装，附重新检查），已导入文件配置完成后可直接分析；FFmpeg 缺失提示只放在视频重建处，不挡信令与报文分析入口。
- 任务总览改为分块加载：诊断随第一批返回、媒体与趋势随后加载；任一非关键查询失败只影响对应板块，可单独重试，诊断与可用证据仍可查看（总览 overview 仍是 verdict hero 唯一结论来源，保持整页报错 + 重试）。会话页新增粘性会话/帧标识条；从原始报文返回后恢复原会话、帧号与滚动位置（不改路由与 URL，深链守卫语义不变）。
- 修复（查询层）：会话 SIP 查询改为按 Dialog 隔离，同一 Call-ID 分叉时各 Dialog 的独有报文不再串入另一场会话；`/sip`、`/timeline`、会话导出三处共用同一证据范围，`/sip` 每条报文带 `dialog_id`。注意：真实分叉抓包目前不会在库里产生两个 Dialog（见“已知未做”）。
- 新增：会话级导出 `GET /api/v1/sessions/{session_id}/report`（md/json），载明会话身份、结论、证据级别、原始帧号与抓包观察范围；只含结构化字段，不带原始报文头。DeepSeek 会诊在入口、选择页与发送确认页均明示任务级范围（覆盖整个任务全部会话）。
- 报文量趋势从首页移到历史页；SIP 与报文页改用紧凑表格；深色首页/任务总览/会话页目视抽查通过，键盘 Tab 顺序已验证；逐屏对比度逐项测量仍未做。
- 新增：RTCP 证据接口响应带 `elapsed_ms` 打开耗时并记日志，用于大抓包基准观测。扩展：最终 ZIP 发布验收增加「导入示例 → 分析 → 结论 → 帧证据 → 导出报告」链路（`--analyze-sample`），Windows 工作流新增独立验收步骤（先装 Wireshark 再跑链路）。
- 前端视觉重写（分支 `rem/ux-visual-redesign`）：洞察页 verdict hero + 根因链 stepper + 5 阶段速览收进首屏第一视觉单元，工作台只留一行结论条加跳转、诊断页顶部收敛为计数条加链回洞察（F1 落地）；视觉系统重做 token（字阶 / 间距 / 阴影，明暗双主题，状态色语义不变）、App 外壳（设置入口只留顶栏）、共享空 / 加载 / 错误态；AI 会诊入口改成“请专家看一眼”，会诊状态芯片挂在结论区，无 Key 不卡人；只改 `frontend/`，无新依赖，首屏 105.0 / 110 KB，前端测试 150 项通过。未做：阶段内真实包数进度（需后端下发已处理包数）、深色主题逐屏目视与对比度审计。
- 合并 main（12 提交，至 1e4f3c1）：合入 SIP-004/SIP-006/SDP-002 规则重校准、根因链共享渲染、阶段状态语义统一、link verdict、SIP-001 短抓包防护、黑屏诊断补全、工作台共享指标阈值、指标判定语义集中化等；4 文件 6 处冲突已解（取消任务补队列撤队、删除任务合入清理中登记与审计、Packet 索引两边全留、根因链改走共享 RootCauseChain 组件），两边改动均保留；洞察页以 :deep 样式复刻 stepper 呈现，insight.css 里孤儿的 .ins-rc-chain/.ins-rc-stepper/.ins-rc-node/.ins-rc-next 规则已清理。
- 新增「智能洞察」页：一眼结论、根因链与 5 阶段结论集中展示，可直接进入证据页或发起 AI 会诊。
- 分析结果新增 `verdict`、`root_cause` 与分阶段结论；AI 上下文以本地结论开头，要求交叉复核而非重新猜测。
- Markdown / JSON 报告在最前面输出一眼结论、根因链、阶段表与行动建议，与页面同源同口径。
- 分析引擎提效：移除 tshark 全文件二次扫描；hex 载荷解码、RTCP SR 索引、SIP/指标批量写入、PS/ES 单扫描与起始码快查找。
- 可靠性：TShark 静默阻塞 watchdog、worker 前置异常兜底、AI 断连取消上游、存储清理两阶段隔离与恢复、续传上传遵守大小上限。
- 前端设计框架收敛：统一 token、err-box、badge、空状态、KPI 与焦点样式；修复 ≤900px 顶栏失效和未定义 CSS 变量。
- SIP 时序支持分页与方向键导航，屏幕阅读器可访问；会话详情改为分面板容错，单个请求失败不再清空整页。
- FastAPI 启动迁移到 lifespan，弃用警告清零；npm 依赖审计加入 CI 与发布清单。
- 体验走查迭代（P0 安全与数据保护）：自动清理默认保留原始抓包，清理前任务列表给出“将被清理”预告与首次告知，purge / delete-all 写审计日志（`GET /storage/audit` 可查）；深链无 `?task` 时跳任务选择空态、非法 id 给明确错误，会话详情页纳入守卫，顶栏不再显示旧任务；对外监听且未显式配置 `ALLOWED_HOSTS` 时默认拒绝启动（`GB28181_ALLOW_EXTERNAL=1` 可显式放行），设置页与日志给醒目警告。
- 体验走查迭代（P1 高频误触与核心流程）：取消分析与重分析加自定义确认框（替代原生 `confirm()`），重分析带行级 busy 态；分析完成后完整报告默认展开，洞察页默认展开首个异常阶段，展开态持久化；上传上限统一为后端 `MAX_UPLOAD_MB` 并由 `/health` 下发，上传前先校验再算哈希，哈希阶段有独立进度条；RTCP 接口逐行容错并返回跳过行数；SIP `Authorization` / `Proxy-Authorization` 入库前打码为 `***`，旧库数据输出时再打码一次；错误体统一 `{error, status, code}`，业务 422 改 400，报告格式改为 `Literal['md','json','csv','html']`，前端把 Pydantic 校验错误翻译成中文单行。
- 体验走查迭代（P2 体验打磨与工程债）：分页口径统一 `page/page_size`，筛选加枚举校验；rule-stats 改 SQL `GROUP BY`；补诊断与报文复合索引；SQLite 显式连接池与 `database is locked` 告警计数；重建并行度默认值统一一处；健康检查分级 `ok/degraded`（缺 tshark 即 degraded，含磁盘剩余、活跃分析数、DB 可写探测）；Origin 只信任 `TRUSTED_PROXIES` 白名单内的转发头；`CORS_ORIGINS` 含 `*` 且允许凭据时拒绝启动；`/health` 不再回显绝对路径，`/docs` 可用 `ENABLE_DOCS=0` 关闭；`reka-ui` 移除（单选组改原生实现）；SIP 时序加失败响应 / INVITE 事务 / 按会话折叠三个过滤预设；键盘行为统一（空格激活、PageUp/PageDown、跳页输入）；点击区提到 28px；诊断区 severity 与多处文案改为中文；未知路径给轻量 404 页；删 `startPolling` 死代码；AI Key 落盘风险写入 `docs/SECURITY.md`。
- 第二轮 code review 发版拦截修复：docker-compose.yml 与 Dockerfile 给后端显式配 `ALLOWED_HOSTS=backend,localhost,127.0.0.1`，`docker compose up` 不再被启动守卫拒绝；Origin 比对改为只比 scheme + 主机名、忽略端口（修掉 nginx `$host` 不带端口与浏览器 Origin 带端口的旧隐患，跨站防护未降级）；设置页审计区改走 `/api/v1/tasks/storage/audit`，失败显示明确文案不再静默隐藏；工作台“重新分析”补自定义确认与行级 busy 态；5 处后端测试按新行为更新断言（health 不再回显路径、对比列表响应加 `page/page_size`、时间倒置 422→400、转发头仅白名单内信任），并新增启动守卫与 Origin 端口用例；会话诊断与任务媒体取前 200 条并注明总数；`CaptureEvidence` 错误展示走统一错误体；`ConfirmDialog` 补焦点陷阱（ESC 只关最上层）；SipView 折叠 key 改 Call-ID + CSeq；`ALLOWED_HOSTS` 校验改为含 `*` 即拦；`audit.log` 加 5 MiB × 3 轮转；单任务删除写审计；health 磁盘告警阈值改为剩余 < 100 MB 即 degraded；`getMaxUploadMb` 缓存 5 分钟过期；purge 预告名单变化时再次提示；`ConfirmDialog` / `getMaxUploadMb` / `translateValidationDetail` 补前端单测。
- 已知未做（后续任务）：SIP 时序完整虚拟化（先用过滤预设缩小范围）；SIP/RTP 全量物化改流式分批提交（已做 `_load_sip` 分批 flush 与 `sip_rows` 及时释放）；任务缓存版本号仍取 `completed_at`（后端暂无 `revision` 字段，重分析不更新该字段时旧缓存可能误命中）。后端测试已按新行为更新、未在本机执行（无 pytest/fastapi/tshark），发布前须在 Windows 开发机跑全量 pytest；Docker 实跑启动守卫未验证（无 Docker 环境）。产品走查 v1.4.6 新增已知未做：会话 Dialog 隔离的端到端验收被上游挡住——`session_builder.py` 的 `build_dialogs` 只按 Call-ID 分组取首个 To-Tag、`analyzer.py` 按 Call-ID 回填归属，真实分叉抓包今天不会在库里产生两个 Dialog，需另立项（builder 按 To-Tag 拆分 Dialog + analyzer 按 Dialog 回填）后再由主人用真实分叉抓包验证，在此之前不要宣称“分叉串扰已修好”；大抓包基准（峰值内存、取消耗时、报文翻页、RTCP 打开耗时）未实测，RTCP 缓存与独立 worker 的决策条件见验收记录 §8.4；干净 Windows 首次启动、多会话切换/返回全流程、双会话导出结论只在 mock 数据上验证，须主人用真实抓包复核；设置页 `?tab=dependencies` 深链未做（依赖横幅目前落到 `/settings` 整页）；Windows 工作流新增步骤每次构建多一次 `choco install wireshark`（约数分钟），是否只在打 tag 时跑由主人定夺。

## [1.4.6]

- 工作台首屏提供可暂停、可逐条查看的 SIP / RTP 点播演示，最近任务前置。
- 会话页并排显示信令时序与报文检查器，支持按会话和帧号定位。DeepSeek 会诊沿用蓝色标识。
- 修正 SSRC 诊断跨会话引用和关键帧告警误报重建失败的问题。

## [1.4.3]

- 诊断详情随所选事件更新，区分已观测证据、可能原因与处置建议。
- 一次遍历汇总诊断数量，批量回写会话统计，事件与统计在同一事务提交。

## [1.4.2]

- 工作台突出抓包入口，使用 SIP 与 RTP 流程示意，统一明暗主题和诊断证据的展开反馈。
- DeepSeek 会诊使用鲸鱼标志与蓝色配色，从信令、媒体、报文和诊断页面进入时自动选取对应视角，并提供证据预览和流式追问。
- 信令回放加入单次缓动，并遵循系统减少动态效果设置。

## [1.4.1]

- Windows 桌面使用自定义品牌标题栏，统一工作台与会诊页的视觉层次。
- 设置支持通过 WinGet 安装缺失的 Wireshark 和 FFmpeg。安装期间保留工作台，退出安装后重新发现工具。
- 分析引擎每次刷新只读取一次工具配置。

## [1.4.0] - 2026-11-26

- Windows 桌面正式采用 Native Shell；Rust 启动器管理动态端口、窗口及分析子进程的退出回收。
- Windows 引擎内置 Rust Annex B 起始码扫描模块，其他运行方式保留 Python 解析路径。

- 统一 Windows 工作台的按钮和面板圆角、按钮目标尺寸、键盘焦点及页面动效。导入页保留协议流动画，移除持续移动的装饰背景，并尊重系统减少动态效果设置。
- 优化 TShark 流式读取，防止大量 stderr 堵住报文读取。保留失败尾部诊断和非零退出码，并在报文索引的末批写入前复查取消状态。
- 报文索引按流式批次写入，复用已有端点统计对象和稳定任务标识，减少每帧的临时对象构造。

- 工作台突出 DeepSeek 分析助手，信令、媒体和诊断页的按钮直接选择对应会诊视角。发送确认显示目标服务和任务摘要。
- 修复会诊生成前的状态反馈和重新分析无法返回确认的问题。流式报告可停止接收，失败后显示错误并可重试。
- DeepSeek 摘要补充可用的 RTCP 接收指标、编码及重建状态，报告优先引用证据并区分观察与待核查项。

- SIP 会话栏和报文列表加入支持鼠标与键盘的分隔条。跨页证据链接会在列表显示已定位报文。
- 协议树使用 TShark 的 PDML。字段偏移经实际抓包字节核验后，可同步高亮 HEX 和 ASCII。
- Windows 构建输出 SHA-256 文件，并提供使用系统浏览器的独立便携包。解包冒烟可验证实际抓包分析、证据字节和报告导出。

- 为全部分析页面接入铁塔红双主题、可折叠工作区导航和本地引擎状态栏。工作台使用本地铁塔线稿，外观切换可从标题栏及系统设置进入。
- SIP 页面并排显示时序与消息详情。报文查看器把报文表放在协议树与 HEX 上方，支持调整列表高度。
- 媒体页可从实际流列表选择重建视频，与码率、抖动和序号缺口趋势并排查看。诊断页增加基于任务汇总的指标。
- 报文索引采用 SQLAlchemy 批量映射写入，减少逐条构造 ORM 对象。兼容 TShark 4.6.x 的字段输出，避免索引中的 IP 和端口被重复字段覆盖。

- 新增自研 RTCP SR/RR 解析：用 LSR/DLSR 计算 RTT，读取对端报告的丢包率与抖动；UDP 与 TCP 承载的 RTCP 都会汇总到对应媒体流。
- SR 的 NTP 与抓包机墙钟比对给出两端时间差（含单向时延，不是 RTT）；同一 SSRC 被多台设备复用时按发送方地址区分，不把别的设备的报告挂到本流上。
- 新增 MED-009：对端 RTCP 报告丢包偏高但本端未见序号缺口时，提示丢包可能发生在抓包点之后。
- MED-002 / MED-003 会引用对端 RTCP 数据交叉验证：对端丢包接近零时下调本端缺口的证据等级，抖动结论注明是否与对端一致。
- 关键帧时间按 RTP 时间戳换算（缺失时退回到达时间），新增首关键帧耗时（估算）、GOP 间隔与 MED-010 关键帧间隔异常。
- 媒体流卡片与媒体页展示对端丢包、RTT、对端抖动与两端时钟差；会话详情与报告新增首关键帧耗时，并注明这是估算值而非播放器显示时间。
- RTCP（PT 200-207）不再被当作 RTP 参与 UDP/TCP 媒体分析，避免 SR/RR 污染码率、序号缺口和会话关联，也避免误触发“视频无法解码”。
- RTP 时间戳只有倒退超过 1 秒才上报；网络乱序和 B 帧造成的合法小回退不再误报 MED-005。
- 单包或 2 包的 UDP 流仍记录媒体存在性，但少于 5 个包的流不再启动 FFmpeg 重建，减少 MED-008 噪声。
- 少于 3 个包的流会标注“样本不足”，相关抖动、码率、缺口指标不作为稳定结论。
- TCP 承载的多 SSRC 流按 SSRC 分别解析入库，不再只保留第一路；对齐扫描上限从 8 KiB 提高到 32 KiB。
- 大抓包改为流式读取 tshark 字段，UDP/TCP 载荷按 60 秒与 256 MiB 预算有界保留；包数、码率和序号统计仍覆盖完整流，超预算时界面给出提示。
- 报文索引与 SIP 字段抽取合并为一次 tshark 扫描，大抓包少一次全量过滤扫描；只把真正带 SIP 内容的报文交给解析层。
- 前端按任务缓存已完成任务的分析结果（以完成时间分版本，重新分析自动失效），在工作台与媒体/信令页之间切换不再重取全部接口。
- 仅按端口/时间弱关联的媒体流不再参与首媒体耗时与媒体时长统计，避免把同端口上无关的流算进会话结论。
- 仅对实际观察到视频的流报告“视频无法解码”；纯音频或非视频载荷的重建失败不再误报。
- 删除任务时一并清理 `rebuilt/<任务 ID>` 预览产物，不再遗留磁盘文件。

## [1.3.0] - 2026-11-26

- 设置页改为“界面与反馈 / 运行依赖 / 规则与边界”三个分区，运行依赖按 Wireshark 和 FFmpeg 分组展示，不再重复显示同一路径。
- 外部工具新增“测试”与原生“浏览”，测试会执行版本探测并显示实际版本；工具路径写入接口默认只允许本机修改。
- 顶栏引擎状态覆盖 TShark、Capinfos、Dumpcap、FFmpeg、FFprobe；分析中关窗保护改为跟踪全部活跃任务。
- 离线打包脚本补充 dumpcap 与按实际版本生成的第三方清单，启动时清理旧 runtime 缓存（本次未发布离线包）。
- SQLite 启动时补充新增的可空/带默认值字段；版本测试同时覆盖桌面 Tauri 与 Cargo 版本。
- 视频重建失败时先给出中文结论与排查建议，ffmpeg 原始输出收进可展开的“技术详情”，不再直接铺满画面。
- 诊断页默认展开最严重的一组结论，分组标题显示等级与条数，命中统计改为紧凑行；移动端诊断表改为堆叠布局。
- 双抓包对比页改用与其他页面一致的卡片与历史列表，时间按本地时区显示；对比快照不再显示微秒。
- 设置页依赖状态改为胶囊汇总，保存路径使用主操作按钮；标签页支持左右方向键与 Home/End。
- DeepSeek 会诊整体重写：入口改为带研判依据的卡片，面板按「选择专家 → 确认发送 → 研判报告」三步推进，去掉双 logo 挤压与大段留白。
- 会诊报告改为卡片式排版，小标题带强调条；追问独立成对话区，用户与助手气泡分开，流式输出带光标。
- 发送前摘要页改为可核对的视图：视角、任务、摘要规模、脱敏范围与原文，超长内容可展开。
- 会诊抽屉打开时锁定页面滚动，关闭后焦点回到触发按钮；手机上报告操作行与正文分列。
- 结果页右侧 AI 栏重做：会诊入口带会话/媒体流/诊断计数，侧栏高度跟随内容，移除底部空白。

## [1.2.0] - 2026-11-25

- 修正 H.265 SPS 的 conformance window 裁剪和位深解析，常见带底部裁剪的 1080p 不再误报为 1084，Main10 正确显示 10 bit。
- RTP 时间戳跳变阈值改为跟随流时钟频率，改善音频和低时钟率媒体的 MED-005 判定。
- 抓包元信息不再额外执行 3 次全文件扫描，IP、TCP、UDP 计数从报文索引汇总。
- 编码分析与视频重建只取样流开头 60 秒或 256 MiB，媒体质量指标仍覆盖完整流，界面标注取样范围。
- 增加滚动运行日志和数据库版本升级前备份。设置页显示日志路径，Windows 数据目录包含 logs 与 backups。
- Tauri 桌面壳在分析进行中拦截关窗并询问是否终止任务；Windows CI 已重新编译桌面壳并完成便携包冒烟。
- 设置页新增外部工具路径配置，支持 TShark、Capinfos、Dumpcap、FFmpeg、FFprobe 手动覆盖。配置写入数据目录 tools.json，优先级为手动配置 > 环境变量 > PATH/打包内置，保存后立即生效；离线单文件包同样支持覆盖内置工具。

## [1.1.5] - 2026-11-24

- 更新 DeepSeek 专家会诊、流式反馈与证据提示词；离线 EXE 内嵌应用图标，本版未签名。

## [1.1.4] - 2026-11-24

- 调整 DeepSeek 会诊背景的高斯模糊与遮罩，更新单机版使用说明。

## [1.1.3] - 2026-11-24

- 工作台与报文页适配宽屏，优化文字字重和 DeepSeek 会诊面板的玻璃效果及对话区高度。

## [1.1.2] - 2026-11-24

- 引入 GoodUI Sans 与 Display 离线字体，并统一导航、面板、任务表与 AI 会诊的排版。设置支持清晰／玻璃样式、舒展／紧凑密度以及默认关闭的音效和触感。
- 为抓包历史提供加载骨架、请求错误重试和空态操作。追问失败可将原文填回输入框，中文输入法确认候选词时保留草稿。

## [1.1.1] - 2026-11-24

- 恢复首页点播时序演示，支持暂停和系统减少动态效果设置；任务结果首屏展示规则结论、证据和 DeepSeek 会诊入口。
- 改进窄窗口的导航、首页与报文布局，添加导航切换、翻页和明细面板过渡。Windows 首次打开时按主屏可用工作区与 DPI 确定尺寸。

- 任务清理保留仍在排队或分析中的源抓包及产物，上传取消后清理未注册文件，分片磁盘写满时提供释放空间后的续传提示。
- 补充磁盘写满、清理与上传取消，以及 RTP 抖动、静默和时间戳异常的回归测试。

## [1.1.0] - 2026-11-24

- 分析工作台集中展示抓包指标、关键诊断、SIP 时序、媒体趋势、重建视频和报文。右侧可折叠助手提供规则依据和 DeepSeek 入口。
- SIP 图支持切换行高、按方法或响应筛选并定位报文。UDP 媒体时间选区可联动报文和诊断；TCP 流内时间与视频帧尚无精确映射。
- 原始报文按页查询，可切换排序，同时查看协议树和 HEX。诊断证据支持键盘定位和返回，切换主题保留媒体选区。
- 修正媒体指标和会话时间线对零值与未知 SSRC 的显示。无效报文时间区间返回明确的参数错误。

## [1.0.0] - 2026-11-24

- 诊断按规则折叠，支持逐页读取并定位原始证据。取消分析时同步结束该任务的解析与转码子进程，重新启动后可识别中断的排队任务。缺少 TShark 时保留既有完成任务及报告。

- 修复 Windows 桌面模式下 FFmpeg 读取引擎控制管道导致重建停滞的问题。工作台展示媒体关联数量、源流与预览编码，视频入口直接定位播放器。Markdown 报告以中文显示证据不足。

- 工作台固定打开导入首页，任务详情和报文链接保留抓包上下文；历史任务返回时恢复筛选与页码。导航、媒体播放和分析工具统一矢量图标，主要面板支持随主题切换的半透明表面。

- 更新首页抓包导入与点播示意图，信令页及会话详情支持按报文方向回放、暂停和查看原文。
- 新增 9 项 SIP、SDP、媒体码率诊断，规则目录中全部 21 项均已接入分析。历史任务保留原有诊断结果。

- 增加基于 SRS 公开点播样本的同会话双包验收，覆盖双侧媒体重建与报告核对；DeepSeek 默认模型与设置页统一为 `deepseek-flash`。

- 截断对比快照时保留差异与未对齐证据，页面和报告注明每层保留数。会话详情按实际归属返回任务及定位报文。
- DeepSeek 摘要分别显示未知 SSRC 和合法零值。

- 新增双抓包对比。两个已完成任务可按 Call-ID 或唯一设备与通道组合对齐会话，在会话内核对媒体流，并按规则编号比较诊断数量和最高级别。
- 支持五层差异筛选、双侧证据跳转、未对齐项清单和 Markdown / JSON 快照导出。输入变化后可继续查阅已保存报告。

## [0.8.4] - 2026-11-23

- 工作台默认跟随系统主题，支持手动浅色和深色；统一表面、文字和图表的主题切换。
- 媒体质量页以一次请求读取全任务的流归属、质量指标和趋势，只绘制当前指标。
- RTCP 报告支持 SSRC 和区间丢包筛选，点击帧号可定位原始报文。

## [0.8.2] - 2026-11-23

- 桌面 EXE、窗口及工作台使用统一的铁塔抓包图标。
- DeepSeek 会诊提供综合、信令、媒体与现场四种专家，报告和追问共享上下文。
- 新增设备拓扑、RTCP 报告块、UDP 单流与 TCP 单向连接抓包导出，支持离线 HTML 和诊断 CSV。
- Windows 桌面支持网卡限时采集；大文件采用 SHA-256 分片校验，重新选择相同文件可续传。

## [0.7.0] - 2026-11-23

- Windows x64 使用 Tauri 2 独立工作台窗口，后台分析引擎使用动态本机端口，关闭应用时回收分析进程树。

## [0.6.0] - 2026-11-23

- 重构抓包工作台，将拖放和文件选择合并，新增可交互的国标点播流程示意。
- 信令时序图支持逐次定位 SIP 4xx 至 6xx 失败响应。

## [0.5.6] - 2026-11-22

- 区分 BYE 失败响应和抓包中未观察到最终响应，关联匹配的请求与响应报文。
- 使用 SRS 公开点播抓包验收 SDP/RTP 关联与视频重建，并用媒体端口关闭的抓包对照验证。

## [0.5.5] - 2026-11-21

- 源编码与分辨率缺失时保持未知，避免误用转码预览信息或不同编码的参数集。
- 视频重建使用临时输出并验证 FFmpeg 退出状态，失败时不会误认旧预览为本次结果。

## [0.5.4] - 2026-11-21

- 加强 TCP RTP 帧结构及 SSRC 一致性校验，减少普通 TCP 数据被误判为媒体。
- 重建前探测源视频编码和分辨率，避免将转码预览误认为源信息。
- 修复移动端工作台导航导致页面横向溢出的问题。

## [0.5.3] - 2026-11-21

- 数据库创建任务失败时回滚事务并清理已上传文件，避免留下无法管理的孤立文件。

## [0.5.2] - 2026-11-21

- 正确识别全部 SIP 1xx 临时响应，避免错误判定 INVITE 与 BYE 状态。
- 媒体关联不再把缺失的协议或时间当作匹配证据，缺失时间不生成耗时。

## [0.5.1] - 2026-11-21

- 修复信令会话快速切换时的竞态，支持加载超过 50 个会话。
- 修正 INVITE 耗时误用 BYE 响应的问题，避免对未观察到的 ACK 作出断言。
- 区分视频重建失败与码流解码错误，提示检查工具环境和具体错误。

## [0.5.0] - 2026-11-21

- 收敛大面积品牌色，调整导入工作台与分析链路的轻量层次。
- AI 报告后提供可编辑的追问建议，等待报告完成后再开放追问。
- 优化 SIP 时序图主题、端点缺失处理及鼠标和键盘交互。

## [0.4.0] - 2026-11-21

- 恢复中国铁塔原始标识与品牌红，重新设计导入工作台、分析链路和导航壳层。
- 统一深浅主题及公共组件的品牌视觉，DeepSeek 操作保留独立蓝色。

## [0.3.0] - 2026-11-21

- 重新设计产品标识、导入工作台、分析路径与页面导航，统一深浅主题。
- 改进 AI 抽屉键盘访问、焦点管理和操作色；导入路径动效遵循减少动态效果偏好。

## [0.2.1] - 2026-11-21

- 工作台引入基于分析结果的链路概览，统一冷色主题和 AI 操作配色。
- 会话详情展示信令、媒体与诊断事件；移除无法确定发生时间的静默事件。
- 修复原始报文跨任务及同页跳转的定位。

## [0.2.0] - 2026-11-21

- AI 分析前可预览结构化摘要，并检查预览后摘要是否变化；默认隐藏文件名、设备 ID、协商地址和自由描述；追问及其他字段仍需用户自行检查。
- AI 摘要标明采样数量并优先展示严重诊断，SIP 概况使用数据库聚合；修正视频能力说明与环境变量密钥的连接测试。
- 模型流式响应未正常结束时提示不完整；切换任务时清理前端请求，避免不同任务的结果混淆。
- 补充没有高优先级事件时的说明，并修复浏览器图标缺失。

## [0.1.0] - 2026-11-19

- **Windows x64**。发布便携 ZIP，解压双击即可启动分析服务和工作台。应用数据写入当前用户目录，抓包读取需 TShark，画面重建需 FFmpeg。
- **抓包工作台**。增加拖放反馈、离线演示抓包、最近任务、分析进度和取消入口。明暗主题均可用，界面遵循系统的减少动态效果偏好。
- **优先排查**。结果首页列出严重与警告项、证据等级和可用的报文或会话入口。SSRC 不一致可定位到携带 Subject 与 SDP 的原始报文。信令与媒体状态各自统计。
- **加载效率**。总览改用任务级媒体批量查询，补齐未关联会话的 RTP 流趋势。图表展示报文量最高的 12 条流，流列表继续展示其余媒体流。

- **首屏体积**：ECharts 改为动态 import，首屏同步 JS 从 252 KB 降到 90.3 KB（gzip，
  preview 实测），图表库在首屏渲染后再加载；工作台改为静态引入以便构建期计算预算。
- **构建护栏**：`npm run budget` 按 manifest 统计入口静态依赖，超过 110 KB 直接失败，
  已接入 CI。
- **图表观感**：码率趋势的面积填充从渐变改为单层低透明度纯色，暗色下不再压暗网格线。
- **开发体验**：`vite preview` 也代理 `/api`，可以按生产构建做验收。
- **文档**：README 按当前产品重写，补产品截图（暗/亮）、能力清单、规则覆盖表与质量数据。

## [0.0.1] - 2026-11-19

首个公开发布版本。版本号从内部基线 `1.0.0-P0` 重新起算：0.0.1 表示功能已闭环、
可以在内网试用，但仍未经过大规模抓包与长期运行验证。

在 1.0.0-P0 之上的六轮迭代，主线是「先保证结论可信，再谈功能」。

- **R1–R2 可信度**：SDP 正文解析、诊断排序分页、RFC4571 大包上限、PS 按 AU 计帧、
  乱序与缺口分离、TCP SIP 端口识别；规则状态 12/21 如实标注。
- **R3–R4 护栏**：ruff、pytest-cov（门槛 70%）、依赖拆分、CI 五 job、Docker/compose；
  前端 ESLint flat config 与 Vitest。
- **R5 性能与视觉**：TCP 重组按方向拆分（修数值错误）、删除 `_tcp_time_spread`、
  ECharts 按需加载（首屏 gzip 343 → 252 KB）；全站设计令牌收敛，红只表故障，键盘可达与移动端适配。
- **R6 稳定性与可用**：
  - 报文索引不再保留全量 `packets` 列表，大抓包不再随报文数线性吃内存；
  - 抓包结束判定改用流式统计（`count / first_ts / has_rtp`），补 5 条测试；
  - 媒体重建按 CPU 核数并发（`REBUILD_WORKERS`，默认自动）；
  - 新增分析报告导出 `GET /api/v1/tasks/{id}/report`（Markdown / JSON），
    工作台提供桌面下拉与移动端平铺两种入口。

- **发布工程（0.0.1）**：版本号收敛到 `backend/app/__init__.py` 单一来源，健康检查与
  OpenAPI 共用；`DEBUG` 默认关闭；支持从仓库根或 `backend/.env` 读取配置（真实环境变量优先）；
  新增 tag 触发的 Release 工作流与发布检查清单。

## [1.0.0-P0] - 2026-11-18（内部基线，未公开发布）

首个可交付版本。完整的「上传 → 解析 → 会话 → 指标 → 诊断 → 报文 → 展示」闭环。

### 核心能力

**协议解析（全自研，不依赖 Wireshark 的协议解析）**

- SIP 消息与头域解析（含折行、别名、GB18030 正文）
- SDP 解析（`y=` / `f=` / `setup` / `xstreamtype` 国标扩展）
- Dialog 与业务会话重建（Call-ID + Tags，不强制一对一）
- RTP 质量分析（序号回绕展开、RFC 3550 抖动、乱序/重复/缺口）
- TCP 承载 RTP 的 RFC 4571 自研重组（扫描对齐偏移）
- PS / PES / ES 解封装，H.264 / H.265 识别
- SPS 完整 Exp-Golomb 解析（分辨率 / Profile / Level）
- **视频画面还原**：参数集对齐 + ffmpeg 转码，输出可播放 MP4 与封面

**诊断引擎**

12 条规则，每条带证据等级（已确认 / 疑似 / 证据不足）、
观测证据、可能原因、建议排查、关联报文。

**前端**

- 单入口 + 瀑布式：总览 → AI 分析 → 信令 → 媒体 → 编码 → 诊断 → 报文
- 空板块自动收起，编号动态计算
- SIP 梯形图（角色着色、缩放、点击定位）
- 视频播放器（封面 / 播放 / 下载）
- 明暗双主题，图表跟随重绘
- DeepSeek AI 分析（思考动画 + 流式报告 + 多轮对话）

### 关键修复（开发中实际踩到的）

| 问题 | 根因 | 修复 |
|---|---|---|
| tshark `-Y rtp` 对 TCP 承载返回 0 包 | 需要手工 `-d` 且只能识别部分 | 自研 RFC4571 解析 + 对齐扫描 |
| 会话协商端口 9，实际连 8808，关联失败 | 国标 TCP 被动模式语义 | 端口优先取 offer，0/9 视为占位 |
| 4 条流被 7 个会话重复认领 | 关联无独占约束 | 全局算分 + 贪心分配 |
| 首媒体耗时 > 会话时长 | 媒体在 BYE 后才到，被算进本会话 | 校验首包落在会话窗口内 |
| `deepseek-flash` 返回空内容 | 默认 thinking 只输出 reasoning_content | 显式 `thinking: disabled` |
| SIP 梯形图空白 | Vue3 在 `<svg>` 内用 `v-for` 会走 HTML 命名空间 | 拼 SVG 字符串 + `v-html` |
| 纯 RTP 包在工具里看不到画面 | 前端按会话取流，无信令时 `session_id` 全空 | 加任务级媒体接口 |
| 清空数据后磁盘不缩小 | SQLite 删除不回收空间 | `VACUUM`（单独释放 72.8 MB） |

### 性能

- 分析耗时 23s → 4–6s（批量入库 + 前端并行 + 多流并发转码）
- 磁盘占用 716 MB → 26.9 MB（保留策略 + VACUUM）

### 已知限制

- 未实现 RTCP 分析
- 未实现报告导出（PDF/HTML/JSON）
- 未实现设备拓扑交互图
- Docker Compose 未验证（开发环境无 Docker）
- PostgreSQL 未实测（schema 兼容，但只在 SQLite 上跑过）

详见 `IMPLEMENTATION_STATUS.md`。
