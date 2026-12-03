# 架构 HTML 核查与验证记录

日期：2026-12-03（MYT）。交付入口：[architecture.html](architecture.html)。双击文件即可用浏览器离线打开，无需启动后端或安装依赖。

## 交付范围

- 内联 HTML / CSS / JavaScript / SVG，17 个节点、22 组有方向的关系。
- 总览支持节点详情、按流类型高亮、缩放、平移、重置与全屏；双端箭头代表请求与返回结果。
- 全量可搜索的 50 HTTP ↔ 35 MCP tools ↔ 角色 ↔ 前端建议模块 ↔ 剧本映射。工具详情包含完整输入 schema，REST 专有入口提供独立说明。
- main、partial、hardware、rain、shading、comm、daily 七套流程共44步，逐步呈现调用者、精确入口、ID传递、事件唤醒、等待条件和验收。
- 数据、密钥、权限、检查点、外部 runtime 恢复及源码阅读入口。

未改产品前端、后端业务或数据；未启动付费模型、未调用实时平台、未发送外部消息。HTML 内没有 token / API key。参数契约中的资源ID和剧本ID说明不代表实时运行状态。

## 源码现状

| 项目 | 已核查结论 | 依据 |
|---|---|---|
| 前端 | `frontend-3d/src/main.js` 的 `scenario()` 是本地脚本；角色工具文字、ID与结果为演示。未发现连接新平台或旧 mock 的 fetch / EventSource / WebSocket | main.js、core.js、showcase.js、dc.js、factory.js、模板与构建脚本 |
| 两个入口 | 同一个 FastAPI 进程提供 REST、SSE、三个角色的 Streamable HTTP MCP；MCP和REST工具映射共用 `Platform.call` | app.py、service.py |
| 工具口径 | 50 HTTP = 48业务（含SSE）+ health + admin/clock；35不同工具，PE27 / Ops24 / Mgr27 | app.py AST、contracts.py、tools.json、roles.json |
| runtime | connect_agent 只是单角色只读模型连接示例；watch_events 只是路由打印示例，内存游标不是可靠队列 | examples/connect_agent.py、watch_events.py |
| 恢复唤醒 | watch_events漏掉anomaly.recovery_progress及恢复型incident.updated，需要runtime订阅或定点复核 | watch_events.py recipients；service.py恢复事件 |
| 权限 | human只有REST；admin仅human；全站限功率需human；Mgr清洗批准需≤RM300且30天预计收益覆盖费用；ISO独立于APR；ESS dispatch / crew_visit未支持 | app.py authenticate、service.py _approval / _create_task / _propose_command、workflow_tools.py |
| 数据 | 正式out-v3只读SQLite，经Scene和DataEngine生成统一有效观测再公开；私有truth不直接给agent | data.py、sqlite_source.py、scenario.py |
| 恢复判定 | main需六个相邻5分钟可比恢复区间；partial只恢复4串；维修后需新鲜、可比、维修后功率/温度证据，不能混用规则 | data.py、service.py _verify_module_repairs |
| ISO | approved active且now<expires_at；14:00批准120分钟、15:00提交并提前结束；到场/最短维修工时不是当前后端强制条件 | workflow_tools.py |
| 检查点 | 平台支持停服lease、完整SQLite快照、身份/时钟/hash校验与可选runtime companion；不会自动恢复外部进程会话/队列/游标 | checkpoint.py |
| 浏览器网关 | app.py未配置CORS；同源代理/登录授权网关为建议，尚未实现；原生EventSource不能直接附带Authorization | app.py、接入手册 |

## 验证结果

### 清单与契约一致性

`verify_architecture.py` 通过：50条HTTP路由的方法、路径、工具映射与app.py逐项相等；35工具声明与导出JSON逐项相等；角色数量27/24/27；48业务口径正确；无外部依赖、无实时请求代码。

另使用后端现有venv只加载 `contracts.py`，核对实际构造的 `ROLES` 与导出 roles.json 一致，每个 `TOOLS.inputSchema` 与导出 tools.json 的 parameters 一致。未实例化平台或写入业务库。

### 浏览器交互与布局

使用已安装 Playwright 与无头 Microsoft Edge，直接打开 `file://`，结果 **PASS**。结果文件：[browser-results.json](architecture-checks/browser-results.json)。

- 5个视图、节点详情、节点关联接口范围、流高亮。
- 50 HTTP / 35 tools / 15 REST-only切换；PE27 / Ops24 / Mgr27；human仅REST说明；搜索、空结果、清空筛选。
- schema弹窗、关闭与Escape、全部44个步骤中的所有工具链接。
- 缩放、重置、平移、全屏进入/退出、键盘方向键切换页签。
- 375 / 768 / 1024 / 1440px宽度无body横向溢出，图和表可独立滚动；另人工查看1366px及375px截图。
- SVG节点文字不超出边框；每条关系线端点匹配声明节点；所有路径不穿越无关节点。
- 无JavaScript错误；没有HTTP或其他外部网络请求；源码阅读链接均指向存在的本地文件。

### 独立审查

独立只读审查确认清单、主要权限、真实/待接入区分和关键恢复规则一致。审查指出runtime→MCP初稿路径落在模型框内、human→clock穿过旧mock；均已修正，并增加几何回归检查验证。768px长字段溢出已通过minmax网格与换行修正。当前最终检查无未解决的重要问题。

### 可查看的截图

- [完整架构图](architecture-checks/diagram-full.png)
- [1366px总览页面](architecture-checks/overview-1366.png)
- [1366px维修步骤](architecture-checks/hardware-1366.png)
- [375px流程页面](architecture-checks/flows-375.png)

## 复查命令

在项目根目录PowerShell运行。清单验证只需Python标准库；此机器的默认python别名不可用，可使用现有后端venv：

```powershell
& '.\virtual-solar-farm\backend\.venv\Scripts\python.exe' '.\docs\verify_architecture.py'
```

浏览器验证使用本机Codex已安装的Playwright路径和Microsoft Edge：

```powershell
$env:PYTHONPATH = 'C:/Users/User/.codex/skills/webapp-testing/.runtime'
& 'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1130-87-0_26.1130.87.0_x64__3k8sg7r9htsxt\dependencies\python\python.exe' '.\docs\check_architecture_browser.py'
```

检查会在 `docs/architecture-checks` 更新本地截图与JSON，不调用业务API。浏览器自动化需要系统允许启动无头Edge；更换机器时请使用该环境可用的Python/Playwright路径。

## 验证限度

本次验证的是架构文档与当前源码的一致性及离线页面交互。未重跑后端业务测试，未运行外部多agent系统、真实模型或跨进程检查点彩排。前端接线、网关、持久化队列、恢复事件路由、runtime工时协议及完整09:45开场仍为明确标出的待实现/联调事项。
