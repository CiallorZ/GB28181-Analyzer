# GB28181 Analyzer

**GB/T 28181 协议与媒体分析工作站 · Windows x64 单机版**

平台返回了 SIP 200 OK，为什么预览仍然黑屏？GB28181 Analyzer 把点播信令、SDP 协商、实际捕获的媒体、重建画面和诊断证据放进同一个任务，并用规则引擎给出**一眼结论**和**根因链**——先告诉你最可能卡在哪一环，再让你回到具体报文复核。分析在本机完成，抓包不上传。

**[下载 v1.8.0 Windows x64 便携包](https://github.com/CiallorZ/gb28181-analyzer/releases/download/v1.8.0/gb28181-analyzer-windows-x64-v1.8.0.zip)** · [SHA-256 校验](https://github.com/CiallorZ/gb28181-analyzer/releases/download/v1.8.0/SHA256SUMS.txt) · [发行说明](https://github.com/CiallorZ/gb28181-analyzer/releases/tag/v1.8.0)

![浅色工作台：抓包导入、协议流程演示与最近任务](docs/screenshots/uiux/workbench-light.png)

*本分支运行截图。工作台的流程演示用于解释点播协议，分析页展示抓包测得的数据。*

[深色工作台](docs/screenshots/uiux/workbench-dark.png) · [全部页面双主题截图与验收记录](docs/UIUX-VALIDATION.md)

---

## 目录

- [快速开始](#快速开始)
- [它能回答什么](#它能回答什么)
- [核心能力](#核心能力)
- [从一次黑屏点播查起](#从一次黑屏点播查起)
- [AI 专家会诊](#ai-专家会诊)
- [架构](#架构)
- [适用范围与边界](#适用范围与边界)
- [开发与验证](#开发与验证)
- [许可证](#许可证)

---

## 快速开始

1. 在 Windows x64 上完整解压便携包，双击 `GB28181-Analyzer.exe`。程序使用 Microsoft Edge WebView2 Runtime 显示独立窗口（Windows 10/11 通常已自带）；离线设备可安装微软 Evergreen Standalone Installer。本版未签名，可用 PowerShell 的 `Get-FileHash` 与发布页的 SHA-256 清单核对。
2. 点击 **试用示例抓包** 熟悉工作台，或拖入自己的 PCAP / PCAPNG / CAP 文件。分析在本机完成，不上传抓包。
3. 打开 **智能洞察** 先看一眼结论、根因链和分阶段判定；再从 **分析结论** / **SIP 信令** / **媒体分析** / **原始报文** 回到证据。

便携包内含分析服务与前端，运行时不需要 Python 或 Node.js。读取已有抓包需要 [Wireshark x64](https://www.wireshark.org/download.html)（勾选 TShark），重建画面需要 [FFmpeg](https://www.gyan.dev/ffmpeg/builds/)；缺少时仍可做信令与媒体层分析，界面会明确提示。直接从本机网卡采集还需要 Npcap 与相应权限。外部工具可在 **设置 → 运行依赖** 中逐项指定并测试，优先级为手动配置 > 环境变量 > PATH。[Windows 使用说明](docs/WINDOWS.md)

---

## 它能回答什么

| 你的问题 | 去哪里看 | 得到什么 |
| --- | --- | --- |
| 这次点播最可能卡在哪一环？ | **智能洞察** | 一眼结论、根因链、5 个阶段（信令/协商/媒体/编码/抓包）的独立判定 |
| 抓包里到底有哪些信令？ | **SIP 信令** | 可分页、可键盘浏览的时序图，INVITE/响应/ACK/BYE 的 Call-ID 与 CSeq |
| 两端协商了什么，实际媒体是什么？ | **会话详情** | SDP 地址/端口/SSRC 与实际 RTP 端点的对照 |
| 为什么有 RTP 还是没画面？ | **媒体分析** | 码率、抖动、序号缺口、RTCP、编码参数、关键帧与重建状态 |
| 结论有证据吗？ | **原始报文** / **分析结论** | 从诊断跳到报文编号，核对协议树与 HEX |
| 两端抓包差异在哪？ | **双包对比** | 会话对齐、协商/媒体/编码/诊断差异，导出快照 |
| 能不能交给同事复核？ | **报告导出** | Markdown / JSON / CSV，报告开头就带一眼结论与根因链 |

---

## 核心能力

### 一眼结论与根因链

分析完成后自动生成本地规则结论，不依赖 AI：

- **verdict**：状态（阻断 / 关注 / 待观察 / 正常）、一句话主结论、置信度、最多 3 条行动建议；
- **根因链**：按「抓包范围 → 信令 → 协商 → 媒体路径 → 编码」逐层定位最可能失败环节，链上只写实际观察到的事实（地址、SSRC、规则），证据不足时标注「疑似」，不编造报文号；
- **阶段结论**：信令事务、SDP 协商、媒体链路、编码与画面、抓包范围各自独立判定，点击即查看依据；
- **保守表达**：只有 `confirmed` 证据才判为「已确认」，`suspected` / `insufficient` 一律带「疑似 / 需复核」。

这些结论同时出现在洞察页、工作台、诊断页，以及导出的 Markdown / JSON 报告最前面。

```mermaid
flowchart LR
    A["抓包分析任务"] --> V["一眼结论 verdict"]
    V --> S["5 阶段结论"]
    V --> R["根因链 root_cause"]
    V --> D["规则事件与证据等级"]
    A --> E["SIP 时序 / SDP"]
    A --> F["RTP / RTCP 媒体"]
    F --> G["码率、抖动、序号缺口"]
    F --> H["编码、视频重建与预览"]
    D --> I["报文编号 / 协议树 / HEX"]
    A --> J["双包对比与报告导出"]
    V -. "用户确认后的结构化摘要" .-> AI["DeepSeek 专家会诊"]
```

### 协议与媒体

- **SIP / SDP**：自研解析起始行、头域折叠、单字母别名、GB18030 正文；支持国标扩展 `y=` / `f=` / `a=setup` 等；严格区分「观察到」与「确认」。
- **RTP / RTCP**：UDP 与 TCP（RFC4571）载荷，序号回绕、抖动（RFC3550）、序号缺口；RTCP SR/RR 按 LSR/DLSR 计算 RTT 与对端丢包；TCP 承载的序号缺口不直接等同网络丢包。
- **媒体与画面**：PS/ES 解封装，H.264/H.265 参数、关键帧与 GOP 间隔，FFmpeg 离线重建 MP4 与预览，无法解码时明确标注。

### 归档与协作

历史任务持久化在本机 `%LOCALAPPDATA%\GB28181 Analyzer`；同一业务的两侧抓包可精确或辅助对齐并导出快照。报告导出与页面读同一份入库结果，保证数字口径一致。

---

## 从一次黑屏点播查起

1. 打开 **智能洞察**，先看主结论和根因链，例如「信令成功但抓包点未捕获 RTP，疑似 SDP 地址不一致」；再展开 5 个阶段，定位是哪一层出的问题。
2. 点阶段上的 **查看证据** 或直接进入 **SIP 信令**：按方法筛选，点选 INVITE / 200 OK / ACK / BYE，查看 Call-ID 与 CSeq。用方向键浏览时序图，无需 Tab 过每一条消息。
3. 进入 **会话详情**，对照 SDP 声明的地址/端口/SSRC 与实际媒体流。
4. 进入 **媒体分析**，核对码率、抖动、序号缺口、RTCP 与编码。注意：首媒体包耗时不等于终端显示首帧。
5. 从 **分析结论** 或 **原始报文** 跳到关联报文编号，核对协议树与 HEX。
6. 导出 Markdown / JSON 报告，或在确认摘要后发起 AI 会诊交叉验证。

SIP 成功响应只确认相应信令事务；未捕获 RTP 时应先核对抓包点、过滤条件和时间窗；TCP 承载 RTP 的序号缺口不能直接换算为网络丢包率。[历史审计与已知边界](docs/ROADMAP.md)

---

## AI 专家会诊

需要整理多条证据或规划下一次现场复核时，可以打开专家会诊。AI 请求**只在用户确认摘要后**发送，支持 **综合研判 / 信令事务 / 媒体链路 / 现场排障** 四种视角，报告与追问均为流式输出，可随时停止。

新版分析中，AI 上下文的开头直接注入本地生成的 verdict、阶段结论和行动建议，并明确要求 AI **引用与复核**这些结论，而不是从裸统计重新猜一遍。AI 是可选联网服务，发行包不提供 API Key；可设置环境变量 `DEEPSEEK_API_KEY` 或在本机设置中保存自己的 Key（环境变量优先）。**请勿分享带密钥的应用配置**。没有 Key 时，规则诊断、媒体分析与报告导出完全可用；AI 给出的可能原因需结合报文或现场复测验证。

---

## 架构

```mermaid
flowchart TD
    EXE["便携包 · GB28181-Analyzer.exe"] --> SHELL["Native Shell 桌面窗口 · WebView2"]
    SHELL --> UI["Vue 3 工作台 · Pinia · ECharts"]
    UI <-->|"本机 HTTP /api/v1"| API["FastAPI 分析服务"]
    API --> TASK["任务调度与分析流水线"]
    TASK --> READ["TShark / Capinfos 读取抓包"]
    READ --> PARSE["SIP / SDP / RTP / RTCP 自研解析与会话关联"]
    PARSE --> MEDIA["PS / ES 提取 · FFmpeg / FFprobe"]
    PARSE --> RULE["规则诊断 · 一眼结论 · 根因链"]
    RULE --> DB["SQLite · 任务与分析结果"]
    MEDIA --> FILES["本机文件 · 重建视频与产物"]
    API --> DB
    API --> FILES
    API -. "用户确认后的结构化摘要与本地结论" .-> AI["DeepSeek API"]
```

默认应用数据目录为 `%LOCALAPPDATA%\GB28181 Analyzer`，历史任务与分析产物在重启后继续访问。清理任务前请先导出需要留存的报告和视频。[架构与解析设计](ARCHITECTURE.md)

---

## 适用范围与边界

项目面向 **Windows x64 单机离线排障**，不是团队数据库或监控平台。已有现场验收使用 73,049 个报文的抓包，覆盖自动分析、视频播放、报文跳转与报告导出；已有性能基线中 227.72 MiB 样本分析耗时约 160 秒、峰值内存约 2.55 GiB，实际结果随抓包内容与磁盘性能变化。[验收与性能基线](docs/FREEZE_V1_1.md)

已知边界：SR 时间轴尚未整体换算成墙钟时间；端点关系可核对，但多跳交互拓扑与团队数据库不在当前范围；默认 HTTP API 仅监听回环，Docker Compose 也只发布 `127.0.0.1:8080`，如需对外暴露必须自行配置认证与 TLS。[当前实现与已知限制](IMPLEMENTATION_STATUS.md) · [安全说明](SECURITY.md) · [开放 Issue](https://github.com/CiallorZ/gb28181-analyzer/issues)

---

## 开发与验证

```bash
# 后端
cd backend
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest tests/ -q
ruff check app tests

# 前端
cd frontend
npm ci
npm run lint
npm run test
npm run build
npm run budget
npm audit --audit-level=moderate --registry=https://registry.npmjs.org
```

也可以直接双击 `start-dev.bat`（Windows）或运行 `./start-dev.sh`。前端在 `frontend/`，后端在 `backend/`，桌面壳在 `desktop/` 与 `desktop-nsh/`，离线启动器与打包脚本在 `scripts/offline/`（离线单文件包目前不发布，实验性）。[开发环境与验证命令](CONTRIBUTING.md) · [发布流程](docs/RELEASE.md) · [更新记录](CHANGELOG.md) · [代码走查记录](docs/QUALITY-REVIEW-2026-11-28.md)

---

## 许可证

本项目使用 [MIT License](LICENSE)。你可以自由使用、复制、修改、合并、发布、分发、再许可和/或销售本软件的副本，前提是保留版权声明和许可声明。软件按「原样」提供，不作任何明示或暗示的保证；详情见 [LICENSE](LICENSE)。

`docs/` 中的截图与样例抓包用于说明本项目的功能；第三方工具（Wireshark / TShark、FFmpeg、Npcap、WebView2）各有独立许可证，运行依赖需自行遵守其许可条款。
