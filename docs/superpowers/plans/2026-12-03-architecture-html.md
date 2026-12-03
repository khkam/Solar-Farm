# Solar Farm 架构 HTML Implementation Plan

> **For agentic workers:** 使用 executing-plans 在本 Chat 内实施。用户已明确直接完成、不创建 worktree、不等待设计确认。

**Goal:** 离线打开一个 HTML，供前端与 agent 队友查看真实架构、全部接口映射与剧本协作。

**Architecture:** 内联 CSS / JavaScript / SVG；总览图按流类型高亮，节点详情连接接口目录；剧本用可逐步浏览的调用、ID、事件与等待条件表示。接口与工具清单从 app.py、contracts.py 和导出契约核对，不请求真实平台。

**Tech Stack:** 原生 HTML、SVG、JavaScript；Python 标准库检查源码一致性；已安装 Playwright + Edge 验证浏览器。

**Spec:** 本 Chat 的完整委托需求；docs/前端与 AI Agent API MCP 接入手册.md、docs/剧本 MCP 调用流程.md，源码为最终依据。

## Global Constraints

- 只新增架构 HTML 与必要说明/验证文件，不修改业务或数据，不调用付费模型、不发送外部消息。
- 50 HTTP = 48 业务（含 SSE）+ health + admin/clock；35 工具；PE27 / Ops24 / Mgr27。
- 中文文档风格，白色底、深灰文字、绿色数据流、紫色 MCP、琥珀色模拟干预；Microsoft YaHei 中文与本机 sans-serif；14–16px 正文。
- 实线表示源码已实现的关系，虚线表示待接入/协议要求；示例连接单独说明能力上限。

## Review Focus

- 前端实际是本地脚本，没有连新平台或 mock；不得将演示日志视为真实调用。
- MCP/REST 平行入口，权限 token 和模型 API key 分离，human 不进 MCP。
- partial 不能全量结案，换板不混用积灰六区间规则。
- 筛选无结果、窄屏、长路径、键盘操作与离线启动。
- SSE 游标和外部 runtime 的恢复不由平台快照自动完成。

### Task 1: 清单与架构页面

**Files:** docs/architecture.html、docs/verify_architecture.py。

- [x] 先写源码与 HTML 清单一致性检查；运行确认缺少页面时失败。
- [x] 写入离线 HTML、从 AST 与导出契约提取50接口/35工具及权限。
- [x] 实现总览、节点详情、流筛选、接口搜索/分组/角色筛选与 schema 查看。
- [x] 实现 main / partial / hardware / rain / shading / comm / daily 逐步流程，显示 API、ID、事件、等待及验收。
- [x] 源码一致性检查通过，Edge 离线交互检查通过，截图检查1366与窄屏布局。

### Task 2: 交付记录

**Files:** docs/architecture-validation.md。

- [x] 记录核查来源、真实连接/缺口、运行验证方法与结果。
- [x] 最终核对只改变约定范围；返回 HTML 绝对路径链接。

## 执行记录

- 已核查：main.js 无网络调用，scenario() 是本地剧本；没有接到 mock-northbound。
- 已核查：app.py 共用 Platform.call；MCP 为三个角色的 Streamable HTTP；未配置 CORS。
- 已核查：watch_events.py 漏 recovery_progress 与恢复型 incident.updated，只打印，不排队/执行模型。
- Ruling: 不做新设计审批与 worktree，遵循用户明确授权；不创建部署、不提交现有业务改动。
- Task 1 complete：源码清单与实际contracts构造核对通过；Edge离线检查44步骤、4屏宽、全部工具链接、全屏/缩放/平移通过。
- Task 2 complete：独立审查的MCP起点与时钟避让问题已修正，增加SVG端点/无关节点穿越检查，最终PASS；验证记录和截图已保存。
