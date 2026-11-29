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

- 后端：**397 passed / 8 skipped**，Ruff 通过
- 前端：**86 passed**，ESLint、构建、体积预算（≤100 KB / 110 KB）、`npm audit` 0 漏洞
- 浏览器实测：洞察页、SIP 分页/键盘、AI CTA、报告导出，无控制台错误
- 远端 CI：全部 success，含跨平台 cargo check

## 八、关联提交

- `f551be5` 修复 verdict/export/focus 与跨平台解耦
- `661a926` 结论边界加固
- `6e95a97` README 重写与仓库整理
- `26432fb` SIP 选中项保留
- `c4c103b` 执行质量路线图
- `91a5a55` 报告导出与 CSS token 修复
- `220262e` 洞察驾驶舱与根因链

> 这些提交已按迭代逐步推送到 `main`。本文档用于集中记录走查信息，便于评审与后续维护。
