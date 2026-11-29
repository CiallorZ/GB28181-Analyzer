# 前后端走查迭代记录

日期：2026-11-29  
基线：`v1.4.3`（`bc1c99d`）之后的连续迭代  
范围：Vue 前端、FastAPI 后端、桌面壳、CI、报告导出、跨平台编译边界。

本文汇总本轮多次 code review 与浏览器实测的发现与修复，便于评审追溯。所有改动已通过本地全量测试与 GitHub CI（含 tshark+ffmpeg 端到端、跨平台 cargo check）。

## 一、结论能力

### 一眼结论与根因链
- 新增 `summary.verdict`（status/headline/confidence/actions）、5 阶段结论、`summary.root_cause` 根因链。
- 根因链只写实际观察到的事实，证据不足标注「疑似」，不编造报文号或地址。
- AI 上下文以本地结论开头，要求交叉复核而非重新猜测。

### 边界修复
| 问题 | 影响 | 处理 |
|---|---|---|
| Enum 类型诊断被降级 | verdict 与 root_cause 自相矛盾 | 统一解包 `Enum.value` |
| 根因链依赖输入顺序 | 同数据换序得不同结论 | 按稳定 id 排序 |
| AI 提示词注入 | 结论字段换行可伪造 `## 标题` | 折叠空白 + 字段长度上限 |
| 未映射规则 | verdict=blocked 但各阶段全 ok | 新增「其他」阶段 |
| `message=None` 抓包局限 | 分析流程崩溃 | 安全兜底 + 跳过非 dict |
| null severity | summary 出现 `None` 键 | 归到 `unknown` |
| 重复 rule ID | 「已确认问题」计数虚高 | `dict.fromkeys` 去重 |
| 报告动态文本未转义 | 可注入 Markdown 标题 | 统一 `_clean`/`_cell` |

## 二、分析引擎提效

- 删除每次分析的 tshark `io,phs` 全文件二次扫描（大抓包可省数秒到数十秒）。
- hex 载荷解码快路径：合成基准 5.4×。
- RTCP SR 候选索引，消除 O(R×B) 扫描。
- SIP 消息回填、MediaMetric 改为批量写入。
- PS/ES 双扫描合并 + `bytes.find` 起始码查找。
- 每包协议只算一次。

## 三、前端

### 新「智能洞察」页（`/insight`）
verdict hero、根因链、分阶段时间线、证据快捷入口、AI CTA；克制动效 + reduced-motion 保护。

### 设计框架收敛
- 修复 CSS token 级联导致 ≤900px 顶栏失效（实测从 48px 恢复为 88px）。
- 统一 err-box、badge、空状态、KPI、焦点样式。
- 修复未定义 CSS 变量 `--line-3`、`.badge.success`、`.badge.accent`。

### 交互与可访问性
- SIP 时序分页 + 方向键导航 + roving tabindex + 屏幕阅读器表格。
- 会话详情改为分面板容错，单个请求失败不再清空整页。
- 键盘焦点：Enter/Space、失败跳转后正确归还焦点。

### 缺陷修复
- `exportSvg` 只导出当前页 → 改为全量。
- 未知 verdict 状态徽章失色 → 统一钳制。
- InsightView loading 卡住、根因链数组无守卫。
- SessionDetailView chart 元素身份、retryPanel 并发守卫。
- SipLadder 消息集变化时保留选中项。

## 四、可靠性与存储

- TShark 静默阻塞 watchdog（reader 线程 + deadline）。
- worker 前置异常兜底，不覆盖 CANCELLED。
- AI 断连取消上游，避免持续消耗额度。
- 存储清理三阶段隔离区 + manifest 恢复 + 启动协调；`KEEP_UPLOADS` 与孤儿分片回收。
- 续传上传遵守大小上限，分片计入磁盘用量。
- SQLite 迁移默认值类型修正、线程启动失败落终态。

## 四之二、架构层改进

以架构师视角复查后落地（对照原 ARCHITECTURE.md 与实际代码的偏差）：

- **规则元数据单一来源**（新 `services/rule_meta.py`）：规则名、阶段归属、根因归属原本分散在 `diagnosis.py` 与 `root_cause.py`，且两边划分不一致（MED-004/005/006/010 在两处都缺席）。现统一登记，新增规则只需改一处；附 8 项一致性守卫测试。
- **分层守卫测试**（新 `tests/test_layering.py`）：用 `ast` 静态解析 `app/**/*.py` 校验依赖方向。存量违规进入显式 allowlist 并附容忍原因，新增违规即失败，违规被修复后 allowlist 过期会提醒同步。
- **解除反向依赖**：`services/report.py` 不再依赖 HTTP 契约层 `app/schemas`；CSV/HTML 渲染从路由处理器移入服务层，与 Markdown/JSON 并列。重构后三种格式输出与原先逐字节一致。
- **拆分过宽的全局锁**：存储清理的文件搬运原本持有全局 `task_lock`，会让 analyze/cancel/delete 全线阻塞。现分为毫秒级准入锁与慢操作清理锁，并注明锁序避免自死锁。
- **诚实的 implemented 标志**：规则清单的「已实现」此前恒为 true，现按检测代码实际可产出的规则推导。
- **真正的任务运行器**（新 `services/task_runner.py`）：把「字典 + 锁 + 裸线程」换成有界线程池。超过并发上限的任务真实排队而非直接拒绝；工作线程崩溃不再永久泄漏并发名额；排队中的任务可取消。附 7 项专门测试。
- **索引迁移**：`ensure_indexes()` 为已有数据库补建模型新增的索引（`create_all` 只为新建表建索引），并修掉复合索引反射导致的重复建索引。

## 四之三、性能与规模

- **报文快速定位**：索引阶段记录帧文件偏移与捕获长度，查看单条报文直接 seek，不再为一次点击重扫整个抓包（经典 pcap 快路径，pcapng 安全回退）。
- **报文索引复合索引**：新增 `ix_packet_flow` 覆盖五元组回填谓词，把报文↔媒体流关联从 O(流数×报文数) 降为对数级。
- **可取消的报文查看**：协议树生成改走 `analysis_control.run`，纳入取消机制与进程追踪（原先直接 `subprocess.run` 绕过取消）。

## 五、跨平台架构

- 发现扫描库与 Windows 对话框耦合：`windows-sys` 硬依赖导致 `desktop` 只能在 Windows 编译。
- 改造：`windows-sys` 改为目标专属依赖，`gb_pick_executable` 条件编译，`main.rs` Windows 入口隔离。
- **验证**：Windows `cargo check` ✓，Linux `x86_64-unknown-linux-gnu` ✓。
- CI 新增「跨平台编译检查（Linux 目标）」并在 GitHub 上通过。
- `ARCHITECTURE.md` 新增「平台边界」章节。

## 六、文档与工程

- 重写 README：清晰导航、能力矩阵、黑屏排查路径、AI 说明、架构、边界、MIT 许可证。
- LICENSE copyright holder 改为实际作者。
- CHANGELOG 记录 Unreleased 迭代。
- npm 审计加入 CI 与发布清单；ECharts 6.1.0 / Vitest 4.1.12，0 漏洞。
- FastAPI `on_event` → lifespan，弃用警告清零。

## 七、验证

- 后端：**439 passed / 8 skipped**，Ruff 通过
- 前端：**86 passed**，ESLint、构建、体积预算（≤100 KB / 110 KB）、`npm audit` 0 漏洞
- 浏览器实测：洞察页、SIP 分页/键盘、AI CTA、报告导出，无控制台错误
- 远端 CI：全部 success，含跨平台 cargo check

## 八、关联提交

- `f551be5` 修复 verdict/export/focus 与跨平台解耦
- `64cd504` 规则元数据统一、分层守卫、索引迁移与报文快速定位
- `ad0a5a6` 真正的任务运行器：真实排队与槽位回收
- `661a926` 结论边界加固
- `6e95a97` README 重写与仓库整理
- `26432fb` SIP 选中项保留
- `c4c103b` 执行质量路线图
- `91a5a55` 报告导出与 CSS token 修复
- `220262e` 洞察驾驶舱与根因链

> 这些提交已按迭代逐步推送到 `main`。本文档用于集中记录走查信息，便于评审与后续维护。

## 第四轮：设计框架收敛 + 分析能力补盲

### 前端

- **点播链路判定脊柱**（新 `components/LinkVerdict.vue`）：把 SIP→协商→媒体→编码四环节的状态排成一条链，紧跟结论卡之后，每环节直接给出状态、一句话结论和规则 ID。原先是自上而下的"结果瀑布"，读者要自己把散落结论拼成"卡在哪一环"。
- **判定语义集中**（新 `utils/metrics.js`）：抖动、静默、信令状态、媒体状态、结束原因、诊断计数的阈值与语义色原本散在各视图的模板里（`> 50 ? 'warning' : 'ok'`），同一事实可能在媒体页是黄色、在会话详情是绿色。现统一到一处，并有单元测试守护。
- **结论到证据闭环**：诊断页支持 `?rule=MED-001` 并写回地址栏；链路判定的规则 ID 变成链接，结论 → 环节 → 规则 → 证据一路可点。
- **修复白屏缺陷**：路由过渡用 `mode="out-in"`，会串行等待离场动画的 `transitionend`；合成器被节流（后台标签页）时该事件迟迟不来，页面停在离场态变成空白。改为默认的同时切换，新页面立即挂载。

### 后端

补上三条此前**会给出错误结论或干脆没有结论**的黑屏场景：

- **SDP-005 协商 SSRC 与实际 SSRC 不一致**：此前只比对 Subject 与 SDP 两处"声明"，从不与线上实际 SSRC 比对。于是"抓包里其实有 RTP，只是 SSRC 不同"被说成"信令成功但未发现 RTP"——与文件内容相矛盾的一句话。
- **MED-011 / MED-012 有视频帧却始终没有关键帧、缺少参数集**：1800 帧 0 关键帧时规则引擎返回空列表，结论说"未发现可确认的问题"。
- **MED-013 只收到音频码流**：旧 MED-008 要求 `has_video` 为真，而这个条件恰好在"重建失败且 PS 也解不出帧"时为假——最该报的一类黑屏被整条规则吞掉。

同时修掉一个真 bug：根因链的规则族集合是手工维护的，漏掉了 silence/timestamp/bitrate/after_bye 四族，已确认的媒体质量问题永远进不了根因链。现在从 `rule_meta` 派生，新增规则自动覆盖。

验证：后端 **465 passed**（新增 14 项黑屏场景回归），前端 **96 passed**。
