# 前端与 AI Agent：Backend API / MCP 接入手册

版本日期：2026-12-03。以当前`vsf_platform`实现、35个工具契约及out-v3数据包为准。读者：前端、AI agent运行时、联调与演示人员。本文说明现有能力，不新增任何功能或隐含授权。

**数量口径：50个HTTP接口 = 48个业务接口（含SSE）+ /health + /admin/clock；35个不同MCP工具。** PE可发现27个、Ops24个、Manager27个，工具有重叠，不能将三者相加当作总数。三个MCP挂载入口及框架自带/docs等不计入50个REST/运维接口。

## 1. 接入方式与职责

| 使用方 | 入口 | 负责什么 |
|---|---|---|
| 前端 | `/api/v1/...` + `/api/v1/events` | 展示量测、状态、任务、审批、日志和报告；按实际授权提交操作 |
| PE / Ops / Manager agent | `/mcp/pe/`、`/mcp/ops/`、`/mcp/mgr/` | 经角色工具读取证据并执行本职动作 |
| Agent runtime | 带鉴权的SSE + 对应角色MCP连接 | 持久化事件、排队、唤醒agent、交接、重试、模拟时间提醒、恢复检查 |
| 业主/操作员 | human凭证的REST | 人工审批、演示时钟；没有human MCP入口 |

服务地址示例：`http://服务器IP:8001`。客户端不能把`0.0.0.0`当目标地址；另一台电脑的localhost也不是服务器。业务REST和MCP都用`Authorization: Bearer <对应角色token>`。角色由token决定，不能用body传agent=mgr提权。Ops token不能连Manager MCP。

前端建议走同源代理或自己的服务端网关。**当前后端没有配置CORS中间件**；跨域浏览器直接请求需要团队配置代理或明确补CORS。审批/时钟等human写操作应经操作员授权的网关处理，凭证放服务器环境变量，勿硬编码进前端或提示词。本文例子里的TOKEN都是占位符。

### 1.1 REST调用

```javascript
const base = '/vsf'; // 同源代理到 http://服务器IP:8001
// 此处假设网关按登录身份注入上游token；不要把human token打包到浏览器。
const response = await fetch(`${base}/api/v1/plants/plant-a/realtime`);
const result = await response.json();
if (!response.ok || !result.ok) throw new Error(result.error?.message ?? '请求失败');
renderPlant(result.data);
```

GET参数放query，数组用逗号分隔，布尔值true/false；不发送字符串`"null"`，可选query直接省略。POST/PATCH使用`Content-Type: application/json`，参数放JSON body，路径参数从路径提供。`Idempotency-Key`可覆盖body.idempotency_key，但同时提供时必须相同。路径参数不必重复写入body。

例如历史请求（实际客户端请用URLSearchParams，自动编码时区中的`+`）：

```text
GET /api/v1/history?ids=INV-09.PV07&metrics=baseline_ratio&start_time=2026-12-05T10%3A00%3A00%2B08%3A00&end_time=2026-12-05T10%3A25%3A00%2B08%3A00&interval=5m&comparable_only=true
```

### 1.2 MCP调用

使用仓库已有`examples/check_connection.py`检查鉴权与工具发现；`examples/connect_agent.py`提供Agents SDK连接示例。传输为标准Streamable HTTP。连接参数形状：

```python
params = {
    "url": "http://服务器IP:8001/mcp/pe/",
    "headers": {"Authorization": "Bearer <PE_TOKEN>"},
}
# MCPServerStreamableHttp(..., params=params, use_structured_content=True)
# 一个连接绑定一个角色；在Agent(mcp_servers=[server])中注册。
```

SDK通过MCP发现工具时不再重复注册同名function tools。若自行接Responses function calling，可使用backend/agent-tools/tools.json与roles.json，并自行把调用路由到对应角色服务；JSON声明本身不会执行工具。

### 1.3 统一响应、错误与重试

```json
{"ok":true,"summary":"供人阅读的摘要","as_of":"2026-12-05T10:25:00+08:00","data":{}}
```

```json
{"ok":false,"error":{"code":"conflict","message":"状态不允许当前操作","hint":"重新读取对象状态后处理"}}
```

前端展示取`data`，不要解析summary当作机器字段。MCP读取structuredContent，并检查`ok`及`isError`；传输成功不表示业务成功。`/health`例外：直接返回`ok/status/playback`，不套data。

| HTTP / code | 含义 | 处理 |
|---|---|---|
| 401 / not_allowed | 未提供有效token | 修正凭证，勿无限重试 |
| 403 / not_allowed | 角色或审批权限不符 | 转正确角色/human |
| 400 / invalid_argument | 参数、ID层级、时区或schema不合法 | 修正参数 |
| 404 / not_found | 当前对象/ID不存在 | 核对本轮返回的ID |
| 409 / conflict | 状态、恢复窗口、重复隔离或幂等参数冲突 | 先重新get对象，不盲目重试 |
| 422 / not_supported | schema里存在但实现不支持的动作等 | 调整方案/升级 |
| 503 / upstream_unavailable | 无量测或回放工作线程失败 | 区分未知量测与服务暂停；检查health/日志 |
| 500 | 未处理的服务异常 | 保存请求上下文并查服务日志 |

GET成功通常200；create_task/propose_command/handoff/log_step及create_incident成功201；其他新增POST（厂商单、隔离、报告、决定等）当前成功200。不要仅以201判断“已创建”。

可安全重试的写操作使用稳定idempotency_key。相同角色+操作+key+相同参数返回已有结果；改参数复用key会conflict。同一业务换新key可能重复派单。log_step/update_incident/普通审批决定等未提供该字段，不能擅自添加。网络超时先查已有关联对象，再决定重试。

### 1.4 参数、分页与历史的共同规则

严格function schema将nullable字段也列入required：模型输出应显式传null；手写REST/MCP调用可省略nullable字段，平台会补null。未知字段被拒绝。数组有值时至少一项，可空数组请用null；非空对象的必填子项必须完整。string默认最长4000字符，具体范围见工具表。

分页通常为`data.items / total / truncated / next_cursor`；get_optimizer_findings使用findings/daystats而非普通items。limit默认50、范围1–50，cursor是不可解释的续页值。只显示第一页时明确标识截断。

query_history：最多20个ids、8个metrics，且ids×metrics≤48；总预览最多48点。5m/15m窗口最多31天，长历史用1h/1d；window是MYT日内范围且起始早于结束。statistics是完整查询范围聚合统计，points可能被抽样，`sampling=bounded_preview`时不能拿预览点证明连续六个区间。恢复验收用短窗口，例如6串×6点=36点，并核对时间相邻、comparable及有效值。不能把kW的agg=sum直接当kWh；电量使用get_energy_report。

metric按资源实际字段选择：组串baseline_ratio/peer_ratio/power_kw/current_a/voltage_v；逆变器ac_power_kw/dc_power_kw/efficiency/internal_temp_c；EMI irradiance_w_m2；电表active_power_kw；ESS power_kw/soc；优化器output_power_w/peer_ratio/temp_c/temp_delta_c。不要给设备查询不属于它的字段。query_history只接受数值字段，不能查询state等字符串字段；可比过滤以该记录是否有comparable=true为准，设备类型不支持时不要盲目打开该过滤。

### 1.5 时间、单位、ID与状态

全部剧本时间采用MYT（UTC+8）。as_of为观测/响应截止时间，data_age_s为相对模拟当前时间的数据年龄；不要拿真实电脑时间判断模拟设备超时。源数据有未来行，但公开观测只到sim_now；预报允许未来有效时间，必须已发布。空值null代表未知，不能自动补零。

| 字段/对象 | 约定 |
|---|---|
| 常规功率/电量 | kW / kWh；优化器output_power_w是W |
| 电压/电流/温度/辐照 | V / A / °C / W/m² |
| 比例 | baseline_ratio、peer_ratio、efficiency、soc、rain_probability、cloud_cover、progress等通常0–1；显示百分数需×100 |
| 差值 | efficiency_delta为百分点；temp_delta_c为°C；balance_residual_pct为百分数 |
| 电表功率 | active_power_kw：正=出口，负=进口 |
| 储能功率 | power_kw：正=充电，负=放电 |
| 能量平衡 | 电表≈光伏AC×0.988−站内用电−ESS充电功率；不要直接比电表与逆变器和 |
| 收益 | 当前演示电价RM0.22/kWh，按plant元数据取值，不硬编码；revenue为估算 |
| 公共ID | plant-a / INV-09 / INV-09.PV07 / INV-12.PV03.M14 |
| 原始ID | STR-09-07、OPT-12-03-14是源资料标识，派任务优先使用公开ID |
| 业务ID | INC/T/APR/VT/ISO/RPT必须取本轮响应，不复制示例ID |

每日历史参考与实时比较值分开：设备`baseline`展示历史/物理/排程参照，`delta`展示当前偏差；组串baseline_ratio本身是实时值相对历史参考的比值，不是“昨天的功率”。全站有效同伴中位数→日比值中位数→前14个完整自然日最近秩P90，至少3个有效日、每日至少2小时，排除已知异常/计划停机。组串检测在10:00≤时间<15:00的可比数据上（在线、并网状态512、辐照≥300W/m²且非计划隔离），baseline_ratio<0.85连续六个相邻5分钟区间，恢复≥0.90连续六区间；不可比点不能拼接。

优化器日检要求POA≥500W/m²、有效覆盖至少2小时，功率比<0.8且温差>10°C的联合证据连续两个可比日；不可比日跳过、正常可比日打断。18:00发布日检，当前实时榜单可能已因低辐照为空。

| 对象 | 常见状态与渲染要点 |
|---|---|
| incident | open / investigating / awaiting_field / awaiting_approval / in_progress / resolved / closed |
| anomaly | open / closed；partial时保留open并展示recovered_targets/remaining_targets |
| task | pending_approval→queued→in_progress→completed；也可能failed/cancelled；queued可带waiting_reason |
| approval | pending→approved/rejected/expired；待审批120模拟分钟到期 |
| command | pending_approval→applied→verified/failed，也可能rejected；到期后效果结束 |
| vendor ticket | submitted→needs_evidence或visit_scheduled→technician_arrived→closed；按实际返回判断 |
| isolation | pending_approval→active/rejected→completed或expired；now必须严格早于expires_at才能换板 |
| report | submitted |

任务完成、量测恢复、异常关闭、事件结案是不同状态，不合成一个“完成”标记。SSE的`incident.updated`中`status=recovery_observed`是恢复提示，不是持久化incident.status枚举；收到后重新get_incident/list_anomalies。

## 2. 前端页面接线建议

| 页面/组件 | 初始化/刷新 | 后续事件与动作 |
|---|---|---|
| 电站概览 | GET plants；plant元数据；get_plant_status | telemetry.tick触发节流刷新；展示采样时间与未知值 |
| 设备列表/详情 | list_devices；批量realtime；单设备realtime/baseline | type选择与分页；展开INV后get_inverter_strings |
| 组串热力图 | get_inverter_strings / rank_strings | string.status_changed后刷新；不要只显示电流无基线 |
| 逐板详情 | get_optimizers；get_optimizer_findings；rank_optimizers | optimizer.daily_review刷新日检；同时显示实时comparable |
| 趋势/电量 | query_history / get_energy_report | 明示预览抽样与查询截止时间 |
| 告警/事件列表 | list_alarms / list_anomalies / REST GET incidents | alarm.*、anomaly.*、incident.*刷新列表与详情 |
| 事件时间线 | get_incident（最近50条） | incident.step / handoff增量提示后重读；当前无全量timeline分页接口 |
| 现场任务 | get_incident.linked.tasks→逐个get_task | task.waiting/started/completed/failed；取消走REST专有接口 |
| 审批面板 | list_approvals；REST GET approval详情 | approval.requested/decided；按approver_role决定按钮与权限 |
| 厂商与维修 | get_vendor_ticket / get_isolation | vendor_ticket.*、isolation.*、module.replacement_completed |
| Agent角色面板 | runtime本地状态+REST publish agent status | agent.status；服务不虚构模型正在思考 |
| 日报 | list_reports | report.submitted刷新；Markdown渲染应使用安全配置 |
| 演示控制 | /health；human POST /admin/clock | 显示paused/speed/data_end；普通agent无时钟工具 |

当前没有REST全量tasks/vendors/isolations列表端点，也没有MCP list_incidents。前端从GET incidents→get_incident.linked建立关联索引；运行时保存创建返回的ID和SSE状态。不要编造未实现的list_tasks/list_vendor_tickets接口。

## 3. HTTP接口完整目录（50个）

以下35个接口与工具共用业务实现。路径参数见`{...}`，GET余参放query，POST/PATCH余参放body；完整类型、枚举、输出和可复制参数模板见对应工具条目。MCP所有参数都放arguments对象。human可经REST调用这些业务接口，其他角色按工具白名单。

| 编号 | 方法与路径 | 功能 / MCP详细说明 | 参数位置 | 成功码 |
|---|---|---|---|---|
| A01 | `GET /api/v1/plants/{plant_id}/realtime` | [读取全站当前概况 / get_plant_status](#tool-get_plant_status) | path: plant_id；query: 无 | 200 |
| A02 | `GET /api/v1/plants/{plant_id}/devices` | [发现设备及拓扑 / list_devices](#tool-list_devices) | path: plant_id；query: type, state, limit, cursor | 200 |
| A03 | `GET /api/v1/devices/{device_id}/realtime` | [读取单个设备或组串量测 / get_device_realtime](#tool-get_device_realtime) | path: device_id；query: 无 | 200 |
| A04 | `GET /api/v1/devices/{device_id}/strings` | [读取某逆变器全部组串 / get_inverter_strings](#tool-get_inverter_strings) | path: device_id；query: 无 | 200 |
| A05 | `GET /api/v1/plants/{plant_id}/strings/ranking` | [对全站组串排序 / rank_strings](#tool-rank_strings) | path: plant_id；query: metric, order, limit, cursor | 200 |
| A06 | `GET /api/v1/strings/{string_id}/optimizers` | [读取一条组串的逐组件数据 / get_optimizers](#tool-get_optimizers) | path: string_id；query: 无 | 200 |
| A07 | `GET /api/v1/history` | [查询历史量测 / query_history](#tool-query_history) | query: ids, metrics, start_time, end_time, interval, agg, window, comparable_only | 200 |
| A08 | `GET /api/v1/plants/{plant_id}/energy` | [查询聚合电量与估算收益 / get_energy_report](#tool-get_energy_report) | path: plant_id；query: start_time, end_time, interval, limit, cursor | 200 |
| A09 | `POST /api/v1/analytics/loss` | [估算已观测损失 / estimate_loss](#tool-estimate_loss) | body: targets, start_time, end_time, method | 200 |
| A10 | `GET /api/v1/alarms` | [查询设备告警 / list_alarms](#tool-list_alarms) | query: plant_id, status, severity, device_id, start_time, end_time, limit, cursor | 200 |
| A11 | `GET /api/v1/analytics/anomalies` | [查询平台检测异常 / list_anomalies](#tool-list_anomalies) | query: plant_id, status, start_time, end_time, limit, cursor | 200 |
| A12 | `GET /api/v1/plants/{plant_id}/weather/forecast` | [查询已发布的天气预报 / get_weather_forecast](#tool-get_weather_forecast) | path: plant_id；query: hours | 200 |
| A13 | `GET /api/v1/assets` | [查询现场作业资源 / list_assets](#tool-list_assets) | query: type, limit, cursor | 200 |
| A14 | `GET /api/v1/incidents/{incident_id}` | [读取事件及关联证据 / get_incident](#tool-get_incident) | path: incident_id；query: 无 | 200 |
| A15 | `PATCH /api/v1/incidents/{incident_id}` | [更新调查、责任人与结论 / update_incident](#tool-update_incident) | path: incident_id；body: status, assignee, hypotheses, root_cause, est_loss_kwh, est_loss_value | 200 |
| A16 | `POST /api/v1/incidents/{incident_id}/steps` | [写可见证据或决策摘要 / log_step](#tool-log_step) | path: incident_id；body: kind, text | 201 |
| A17 | `POST /api/v1/incidents/{incident_id}/handoffs` | [交接事件给其他角色 / handoff](#tool-handoff) | path: incident_id；body: to, type, summary, payload, idempotency_key | 201 |
| A18 | `POST /api/v1/tasks` | [创建巡检或清洗任务 / create_task](#tool-create_task) | body: type, targets, asset_id, incident_id, reason, priority, scheduled_for, idempotency_key | 201 |
| A19 | `GET /api/v1/tasks/{task_id}` | [读取任务进度和结果 / get_task](#tool-get_task) | path: task_id；query: 无 | 200 |
| A20 | `POST /api/v1/commands` | [提交需审批的控制建议 / propose_command](#tool-propose_command) | body: type, targets, params, reason, incident_id, expected_effect, idempotency_key | 201 |
| A21 | `GET /api/v1/commands/{command_id}` | [读取控制审批与验证结果 / get_command](#tool-get_command) | path: command_id；query: 无 | 200 |
| A22 | `GET /api/v1/approvals` | [列出审批及成本收益 / list_approvals](#tool-list_approvals) | query: status, limit, cursor | 200 |
| A23 | `POST /api/v1/approvals/{approval_id}/decision` | [批准或拒绝任务/控制 / decide_approval](#tool-decide_approval) | path: approval_id；body: decision, comment | 200 |
| A24 | `GET /api/v1/history/search` | [搜索当前可见的历史案例 / search_history](#tool-search_history) | query: plant_id, query, device_id, start_time, end_time, limit, cursor | 200 |
| A25 | `GET /api/v1/plants/{plant_id}/optimizers/findings` | [读取已持久化的优化器日检 / get_optimizer_findings](#tool-get_optimizer_findings) | path: plant_id；query: day, limit, cursor | 200 |
| A26 | `GET /api/v1/plants/{plant_id}/optimizers/ranking` | [对当前可比组件排序 / rank_optimizers](#tool-rank_optimizers) | path: plant_id；query: metric, limit, cursor | 200 |
| A27 | `POST /api/v1/incidents` | [手动建立有证据的调查 / create_incident](#tool-create_incident) | body: title, targets, assignee, trigger, idempotency_key | 201 |
| A28 | `POST /api/v1/vendor-tickets` | [提交模拟硬件维修申请 / create_vendor_ticket](#tool-create_vendor_ticket) | body: target, incident_id, symptom, evidence, idempotency_key | 200 |
| A29 | `GET /api/v1/vendor-tickets/{ticket_id}` | [读取模拟厂商回复及预约 / get_vendor_ticket](#tool-get_vendor_ticket) | path: ticket_id；query: 无 | 200 |
| A30 | `POST /api/v1/isolations` | [申请组串临时隔离 / request_isolation](#tool-request_isolation) | body: target, incident_id, reason, duration_minutes, idempotency_key | 200 |
| A31 | `POST /api/v1/isolations/{isolation_id}/decision` | [批准或拒绝隔离 / decide_isolation](#tool-decide_isolation) | path: isolation_id；body: decision, comment, idempotency_key | 200 |
| A32 | `GET /api/v1/isolations/{isolation_id}` | [读取隔离与换板状态 / get_isolation](#tool-get_isolation) | path: isolation_id；query: 无 | 200 |
| A33 | `POST /api/v1/isolations/{isolation_id}/replacement` | [记录模拟换板完成 / complete_module_replacement](#tool-complete_module_replacement) | path: isolation_id；body: module_id, evidence, idempotency_key | 200 |
| A34 | `POST /api/v1/reports` | [保存agent编写的日报 / submit_report](#tool-submit_report) | body: plant_id, date, content, incident_ids, idempotency_key | 200 |
| A35 | `GET /api/v1/reports` | [查询已保存日报 / list_reports](#tool-list_reports) | query: plant_id, start_date, end_date, limit, cursor | 200 |

### 3.1 无一对一MCP工具的15个接口

#### A36 · 单个审批详情

`GET /api/v1/approvals/{approval_id}`

权限：任意有效角色。

参数：path.approval_id；无query/body。

输出与注意：返回完整approval对象，重点读approver_role、subject、cost、benefit、policy、status、decision。前端可按SSE提供的ID直接打开。

```http
GET /api/v1/approvals/APR-0001
```

#### A37 · 单设备历史参考与实时偏差

`GET /api/v1/devices/{device_id}/baseline`

权限：pe/ops/mgr/human。

参数：path.device_id。

输出与注意：data={device_id,as_of,baseline,delta}，与realtime的比较字段同源。组串可能没有baseline对象，完整baseline_ratio应读realtime。

```http
GET /api/v1/devices/INV-09/baseline
```

#### A38 · 读取源包历史业务记录

`GET /api/v1/plants/{plant_id}/history-records`

权限：任意有效角色。

参数：path.plant_id。

输出与注意：按当前时钟过滤的historical资料对象（如hist_incidents等）；不是本轮agent生成的业务工单。若无历史包可为空对象。

```http
GET /api/v1/plants/plant-a/history-records
```

#### A39 · 发现电站

`GET /api/v1/plants`

权限：任意有效角色。

参数：无。

输出与注意：data.items当前一个plant，含ID、名称、容量、时区、电价等。

```http
GET /api/v1/plants
```

#### A40 · 电站元数据

`GET /api/v1/plants/{plant_id}`

权限：任意有效角色。

参数：path.plant_id。

输出与注意：data含plant_id/name/address/经纬度/capacity_kwp/timezone/tariff_per_kwh/currency/device_counts等。

```http
GET /api/v1/plants/plant-a
```

#### A41 · 设备元数据

`GET /api/v1/devices/{device_id}`

权限：任意有效角色。

参数：path.device_id。

输出与注意：返回资源元数据与层级关系，不是完整厂商/保修查询。

```http
GET /api/v1/devices/INV-09
```

#### A42 · 组串元数据、当前量测及优化器ID

`GET /api/v1/strings/{string_id}`

权限：任意有效角色。

参数：path.string_id。

输出与注意：data合并组串元数据/量测，optimizers为子组件公开ID数组。

```http
GET /api/v1/strings/INV-12.PV03
```

#### A43 · 同类型设备批量快照

`GET /api/v1/plants/{plant_id}/devices/realtime`

权限：pe/ops/mgr/human。

参数：path.plant_id；query.type默认inverter。

输出与注意：data.items含第一批设备的realtime。当前只取list_devices第一页，未提供limit/cursor；要完整遍历大量优化器，应list_devices分页后逐个读或按串get_optimizers。

```http
GET /api/v1/plants/plant-a/devices/realtime?type=inverter
```

#### A44 · 单个设备告警详情

`GET /api/v1/alarms/{alarm_id}`

权限：任意有效角色。

参数：path.alarm_id。

输出与注意：返回alarm对象，不提供额外ack/清除控制。

```http
GET /api/v1/alarms/<本轮alarm_id>
```

#### A45 · 事件列表

`GET /api/v1/incidents`

权限：任意有效角色。

参数：query.status/assignee可省略；limit默认50范围1–50；cursor可省略。

输出与注意：data.items/total/truncated/next_cursor。筛选当前业务事件；这是REST专有入口，没有list_incidents MCP工具。

```http
GET /api/v1/incidents?assignee=pe&limit=20
```

#### A46 · 发布角色展示状态

`POST /api/v1/agents/{agent}/status`

权限：同名角色或human。

参数：path.agent=pe/ops/mgr；body.status必填 idle/thinking/walking/waiting，incident_id可选。

输出与注意：data.seq为agent.status事件序号；由runtime真实提交。成功200。

```http
POST /api/v1/agents/pe/status
{"status":"waiting","incident_id":"INC-0002"}
```

#### A47 · 取消任务

`POST /api/v1/tasks/{task_id}/cancel`

权限：任务created_by角色或human。

参数：path.task_id；无需body。

输出与注意：返回cancelled任务，待审批任务的pending approval会rejected，发task.failed（status=cancelled）。completed/failed任务返回conflict。没有对应MCP工具。

```http
POST /api/v1/tasks/T-0001/cancel
```

#### A48 · 订阅SSE事件

`GET /api/v1/events`

权限：任意有效角色。

参数：query.plant_id默认plant-a；since非负整数seq默认0。

输出与注意：text/event-stream，不是普通JSON响应。id=seq、event=type、data=完整事件；空闲heartbeat。见第5节。

```http
GET /api/v1/events?plant_id=plant-a&since=120
```

#### A49 · 健康与回放位置

`GET /health`

权限：无需鉴权。

参数：无。

输出与注意：不套data，返回ok/status/playback={time,paused,speed,data_end,end_of_data}。

```http
GET /health
```

#### A50 · 操作员控制回放

`POST /admin/clock`

权限：仅human。

参数：body.advance_minutes整数分钟、set_time含时区ISO、speed倍率、paused布尔，均可省略。

输出与注意：返回data.time/speed/paused/data_end。set_time优先于advance_minutes；不支持倒退，推进到数据末尾会停止。不用于agent决策或跳过待处理审批。成功200。

```http
POST /admin/clock
{"paused":true}
```

## 4. MCP工具完整说明（35个）

下表权限指各MCP角色可发现并调用的工具。human不连接MCP；有对应REST权限。每个条目的arguments是来自已保存调用示例的参数模板，包含null供严格schema参考；日期、业务ID、任务证据和幂等key必须替换为本轮实际值。示例跨参考数据/正式数据场景，不能按顺序直接整批执行，也不代表当前状态或当前测量值。


| 工具 | 功能 | pe | ops | mgr |
|---|---|---|---|---|
| [get_plant_status](#tool-get_plant_status) | 读取全站当前概况 | ✓ | ✓ | ✓ |
| [list_devices](#tool-list_devices) | 发现设备及拓扑 | ✓ | ✓ | — |
| [get_device_realtime](#tool-get_device_realtime) | 读取单个设备或组串量测 | ✓ | ✓ | ✓ |
| [get_inverter_strings](#tool-get_inverter_strings) | 读取某逆变器全部组串 | ✓ | — | — |
| [rank_strings](#tool-rank_strings) | 对全站组串排序 | ✓ | — | — |
| [get_optimizers](#tool-get_optimizers) | 读取一条组串的逐组件数据 | ✓ | ✓ | ✓ |
| [query_history](#tool-query_history) | 查询历史量测 | ✓ | — | ✓ |
| [get_energy_report](#tool-get_energy_report) | 查询聚合电量与估算收益 | ✓ | — | ✓ |
| [estimate_loss](#tool-estimate_loss) | 估算已观测损失 | ✓ | — | ✓ |
| [list_alarms](#tool-list_alarms) | 查询设备告警 | ✓ | ✓ | ✓ |
| [list_anomalies](#tool-list_anomalies) | 查询平台检测异常 | ✓ | ✓ | ✓ |
| [get_weather_forecast](#tool-get_weather_forecast) | 查询已发布的天气预报 | ✓ | ✓ | ✓ |
| [list_assets](#tool-list_assets) | 查询现场作业资源 | ✓ | ✓ | ✓ |
| [get_incident](#tool-get_incident) | 读取事件及关联证据 | ✓ | ✓ | ✓ |
| [update_incident](#tool-update_incident) | 更新调查、责任人与结论 | ✓ | ✓ | ✓ |
| [log_step](#tool-log_step) | 写可见证据或决策摘要 | ✓ | ✓ | ✓ |
| [handoff](#tool-handoff) | 交接事件给其他角色 | ✓ | ✓ | ✓ |
| [create_task](#tool-create_task) | 创建巡检或清洗任务 | — | ✓ | — |
| [get_task](#tool-get_task) | 读取任务进度和结果 | ✓ | ✓ | ✓ |
| [propose_command](#tool-propose_command) | 提交需审批的控制建议 | ✓ | — | — |
| [get_command](#tool-get_command) | 读取控制审批与验证结果 | ✓ | — | ✓ |
| [list_approvals](#tool-list_approvals) | 列出审批及成本收益 | — | — | ✓ |
| [decide_approval](#tool-decide_approval) | 批准或拒绝任务/控制 | — | — | ✓ |
| [search_history](#tool-search_history) | 搜索当前可见的历史案例 | ✓ | ✓ | ✓ |
| [get_optimizer_findings](#tool-get_optimizer_findings) | 读取已持久化的优化器日检 | ✓ | ✓ | ✓ |
| [rank_optimizers](#tool-rank_optimizers) | 对当前可比组件排序 | ✓ | ✓ | ✓ |
| [create_incident](#tool-create_incident) | 手动建立有证据的调查 | ✓ | ✓ | ✓ |
| [create_vendor_ticket](#tool-create_vendor_ticket) | 提交模拟硬件维修申请 | — | ✓ | — |
| [get_vendor_ticket](#tool-get_vendor_ticket) | 读取模拟厂商回复及预约 | ✓ | ✓ | ✓ |
| [request_isolation](#tool-request_isolation) | 申请组串临时隔离 | — | ✓ | — |
| [decide_isolation](#tool-decide_isolation) | 批准或拒绝隔离 | — | — | ✓ |
| [get_isolation](#tool-get_isolation) | 读取隔离与换板状态 | ✓ | ✓ | ✓ |
| [complete_module_replacement](#tool-complete_module_replacement) | 记录模拟换板完成 | — | ✓ | — |
| [submit_report](#tool-submit_report) | 保存agent编写的日报 | — | — | ✓ |
| [list_reports](#tool-list_reports) | 查询已保存日报 | ✓ | ✓ | ✓ |

<a id="tool-get_plant_status"></a>

### M01 · get_plant_status：读取全站当前概况

概览卡片、并网状态、今日电量和异常数量。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/realtime`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |

返回`data`：`ac_power_kw`为光伏AC功率；`export_power_kw`为净上网功率；另有`energy_today_kwh`、`revenue_today`、`open_alarms`、`open_incidents`、`baseline`、`delta`、`pr_comparable`。

调用注意：通讯不完整时全站AC可能为null；不能将净上网下降直接视为光伏损失。

arguments模板：

```json
{
  "plant_id": "plant-a"
}
```


<a id="tool-list_devices"></a>

### M02 · list_devices：发现设备及拓扑

先取得有效设备ID，再查询量测或打开详情。

权限：pe、ops；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/devices`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `type` | string/null | 可省略/null | 设备类型筛选；枚举：inverter, emi, meter, ess, optimizer, power_sensor, ac_distribution, logger, null；最长字符4000 |
| `state` | string/null | 可省略/null | 设备可读状态筛选；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`为设备元数据，含ID、type及所属关系；附分页字段。

调用注意：不列出type=string；组串从get_inverter_strings取得。批量遍历必须跟进next_cursor。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "type": "inverter",
  "state": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-get_device_realtime"></a>

### M03 · get_device_realtime：读取单个设备或组串量测

读逆变器、EMI、电表、ESS、配电柜、组串及优化器。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/devices/{device_id}/realtime`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `device_id` | string | 必填 | 设备公开ID；量测接口也接受组串/组件ID；最长字符4000 |

返回`data`：按设备类型返回不同字段；共同关注`as_of`、`data_age_s`。设备比较有`baseline`/`delta`；组串有`baseline_ratio`、`peer_ratio`、`comparable`、`low_run`、`recovery_run`。

调用注意：输出不是固定的一套传感器字段；没有观测可能返回upstream_unavailable。组串device_id也接受INV-09.PV07。

arguments模板：

```json
{
  "device_id": "INV-12.PV03"
}
```


<a id="tool-get_inverter_strings"></a>

### M04 · get_inverter_strings：读取某逆变器全部组串

定位INV-09六条弱串，前端展示18串面板。

权限：pe；human可经REST调用。REST：`GET /api/v1/devices/{device_id}/strings`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `inverter_id` | string | 必填 | 逆变器公开ID，例如INV-09；最长字符4000 |

返回`data`：`items`含string_id、inverter_id、voltage_v、current_a、power_kw、peer_ratio、baseline_ratio、status、comparable和时间。

调用注意：MCP参数叫inverter_id；REST路径变量叫device_id。

arguments模板：

```json
{
  "inverter_id": "INV-09"
}
```


<a id="tool-rank_strings"></a>

### M05 · rank_strings：对全站组串排序

发现低比值或高估计损失目标。

权限：pe；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/strings/ranking`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `metric` | string/null | 可省略/null | 排序指标；rank_strings默认baseline_ratio，rank_optimizers必须显式指定；枚举：baseline_ratio, peer_ratio, est_loss_today_kwh, power_kw, current_a, null；最长字符4000 |
| `order` | string/null | 可省略/null | 排序方向，默认asc；枚举：asc, desc, null；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`为有对应排序指标的组串，附分页字段。

调用注意：默认baseline_ratio升序；排行不等于已确认故障，仍要检查可比条件和历史。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "metric": null,
  "order": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-get_optimizers"></a>

### M06 · get_optimizers：读取一条组串的逐组件数据

定位同串中功率偏低且偏热的具体板件，复核换板后表现。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/strings/{string_id}/optimizers`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `string_id` | string | 必填 | 组串公开ID，例如INV-12.PV03；最长字符4000 |

返回`data`：`items`含`device_id`（公开组件ID）、`string_id`、`output_power_w`、电压/电流、`temp_c`、`peer_ratio`、`temp_delta_c`、`online`、`comparable`、`as_of`。

调用注意：这是逐板量测查询，不是修改优化器。当前数据仅INV-12有396个优化器；其他组串可能返回空items。功率单位W。

arguments模板：

```json
{
  "string_id": "INV-12.PV03"
}
```


<a id="tool-query_history"></a>

### M07 · query_history：查询历史量测

趋势图、六区间异常证据、清洗/维修前后对比。

权限：pe、mgr；human可经REST调用。REST：`GET /api/v1/history`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `ids` | array | 必填 | 待查询的公开资源ID数组；最少项1；最多项20 |
| `metrics` | array | 必填 | 量测字段名数组，取对应资源实际数值字段；最少项1；最多项8 |
| `start_time` | string | 必填 | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string | 必填 | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `interval` | string | 必填 | 聚合时间粒度；枚举：5m, 15m, 1h, 1d；最长字符4000 |
| `agg` | string/null | 可省略/null | 聚合方法，默认avg；枚举：avg, min, max, last, sum, null；最长字符4000 |
| `window` | string/null | 可省略/null | 每天MYT时间窗口，例如10:00-15:00，不跨午夜；最长字符4000 |
| `comparable_only` | boolean/null | 可省略/null | true时排除不可比观测 |

返回`data`：`series[]`含id、metric、`points:[[时间,数值],…]`及`statistics:{count,min,max,avg}`；外层有interval、agg、window、total、truncated、sampling。

调用注意：最多48个返回预览点，统计覆盖所请求完整可见范围；不是原始数据导出接口。详情见共同历史规则。

arguments模板：

```json
{
  "ids": [
    "INV-09.PV07"
  ],
  "metrics": [
    "baseline_ratio"
  ],
  "interval": "1h",
  "start_time": "2026-11-28T00:00:00+08:00",
  "end_time": "2026-11-29T10:25:00+08:00",
  "agg": null,
  "window": null,
  "comparable_only": null
}
```


<a id="tool-get_energy_report"></a>

### M08 · get_energy_report：查询聚合电量与估算收益

日报、月报和收益图。

权限：pe、mgr；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/energy`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `start_time` | string | 必填 | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string | 必填 | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `interval` | string | 必填 | 聚合时间粒度；枚举：1h, 1d, 1mo, 1y；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items[]`有time、energy_kwh、on_grid_kwh、consumption_kwh、irradiation_kwh_m2、theoretical_kwh、performance_ratio、specific_yield_kwh_kwp、revenue；附interval及分页。

调用注意：revenue按光伏发电量×演示电价估算，不等于电表结算收入。未来观测不会返回。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "interval": "1d",
  "start_time": "2026-11-28T00:00:00+08:00",
  "end_time": "2026-11-29T10:25:00+08:00",
  "limit": null,
  "cursor": null
}
```


<a id="tool-estimate_loss"></a>

### M09 · estimate_loss：估算已观测损失

决定是否维护、写事件损失证据。

权限：pe、mgr；human可经REST调用。REST：`POST /api/v1/analytics/loss`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `targets` | array | 必填 | 动作或估算的目标ID数组；具体允许层级见工具注意事项；最少项1；最多项216 |
| `start_time` | string | 必填 | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string | 必填 | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `method` | string/null | 可省略/null | 损失估算方法，默认peer_median；baseline需显式指定；枚举：peer_median, baseline, null；最长字符4000 |

返回`data`：`expected_kwh`、`actual_kwh`、`loss_kwh`、`loss_value`、`loss_per_day_kwh`、method、assumptions。

调用注意：目标支持组串/逆变器；该工具算已观测窗口损失，30天审批收益读取approval.benefit，不要把二者混同。

arguments模板：

```json
{
  "targets": [
    "INV-09.PV07",
    "INV-09.PV08",
    "INV-09.PV09",
    "INV-09.PV10",
    "INV-09.PV11",
    "INV-09.PV12"
  ],
  "start_time": "2026-11-28T00:00:00+08:00",
  "end_time": "2026-11-29T10:25:00+08:00",
  "method": null
}
```


<a id="tool-list_alarms"></a>

### M10 · list_alarms：查询设备告警

区分设备自报故障与平台数据异常。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/alarms`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `status` | string/null | 可省略/null | 告警状态筛选；枚举：active, cleared, null；最长字符4000 |
| `severity` | string/null | 可省略/null | 设备告警级别筛选；枚举：critical, major, minor, warning, null；最长字符4000 |
| `device_id` | string/null | 可省略/null | 设备公开ID；量测接口也接受组串/组件ID；最长字符4000 |
| `start_time` | string/null | 可省略/null | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string/null | 可省略/null | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`含alarm_id、device_id、severity、status、发生/清除时间及关联incident_id等。

调用注意：积灰可以没有任何设备告警；时间过滤针对raised_at，不是“期间曾经处于active”的区间相交查询。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "status": null,
  "severity": null,
  "device_id": null,
  "start_time": null,
  "end_time": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-list_anomalies"></a>

### M11 · list_anomalies：查询平台检测异常

获取自动生成的异常及已关联的事件。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/analytics/anomalies`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `status` | string/null | 可省略/null | 平台异常状态筛选；枚举：open, closed, null；最长字符4000 |
| `start_time` | string/null | 可省略/null | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string/null | 可省略/null | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`含anomaly_id、rule、targets、started_at、detected_at、status、incident_id；恢复过程中可能有recovered_targets、remaining_targets、recovery_evidence_at。

调用注意：anomaly.detected已经生成incident；不要再create_incident重复建单。时间过滤针对started_at。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "status": "open",
  "start_time": null,
  "end_time": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-get_weather_forecast"></a>

### M12 · get_weather_forecast：查询已发布的天气预报

规划巡检、查看飞行风险和降雨概率。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/weather/forecast`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `hours` | integer/null | 可省略/null | 预报小时数，默认6；最小1；最大48 |

返回`data`：`items`按有效时间列出预报，含time/issued_at、rain_probability、cloud_cover、irradiance_forecast_w_m2、wind_speed_m_s等，未知为null。

调用注意：不是当前实测天气/雨后查询。未来有效时间可见，但issued_at不能晚于当前模拟时钟。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "hours": 6
}
```


<a id="tool-list_assets"></a>

### M13 · list_assets：查询现场作业资源

选择无人机、清洗机器人或班组，检查状态和电池。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/assets`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `type` | string/null | 可省略/null | 现场资源类型筛选；枚举：drone, cleaning_robot, crew, null；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`是资源对象，含asset_id、type、state及对应资源属性。

调用注意：这是D-01/D-02/R-09等作业资源，不是组件保修、厂商或完整设备资产档案。

arguments模板：

```json
{
  "type": "drone",
  "limit": null,
  "cursor": null
}
```


<a id="tool-get_incident"></a>

### M14 · get_incident：读取事件及关联证据

事件详情页、角色接手、审批前阅读上下文。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/incidents/{incident_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `incident_id` | string | 必填 | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |

返回`data`：事件字段加`linked`（tasks、commands、approvals、vendor_tickets、isolations）与`timeline`（最近50条）；当前metrics可能为空对象。

调用注意：不要只读标题就行动；任务、工单、隔离的最新状态再用对应get工具查询。

arguments模板：

```json
{
  "incident_id": "INC-0001"
}
```


<a id="tool-update_incident"></a>

### M15 · update_incident：更新调查、责任人与结论

记录假设、损失、阶段状态；数据恢复后结案。

权限：pe、ops、mgr；human可经REST调用。REST：`PATCH /api/v1/incidents/{incident_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `incident_id` | string | 必填 | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `status` | string/null | 可省略/null | 设置事件阶段状态；枚举：open, investigating, awaiting_field, awaiting_approval, in_progress, resolved, closed, null；最长字符4000 |
| `assignee` | string/null | 可省略/null | 责任角色pe/ops/mgr；枚举：pe, ops, mgr, null；最长字符4000 |
| `hypotheses` | array/null | 可省略/null | 候选原因数组；每项cause及0–1 confidence；最少项1；最多项216 |
| `hypotheses[].cause` | string | 必填 | 原因描述；最长字符4000 |
| `hypotheses[].confidence` | number | 必填 | 置信度0–1；最小0；最大1 |
| `root_cause` | object/null | 可省略/null | 已确认原因及证据引用对象 |
| `root_cause.cause` | string | 必填 | 原因描述；最长字符4000 |
| `root_cause.evidence` | array | 必填 | 已有任务/异常/组件日检等证据引用数组；最少项1；最多项216 |
| `est_loss_kwh` | number/null | 可省略/null | 事件估计损失，kWh；最小0 |
| `est_loss_value` | number/null | 可省略/null | 事件估计损失金额，RM；最小0 |

返回`data`：返回更新后的事件及linked/timeline。hypotheses是cause/confidence数组；root_cause是cause/evidence对象。

调用注意：null字段表示本次不修改，不能用null清空已有值。非human结案会校验自动异常恢复及组件维修恢复，失败返回conflict。

arguments模板：

```json
{
  "incident_id": "INC-0001",
  "status": "resolved",
  "assignee": null,
  "hypotheses": null,
  "root_cause": null,
  "est_loss_kwh": null,
  "est_loss_value": null
}
```


<a id="tool-log_step"></a>

### M16 · log_step：写可见证据或决策摘要

让前端时间线显示agent查到什么、为何行动。

权限：pe、ops、mgr；human可经REST调用。REST：`POST /api/v1/incidents/{incident_id}/steps`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `incident_id` | string | 必填 | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `kind` | string | 必填 | 可见步骤类型或触发来源，按所属工具定义；枚举：trigger, thought, action, observation, decision, result；最长字符4000 |
| `text` | string | 必填 | 简短可见证据/决策摘要；最长字符4000 |

返回`data`：`incident_id`、`agent`、`recorded:true`，并产生incident.step。

调用注意：只写简短事实、证据和结论；不要提交隐藏思维链。thought是允许的可见摘要类型，不要求内部推理。

arguments模板：

```json
{
  "incident_id": "INC-0001",
  "kind": "observation",
  "text": "Six strings remain below the fixed baseline with adequate irradiance."
}
```


<a id="tool-handoff"></a>

### M17 · handoff：交接事件给其他角色

PE请求Ops巡检、Ops提交清洗建议、向Manager升级。

权限：pe、ops、mgr；human可经REST调用。REST：`POST /api/v1/incidents/{incident_id}/handoffs`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `incident_id` | string | 必填 | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `to` | string | 必填 | 交接接收角色；枚举：pe, ops, mgr；最长字符4000 |
| `type` | string | 必填 | 交接业务类型；枚举：inspection_request, cleaning_proposal, work_order, report；最长字符4000 |
| `summary` | string | 必填 | 简短交接要求/结果；最长字符4000 |
| `payload` | object/null | 可省略/null | 结构化交接附加信息 |
| `payload.targets` | array/null | 可省略/null | 动作或估算的目标ID数组；具体允许层级见工具注意事项；最少项1；最多项216 |
| `payload.task_ids` | array/null | 可省略/null | 关联任务ID数组；最少项1；最多项216 |
| `payload.note` | string/null | 可省略/null | 附加说明；最长字符4000 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：`incident_id`与新的`assignee`，并发出handoff事件。

调用注意：会变更归属，但不会自动调用另一位agent。runtime消费data.to并排队；payload可带targets、task_ids、note。

arguments模板：

```json
{
  "incident_id": "INC-0001",
  "to": "ops",
  "type": "inspection_request",
  "summary": "Inspect the six weak strings.",
  "idempotency_key": "demo-handoff",
  "payload": null
}
```


<a id="tool-create_task"></a>

### M18 · create_task：创建巡检或清洗任务

Ops派无人机巡检；确认积灰后发起清洗审批。

权限：ops；human可经REST调用。REST：`POST /api/v1/tasks`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `type` | string | 必填 | 作业任务类型；枚举：drone_inspection, robot_cleaning, crew_visit；最长字符4000 |
| `targets` | array | 必填 | 动作或估算的目标ID数组；具体允许层级见工具注意事项；最少项1；最多项216 |
| `asset_id` | string/null | 可省略/null | 具体资源ID，例如D-02/R-09；空则尝试分配；最长字符4000 |
| `incident_id` | string/null | 可省略/null | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `reason` | string | 必填 | 行动理由与已有证据；最长字符4000 |
| `priority` | string/null | 可省略/null | 优先级，默认medium；枚举：low, medium, high, null；最长字符4000 |
| `scheduled_for` | string/null | 可省略/null | 含时区的计划时间；空为立即请求；最长字符4000 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：task对象：task_id、type、targets、asset_id、incident_id、est_cost、currency、status、eta、started_at、completed_at、result、progress、approval_id等。

调用注意：同一逆变器下的组串target。无人机6模拟分钟；清洗RM50/串、4+1.5×串数分钟，先pending_approval。crew_visit虽然在schema枚举内，当前返回not_supported。没有RGB/热成像mode参数。

arguments模板：

```json
{
  "type": "robot_cleaning",
  "targets": [
    "INV-09.PV07",
    "INV-09.PV08",
    "INV-09.PV09",
    "INV-09.PV10",
    "INV-09.PV11",
    "INV-09.PV12"
  ],
  "asset_id": "R-09",
  "incident_id": "INC-0002",
  "reason": "Confirmed soiling",
  "idempotency_key": "clean",
  "priority": null,
  "scheduled_for": null
}
```


<a id="tool-get_task"></a>

### M19 · get_task：读取任务进度和结果

SSE到达后复查详情，展示进度与巡检/清洗结果。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/tasks/{task_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `task_id` | string | 必填 | 本轮返回的T任务ID；最长字符4000 |

返回`data`：返回task对象；只有完成后result可用，可能含finding、coverage、targets或逐串结果等，按type和实际返回渲染。

调用注意：result是结构化模拟证据，image_url可能为null；不能声称有真实照片。completed不等于事件已恢复。

arguments模板：

```json
{
  "task_id": "T-0002"
}
```


<a id="tool-propose_command"></a>

### M20 · propose_command：提交需审批的控制建议

仅在确有控制需求时提议全站限功率。

权限：pe；human可经REST调用。REST：`POST /api/v1/commands`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `type` | string | 必填 | 控制指令类型；枚举：inverter_power_limit, ess_dispatch；最长字符4000 |
| `targets` | array | 必填 | 动作或估算的目标ID数组；具体允许层级见工具注意事项；最少项1；最多项216 |
| `params` | object | 必填 | 控制参数对象；不支持的字段保持null |
| `params.limit_kw` | number/null | 可省略/null | 全站功率上限kW，与limit_ratio二选一；最小0 |
| `params.limit_ratio` | number/null | 可省略/null | 全站额定功率比例0–1，与limit_kw二选一；最小0；最大1 |
| `params.until` | string/null | 可省略/null | 含时区的控制效果到期时间，必须在未来；最长字符4000 |
| `params.mode` | string/null | 可省略/null | ESS模式；当前不支持；枚举：force_charge, force_discharge, auto, null；最长字符4000 |
| `params.power_kw` | number/null | 可省略/null | ESS控制功率；当前不支持；最小0 |
| `params.target_soc` | number/null | 可省略/null | ESS目标SOC；当前不支持；最小0；最大1 |
| `params.duration_min` | integer/null | 可省略/null | ESS持续分钟数；当前不支持；最小1 |
| `reason` | string | 必填 | 行动理由与已有证据；最长字符4000 |
| `incident_id` | string/null | 可省略/null | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `expected_effect` | object/null | 可省略/null | 预期效果对象 |
| `expected_effect.saved_kwh` | number | 必填 | 预计节省电量kWh；最小0 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：command_id、type、targets、params、status、verification、approval_id、创建信息。

调用注意：当前只实现inverter_power_limit且targets=[plant-a]；limit_kw或limit_ratio二选一，until为未来时刻，全站AC额定2220kW。始终human审批；单逆变器控制及ess_dispatch不支持。普通积灰剧本无需调用。

arguments模板：

```json
{
  "type": "inverter_power_limit",
  "targets": [
    "plant-a"
  ],
  "params": {
    "limit_kw": 1000,
    "until": "2026-11-29T13:00:00+08:00",
    "limit_ratio": null,
    "mode": null,
    "power_kw": null,
    "target_soc": null,
    "duration_min": null
  },
  "reason": "Human-approval example only",
  "idempotency_key": "demo-proposal",
  "incident_id": null,
  "expected_effect": null
}
```


<a id="tool-get_command"></a>

### M21 · get_command：读取控制审批与验证结果

确认是否已应用以及量测验证是否通过。

权限：pe、mgr；human可经REST调用。REST：`GET /api/v1/commands/{command_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `command_id` | string | 必填 | 本轮返回的CMD指令ID；最长字符4000 |

返回`data`：command对象，含status、verification和approval_id。

调用注意：到until后控制效果失效，即使业务记录曾verified也不表示永久限功率。未及时验证可能failed。

arguments模板：

```json
{
  "command_id": "CMD-0001"
}
```


<a id="tool-list_approvals"></a>

### M22 · list_approvals：列出审批及成本收益

Manager/操作员展示待审批列表并核对权限。

权限：mgr；human可经REST调用。REST：`GET /api/v1/approvals`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `status` | string/null | 可省略/null | 审批状态筛选，默认pending；枚举：pending, approved, rejected, expired, null；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`含approval_id、subject、requested_by、approver_role、cost、benefit、policy、status、decision、incident_id；benefit含projected_30d_benefit、horizon_days、payback_days及证据/假设。

调用注意：默认仅pending。单次≤RM300且30天收益覆盖费用才可给Manager，其余human；不能仅检查cost。审批120模拟分钟过期。隔离走独立ISO审批。

arguments模板：

```json
{
  "status": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-decide_approval"></a>

### M23 · decide_approval：批准或拒绝任务/控制

Manager按政策批清洗，human处理超限、收益不足或控制。

权限：mgr；human可经REST调用。REST：`POST /api/v1/approvals/{approval_id}/decision`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `approval_id` | string | 必填 | 本轮返回的APR审批ID；最长字符4000 |
| `decision` | string | 必填 | approve批准或reject拒绝；枚举：approve, reject；最长字符4000 |
| `comment` | string/null | 可省略/null | 简短审批理由；最长字符4000 |

返回`data`：返回更新的approval；subject指向task或command。

调用注意：Manager不能代批human-only。用approval_id而非task_id；approval过期后不能继续批准。任务批准后可能仍因天气排队。

arguments模板：

```json
{
  "approval_id": "APR-0001",
  "decision": "approve",
  "comment": null
}
```


<a id="tool-search_history"></a>

### M24 · search_history：搜索当前可见的历史案例

调查相似故障、查看既往工单处理经验。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/history/search`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `query` | string/null | 可省略/null | 文本关键词过滤；最长字符4000 |
| `device_id` | string/null | 可省略/null | 设备公开ID；量测接口也接受组串/组件ID；最长字符4000 |
| `start_time` | string/null | 可省略/null | 含时区的ISO起始时间；GET也接受from；最长字符4000 |
| `end_time` | string/null | 可省略/null | 含时区的ISO结束时间；GET也接受to；不提供未来观测；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`为可见历史事件/任务/工单/审批记录，附as_of、start_time、end_time和分页。

调用注意：不是query_history数值曲线。历史soiling案例可能在其他逆变器，限制device_id=INV-09可能搜不到。历史记录不代表本次agent已经执行动作。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "query": "soiling",
  "device_id": null,
  "start_time": null,
  "end_time": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-get_optimizer_findings"></a>

### M25 · get_optimizer_findings：读取已持久化的优化器日检

18:00日检后发现长期功率/温度联合异常。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/optimizers/findings`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `day` | string/null | 可省略/null | MYT日检日期YYYY-MM-DD；空为最近完成日检；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：day、pending、findings、finding_total、daystats、evidence_at及分页字段；findings有device_id、覆盖分钟、日比值/温差中位数、连续可比日等。

调用注意：day=null取最近完成日检；pending=true不是正常结论。首次12/2发现；不可比日跳过，正常可比日打断连续性。过去finding可能保留并标current_resolution。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "day": null,
  "limit": null,
  "cursor": null
}
```


<a id="tool-rank_optimizers"></a>

### M26 · rank_optimizers：对当前可比组件排序

在高辐照时定位低功率或高温组件。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/plants/{plant_id}/optimizers/ranking`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `metric` | string | 必填 | 排序指标；rank_strings默认baseline_ratio，rank_optimizers必须显式指定；枚举：peer_ratio, temp_delta_c；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`加metric、as_of、irradiance_threshold_w_m2=500和分页。

调用注意：peer_ratio越低越靠前，temp_delta_c越高越靠前。18:00可能没有可比实时样本，空榜不等于日检异常恢复。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "metric": "temp_delta_c",
  "limit": null,
  "cursor": null
}
```


<a id="tool-create_incident"></a>

### M27 · create_incident：手动建立有证据的调查

为优化器日检或非自动故障建立工作事件。

权限：pe、ops、mgr；human可经REST调用。REST：`POST /api/v1/incidents`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `title` | string | 必填 | 调查标题；最长字符4000 |
| `targets` | array | 必填 | 动作或估算的目标ID数组；具体允许层级见工具注意事项；最少项1；最多项216 |
| `assignee` | string/null | 可省略/null | 责任角色pe/ops/mgr；枚举：pe, ops, mgr, null；最长字符4000 |
| `trigger` | object/null | 可省略/null | 触发来源对象，kind及可空id |
| `trigger.kind` | string | 必填 | 可见步骤类型或触发来源，按所属工具定义；最长字符4000 |
| `trigger.id` | string/null | 可省略/null | 已有触发事件/证据记录ID；最长字符4000 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：incident_id、title、targets、status、assignee、trigger、hypotheses、root_cause和创建时间等。

调用注意：自动组串异常已建单，不要重复创建。日检跨日重复命中需runtime关联已有目标事件，稳定key不能替代全部业务去重。

arguments模板：

```json
{
  "title": "Persistent module power/temperature deviation",
  "targets": [
    "INV-12.PV03.M14"
  ],
  "idempotency_key": "micro",
  "assignee": null,
  "trigger": null
}
```


<a id="tool-create_vendor_ticket"></a>

### M28 · create_vendor_ticket：提交模拟硬件维修申请

Ops提交组件异常与已存在的硬件证据。

权限：ops；human可经REST调用。REST：`POST /api/v1/vendor-tickets`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `target` | string | 必填 | 单一目标公开ID，隔离必须整串；最长字符4000 |
| `incident_id` | string/null | 可省略/null | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `symptom` | string | 必填 | 观察到的硬件异常症状；最长字符4000 |
| `evidence` | array | 必填 | 已有任务/异常/组件日检等证据引用数组；最少项1；最多项20 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：ticket_id、status、evidence、hardware_evidence、reply_due_at、reply、visit_at、visited_at、simulated；warranty_decision与charge_rm可为null。

调用注意：不会发送外部消息，不作保修/免费结论。evidence可用task:T-…、异常引用或optimizer:组件ID@YYYY-MM-DD，必须是真实可见且相关的证据。不足可能needs_evidence。

arguments模板：

```json
{
  "target": "INV-12.PV03.M14",
  "incident_id": "INC-0001",
  "symptom": "Observed module power deficit and excess temperature",
  "evidence": [
    "optimizer:INV-12.PV03.M14@2026-12-02",
    "task:T-0001"
  ],
  "idempotency_key": "vendor"
}
```


<a id="tool-get_vendor_ticket"></a>

### M29 · get_vendor_ticket：读取模拟厂商回复及预约

等待受理、读取已公布预约、确认技术员到场。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/vendor-tickets/{ticket_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `ticket_id` | string | 必填 | 本轮返回的VT维修申请ID；最长字符4000 |

返回`data`：返回vendor ticket；随回放更新reply、visit_at、visited_at、status，修复验收后可能有closed_at/resolution。

调用注意：visit_scheduled不是technician_arrived。当前没有向同一ticket追加证据的接口；需要补证时新建有更强证据的请求并在事件关联旧单。

arguments模板：

```json
{
  "ticket_id": "VT-0001"
}
```


<a id="tool-request_isolation"></a>

### M30 · request_isolation：申请组串临时隔离

模拟换板前申请Manager授权。

权限：ops；human可经REST调用。REST：`POST /api/v1/isolations`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `target` | string | 必填 | 单一目标公开ID，隔离必须整串；最长字符4000 |
| `incident_id` | string/null | 可省略/null | 本轮返回的INC事件ID；可空时表示不绑定事件；最长字符4000 |
| `reason` | string | 必填 | 行动理由与已有证据；最长字符4000 |
| `duration_minutes` | integer | 必填 | 隔离授权窗口，单位模拟分钟；最小1；最大120 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：isolation_id、target、duration_minutes、status=pending_approval、decision、started_at、expires_at、estimated_energy_impact_kwh、replacement等。

调用注意：target必须整串，时长1–120分钟；同串不能同时有pending/active隔离。影响估算按当前功率恒定，不是未来发电预测。

arguments模板：

```json
{
  "target": "INV-12.PV03",
  "incident_id": "INC-0001",
  "reason": "Replace observed faulty module",
  "duration_minutes": 120,
  "idempotency_key": "isolate"
}
```


<a id="tool-decide_isolation"></a>

### M31 · decide_isolation：批准或拒绝隔离

Manager确认维修窗口、影响和目标后决定。

权限：mgr；human可经REST调用。REST：`POST /api/v1/isolations/{isolation_id}/decision`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `isolation_id` | string | 必填 | 本轮返回的ISO隔离ID；最长字符4000 |
| `decision` | string | 必填 | approve批准或reject拒绝；枚举：approve, reject；最长字符4000 |
| `comment` | string/null | 可省略/null | 简短审批理由；最长字符4000 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：返回isolation；批准后立即active，记录started_at/expires_at并生效；拒绝为rejected。

调用注意：独立于APR审批。隔离窗口按批准时刻开始；到期自动结束。后端未强制厂商到场/实际工时，runtime必须先检查及等待。

arguments模板：

```json
{
  "isolation_id": "ISO-0001",
  "decision": "approve",
  "idempotency_key": "approve-isolation",
  "comment": null
}
```


<a id="tool-get_isolation"></a>

### M32 · get_isolation：读取隔离与换板状态

前端显示隔离倒计时，Ops核对active窗口。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/isolations/{isolation_id}`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `isolation_id` | string | 必填 | 本轮返回的ISO隔离ID；最长字符4000 |

返回`data`：返回isolation，含decision、有效区间、replacement、simulated等。

调用注意：只有now<expires_at才可提交换板完成；恰好等于到期也不允许。14:00批准120分钟，可15:00提交完成并提前结束隔离。

arguments模板：

```json
{
  "isolation_id": "ISO-0001"
}
```


<a id="tool-complete_module_replacement"></a>

### M33 · complete_module_replacement：记录模拟换板完成

Ops在批准且有效的隔离中登记正确组件更换。

权限：ops；human可经REST调用。REST：`POST /api/v1/isolations/{isolation_id}/replacement`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `isolation_id` | string | 必填 | 本轮返回的ISO隔离ID；最长字符4000 |
| `module_id` | string | 必填 | 组件公开ID，例如INV-12.PV03.M14；最长字符4000 |
| `evidence` | array | 必填 | 已有任务/异常/组件日检等证据引用数组；最少项1；最多项20 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：更新isolation为completed，replacement含module_id、completed_at、completed_by、evidence；提前结束隔离并对后续量测产生模拟效果。

调用注意：组件必须属于隔离组串且证据支持组件硬件异常；低电流、积灰或接头问题不足。完成不是恢复验收，PE仍需检查新可比量测后结案。

arguments模板：

```json
{
  "isolation_id": "ISO-0001",
  "module_id": "INV-12.PV03.M14",
  "evidence": [
    "optimizer:INV-12.PV03.M14@2026-12-02",
    "task:T-0001"
  ],
  "idempotency_key": "replace"
}
```


<a id="tool-submit_report"></a>

### M34 · submit_report：保存agent编写的日报

Manager汇总当日证据、费用、未结问题与下一步。

权限：mgr；human可经REST调用。REST：`POST /api/v1/reports`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `date` | string | 必填 | 报告日期YYYY-MM-DD，不得是未来日期；最长字符4000 |
| `content` | string | 必填 | agent编写的Markdown正文；最长字符4000 |
| `incident_ids` | array/null | 可省略/null | 报告关联的INC事件ID数组；最少项1；最多项216 |
| `idempotency_key` | string/null | 可省略/null | 同一角色同一操作重试复用的稳定key；最长字符4000 |

返回`data`：report_id、plant_id、date、content、incident_ids、created_by、status=submitted、data_cutoff。

调用注意：content是Markdown，不会自动生成内容；不得报未来日期。当前文本上限4000字符，写精简报告。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "date": "2026-12-05",
  "content": "Both observed issues recovered after intervention.",
  "incident_ids": [
    "INC-0002",
    "INC-0001"
  ],
  "idempotency_key": "report"
}
```


<a id="tool-list_reports"></a>

### M35 · list_reports：查询已保存日报

前端报告列表，其他角色回顾结论。

权限：pe、ops、mgr；human可经REST调用。REST：`GET /api/v1/reports`。

| 参数 | JSON类型 | 手写调用 | 含义与范围 |
|---|---|---|---|
| `plant_id` | string | 必填 | 电站ID，当前为plant-a；最长字符4000 |
| `start_date` | string/null | 可省略/null | 最早报告日期YYYY-MM-DD；最长字符4000 |
| `end_date` | string/null | 可省略/null | 最晚报告日期YYYY-MM-DD；最长字符4000 |
| `limit` | integer/null | 可省略/null | 分页大小，默认50；最小1；最大50 |
| `cursor` | string/null | 可省略/null | 上一页next_cursor；首页省略/null，不要自行解析；最长字符4000 |

返回`data`：`items`是report对象，附分页字段。

调用注意：按报告date筛选，但可见性也受created_at≤当前回放时间约束。

arguments模板：

```json
{
  "plant_id": "plant-a",
  "start_date": null,
  "end_date": null,
  "limit": null,
  "cursor": null
}
```

## 5. SSE与Agent运行时协议

`GET /api/v1/events?plant_id=plant-a&since=<已处理seq>`，鉴权与普通REST相同。原生浏览器EventSource不能直接设置Authorization header，使用支持header的fetch SSE读取器，或由同源网关转发。当前后端以query.since续传，不依赖Last-Event-ID header。

```text
id: 123
event: handoff
data: {"seq":123,"type":"handoff","time":"2026-12-05T10:25:00+08:00","plant_id":"plant-a","incident_id":"INC-0002","data":{"from":"pe","to":"ops","type":"inspection_request","summary":"巡检六条低效组串","payload":null}}

```

SSE示例仅展示结构，seq/incident_id是占位值。`: heartbeat`不是业务事件。断线后带最后可靠消费seq重连；先将事件及待办可靠入队，再更新游标。前端只刷新视图，runtime才调度agent；同一事件不要两边各派一次任务。

| 事件 | 前端行为 | Runtime应路由/处理 |
|---|---|---|
| telemetry.tick | 节流刷新概况/量测 | 用于已登记的恢复/到点提醒，不必每点调用模型 |
| string.status_changed | 更新组串状态 | 读详情；不替代正式异常触发 |
| anomaly.detected | 新异常+事件卡片 | PE；已有incident_id，不重复建单 |
| anomaly.recovery_progress | 显示已恢复/剩余串 | PE复核partial或安排结案；当前示例路由遗漏，需runtime补上 |
| optimizer.daily_review | 刷新日检 | 有findings唤醒PE，目标映射到已有事件；空finding不必派故障任务 |
| alarm.raised | 显示告警 | major→PE；critical→PE+Manager；其他按团队策略 |
| alarm.cleared | 更新告警 | 通知关联事件负责人复核 |
| incident.created/updated | 刷新事件 | recovery_observed→PE恢复复核；普通更新避免循环唤醒 |
| incident.step | 增量时间线/重读详情 | 只记录展示，不让自己写的日志再触发自己 |
| handoff | 角色交接动画/责任人 | 唤醒data.to；读取原事件及payload |
| task.waiting/started | 显示等待原因/进度 | Ops处理等待；不重复建任务 |
| task.completed | 显示结果 | Ops读取结果，PE登记后续恢复检查 |
| task.failed | 显示失败或取消 | Ops重新判断；取消也是task.failed事件，读status区分 |
| approval.requested | 按权限显示审批 | approver_role=mgr→Manager；human→业主；未知按human处理 |
| approval.decided | 刷新审批/任务 | 通知当前事件负责人；重新get任务/指令，不假设已经完成 |
| command.applied/verified/failed | 更新指令 | PE复核状态/量测 |
| isolation.requested | 单独显示隔离审批 | Manager决定；不是APR接口 |
| isolation.decided/expired | 显示隔离窗口 | Ops/PE及事件负责人；到期禁止提交换板完成 |
| vendor_ticket.created/reply/visit/closed | 刷新厂商工单 | Ops/PE及负责人；visit时读取ticket确认到场 |
| module.replacement_completed | 展示维修记录 | PE等待新可比区间后验证原目标恢复 |
| report.submitted | 刷新报告 | 通知human；避免再触发Manager重复写报告 |
| agent.status | 更新角色面板 | 不是新的业务待办 |
| incident.stale | 标记滞留 | Manager检查卡点 |
| routine.startup/hourly/daily/weekly | 可显示例行检查 | data.agent；startup做断点恢复，hourly PE，18:00日报/周一09:00周报Manager |

仓库watch_events.py当前只打印路由，不实际调用模型，也没有可靠队列。已知它未路由anomaly.recovery_progress与恢复型incident.updated；按本表在自有runtime实现，或对待验收事件按模拟tick定点复查。仅等task.completed会错过后续六区间恢复时机。

每个角色/事件限制并发；跨角色handoff后保存上下文与目标；创建返回的INC/T/APR/VT/ISO/RPT写入runtime状态。重复日检、启动和断线重连都要业务去重。等待以模拟时间为准，登记“到sim_time再读取”，不是让模型阻塞sleep若干真实分钟。服务器没有wait MCP工具。

## 6. 各剧本的Agent调用流程

完整逐步参数、等待条件、角色交接、main/partial差异及验收标准见下方附录，也单独提供[剧本 MCP 调用流程.md](剧本%20MCP%20调用流程.md)。以下是接入索引：

| 剧本 | 工具主链 | 关键禁止/验收 |
|---|---|---|
| 阴天前奏 | get_plant_status→get_weather_forecast→query_history→log_step（如已有事件） | 全站同步低功率且同伴比正常，不派局部清洗 |
| main积灰 | get_incident→get_inverter_strings/query_history/list_alarms/search_history/estimate_loss→handoff(ops)→create_task(drone)→get_task→create_task(robot)→list_approvals/decide_approval(mgr)→get_task→list_anomalies/query_history→update_incident(resolved) | 六串连续六个可比恢复区间；审批需≤RM300且30天收益覆盖费用 |
| partial积灰 | 同main→list_anomalies→读取recovered_targets/remaining_targets→log_step/handoff | 只跟进剩余PV08/PV11；四串恢复不能全单结案，不重复全量清洗 |
| 组件异常前史/换板 | get_optimizer_findings→get_optimizers/query_history→create_incident→handoff→create_task(drone)→create_vendor_ticket→get_vendor_ticket→request_isolation→decide_isolation(mgr)→get_isolation→complete_module_replacement→新量测复核→update_incident | 到场后且批准隔离有效期内登记维修；硬件证据不是热成像/免费保修结论 |
| ESS伴随变化 | get_device_realtime(ESS-01/METER-01/站内负载)→get_plant_status→query_history | 正充电解释净上网下降；此剧本不调ess_dispatch |
| rain | get_weather_forecast→log_step/update_incident→runtime等待→query_history/get_inverter_strings→必要时巡检清洗 | 预报不是实测，等待不是自动修复，排队任务不得重复派 |
| shading | 巡检→get_task→update_incident→search_history→handoff(mgr) | 拒绝缺少积灰证据的清洗；影子移开不等于永久整改 |
| comm | list_alarms→get_device_realtime(INV-03/METER-01)→query_history→恢复复核 | null不当零，不能宣称执行不存在的采集器重启 |
| 日报 | get_energy_report/get_incident/get_task/list_anomalies及维修状态→submit_report(mgr)→list_reports | 报告明确data_cutoff、未结问题及真实费用状态，不提前写全胜 |

## 7. 当前缺口及接入约定

1. 外部runtime负责事件消费、模型回合、交接执行、可靠队列、提醒与恢复检查；后端提供工具和事件，不自带完整多agent自动编排。
2. vendor到场与维修工时是runtime协议，后端未强制。先get_vendor_ticket确认technician_arrived，再申请隔离；按剧本等待维修完成时刻。14:00批准60分钟隔离会在15:00到期，15:00不能完成；使用120分钟授权窗口，15:00完成提前结束隔离。
3. 12/5 09:45开场若要显示组件前史工单，需真实调用流程后保存完整检查点；原始SQLite历史不会自动变成本轮agent已完成的任务。平台检查点之外，runtime队列、游标、目标映射和会话也需一起保存/恢复。
4. 没有当前天气/雨后专用查询、指定RGB/热成像模式、组件保修及厂商档案查询。模拟厂商维修申请不是这些查询能力；不得据此说已热成像确诊、已判免费保修。
5. 没有追加同一厂商单证据、MCP任务取消、采集器重启、广告牌移除、单逆变器控制或ESS调度实现。按本文可用入口处理，无法执行的升级/记录。
6. 相似target不自动去重所有事件和任务；跨日finding、重连、startup必须由runtime关联已有业务对象。已queued无人机后天气好转可能自动起飞，不应再派同一巡检。
7. 前端跨域直连需代理/CORS处理；SSE需可带鉴权的读取方式。批量realtime只有第一页；incident.timeline只有最近50条；query_history是48点预览接口，展示完整性要标注。
8. 三分钟pitch由操作员暂停/快进等待段；10:25至11:15共50模拟分钟，4倍速仍12.5真实分钟。不能快进跨过尚未处理的审批/交接，导致窗口过期。

## 8. 启动、交接与验证资料

服务器按backend/README.md完成安装/init；正式数据配置VSF_DATA_DIR指向vsf-dummy-data/out-v3，VSF_SCENARIO=main或partial，使用对应独立业务库。首次启动可能长时间加载，/health ready后再接agent。数据包只供服务内部读取，不给agent任意SQL或私有truth文件。

在backend目录的PowerShell启动配置示例（路径按服务器实际位置替换；此例是新业务库，不会凭空生成前史工单）：

```powershell
$env:VSF_DATA_DIR='C:\Hackathon Virtual Solar Farm\vsf-dummy-data\out-v3'
$env:VSF_DATABASE='var/team-main.sqlite'
$env:VSF_SCENARIO='main'
$env:VSF_CLOCK_START='2026-12-05T09:45:00+08:00'
$env:VSF_PAUSED='1'
& .\.venv\Scripts\python.exe -m vsf_platform serve
```

| 资料 | 用途 |
|---|---|
| [contracts.py](../virtual-solar-farm/backend/vsf_platform/contracts.py) | 35工具输入schema、角色白名单，参数更改时优先核对 |
| [app.py](../virtual-solar-farm/backend/vsf_platform/app.py) | HTTP路径、鉴权、SSE、状态码 |
| [tools.json](../virtual-solar-farm/backend/agent-tools/tools.json) / [roles.json](../virtual-solar-farm/backend/agent-tools/roles.json) | Function tools声明及角色集合 |
| [response_examples.json](../virtual-solar-farm/backend/agent-tools/response_examples.json) | 全35工具已保存的调用响应；历史示例，不是当前现场状态 |
| [后端README](../virtual-solar-farm/backend/README.md) | 安装、局域网与MCP接入；旧版规则以本手册及v2/v3说明覆盖 |
| [DUMMY-V2.md](../virtual-solar-farm/backend/DUMMY-V2.md) | 回放、完整检查点与外部runtime恢复；数据路径用out-v3 |
| [STORY-TOOLS.md](../virtual-solar-farm/backend/STORY-TOOLS.md) / [验证记录](../virtual-solar-farm/backend/STORY-TOOLS-VALIDATION.md) | 新增模拟维修工具、证据与验证范围 |
| [数据故事线](Virtual%20Solar%20Farm%20—%20数据故事线.md) | 故事背景、物理证据与分支 |

本文目录从当前工具契约及FastAPI路由生成并校验，参数模板通过validate_args；只验证文档与代码一致，不代表外部AI已经自主跑通剧情。联调时分别检查：角色发现数、前端鉴权/SSE重连、主线恢复、partial不误结案、组件维修证据及隔离截止、雨天排队、日报和完整检查点恢复。

---

# 附录：逐步剧本调用说明

以下将单独的剧本手册原文并入，便于只转发一个文件也能完整阅读。


## 剧本 MCP 调用流程

适用：out-v3数据包、当前35工具后端。所有时间为MYT（UTC+8），以下是运行时应执行的调用协议，不表示后端已强制所有顺序。调用返回`ok=false`必须处理，不能继续假设动作成功。

### 1. 开始之前

#### 1.1 三角色与操作员

| 身份 | 标识 | 职责 |
|---|---|---|
| Wei Jie | pe | 数据判断、建立调查、损失证据、恢复验收、结案 |
| Ravi | ops | 巡检、清洗提议、模拟厂商开单、隔离申请、维修完成记录 |
| Aisyah | mgr | 清洗审批、隔离审批、异常升级、日报 |
| 业主/操作员 | human | 需要人工授权的决定、模拟时钟、检查点及人工接管；没有human MCP入口 |

同一个工具调用必须使用对应角色的MCP连接。`handoff(to="ops")`只记录交接并发事件，不会自动执行下一位agent。生产运行时需消费SSE、路由给agent、持久化队列并执行。

#### 1.2 ID不要混用

| 对象 | 正确示例 | 典型用途 |
|---|---|---|
| 电站 | plant-a | 概况、报告、排行 |
| 逆变器 | INV-09 | 逆变器量测、组串列表 |
| 组串 | INV-09.PV07 | 派巡检/清洗、隔离；必须传组串 |
| 组件/优化器公开ID | INV-12.PV03.M14 | 单板量测、硬件工单、换板 |
| 原始优化器ID | OPT-12-03-14 | 数据集和旧叙事名称；公开工具优先使用INV-12.PV03.M14 |
| 原始组串ID | STR-09-07 | 源SQLite内部标识；不要直接当作任务target |
| 动态业务ID | INC-…、T-…、APR-…、VT-…、ISO-…、RPT-… | 必须使用本次调用返回的ID |

稳定业务key建议包含回合ID+操作+目标，例如`demoA:soil:inspect:INV09:1`。同一请求重试复用原key；参数改变必须新key。不同回合分开key。接口不会仅按相同target自动去重所有事件、任务、工单，运行时应关联已有未解决事件。

#### 1.3 起点与前史

从12/5 09:45直接启动源数据，只会有观测和已计算日检，不会凭空出现agent保修单。要展示“厂商已约14:00”，先真实跑完微裂纹前史，暂停在12/5 09:45，保存平台和外部agent完整检查点。

检查点恢复需包括agent的会话、待办、事件seq和本回合业务ID。旧版本数据/检查点不能与out-v3混用。不要通过把时间倒拨或只清空任务假装恢复。

### 2. 主线 main：六串积灰

#### 2.1 前几天应发生什么

| 日期 | 数据故事 | Agent操作 |
|---|---|---|
| 11/30 | 六串正常 | 正常体检，不派单 |
| 12/1 | 阴天，全站一起下降，六串相对水平仍正常 | PE查EMI、组串、状态，解释天气影响；不清洗 |
| 12/2 | 六串约96.7% | 可记录趋势，未到85%告警线，不开积灰处置 |
| 12/3 | 约91% | 继续观察；与微裂纹调查分开 |
| 12/4 | 约87% | 接近阈值，仍未满足积灰触发条件 |
| 12/5 | 约80% | 10:00—10:25六个相邻可比区间后触发 |

#### 2.2 10:25，PE接到异常

唤醒：SSE `anomaly.detected`。从事件取`incident_id`、`anomaly_id`、`targets`，不要重新创建同一积灰事件。

按顺序调用：

| 顺序 | 调用者/工具 | 参数要点 | 检查结果 |
|---|---|---|---|
| 1 | PE get_incident | incident_id=事件返回值 | 当前负责人、已做工作、关联任务 |
| 2 | PE get_inverter_strings | inverter_id=INV-09 | PV07—PV12低，其他串接近正常 |
| 3 | PE query_history | 六串，metrics=[baseline_ratio]，最近六个区间，interval=5m | 低于0.85连续成立；查询总点数不要超过48预览限制 |
| 4 | PE get_device_realtime | EMI-01 | 辐照是否可比；低辐照不能硬判 |
| 5 | PE get_device_realtime | INV-09 | 并网状态、限发/通讯情况 |
| 6 | PE list_alarms | plant_id=plant-a，device_id=INV-09 | 无告警不能证明没有积灰；排除设备故障证据 |
| 7 | PE search_history | plant_id=plant-a，query=soiling | 查INV-03/INV-07前例；不要按INV-09过滤而漏掉其他区域经验 |
| 8 | PE estimate_loss | targets=六串，start/end为已观测时间 | 记录历史损失；它不是30天预测接口 |
| 9 | PE log_step / update_incident | 记录简短证据和候选原因，status=awaiting_field | 不把假设写成已确认根因 |
| 10 | PE handoff | to=ops，type=inspection_request，payload含targets | Ravi从handoff读取同一个incident_id |

示例请求（ID须替换为本回合值）：

```json
{"incident_id":"INC-当前值","to":"ops","type":"inspection_request","summary":"六串持续落后，排除全站天气及限发后请求巡检","payload":{"targets":["INV-09.PV07","INV-09.PV08","INV-09.PV09","INV-09.PV10","INV-09.PV11","INV-09.PV12"],"task_ids":null,"note":"请确认原因后再提出清洗"},"idempotency_key":"demoA:soil:handoff:1"}
```

#### 2.3 Ravi巡检

1. `get_incident`读取交接。
2. `get_weather_forecast(plant_id="plant-a",hours=6)`评估未来天气；预报不等于当前实测。
3. `list_assets(type="drone")`确认D-02可用。
4. `create_task(type="drone_inspection",targets=六串,asset_id="D-02",incident_id=当前事件,reason=证据,idempotency_key=稳定key)`。
5. 保存返回的task_id，等待`task.completed`或调用`get_task`检查。

任务耗时约6模拟分钟。若返回queued并含waiting_reason，是天气/风/未知观测阻止启动；不要当作失败后又创建同一任务。工具没有mode参数，不传visual或thermal。

巡检完成后，检查`result.finding`。main应为soiling，不能提前读取尚未完成的结果，也不能看到soiling就忽略其他当前证据。

#### 2.4 储能充电干扰

10:30开始充电，第一个完整充电区间截至10:35。发现上网功率下降时，PE调用：

- `get_device_realtime(device_id="ESS-01")`：正power_kw表示充电。
- `get_device_realtime(device_id="METER-01")`：正active_power_kw表示上网。
- `get_plant_status(plant_id="plant-a")`：比较光伏AC与净上网功率。

解释`电表≈光伏AC×0.988−站内负荷−ESS`。不要为这个正常充电额外派巡检。无需调用ess_dispatch；当前该控制仍不支持。

#### 2.5 提议清洗与审批

| 顺序 | 调用 | 条件 |
|---|---|---|
| 1 | Ops list_assets(type=cleaning_robot) | out-v3只有R-09，检查assigned_rows覆盖目标 |
| 2 | Ops create_task(type=robot_cleaning,targets=六串,asset_id=R-09,incident_id=原事件) | reason引用已完成巡检，返回pending_approval及approval_id |
| 3 | Manager list_approvals(status=pending) | 检查对应subject/task_id，不审批错单 |
| 4 | Manager get_task/get_incident，必要时estimate_loss | 读取原因、证据、费用 |
| 5 | Manager检查approval.benefit和approver_role | cost≤RM300且projected_30d_benefit≥cost才可自主批准 |
| 6 | Manager decide_approval(decision=approve/reject) | 超额度/收益不足/证据缺失交human；Manager不能代批 |

六串RM300，当前数据联调的30天收益估计约RM384，属于带天气和移除损失假设的预测，不是保证收入。若具体调用时证据不同，以审批返回值为准，不把RM384写死在agent提示中。

审批通过后任务由后端开始，不需再创建一张清洗单。约13模拟分钟完成。审批等待超过120模拟分钟会过期；不能盲目重试旧审批。

#### 2.6 恢复验收与结案

1. task.completed只代表任务完成。PE读取`get_task`确认，再查组串和短窗历史。
2. 若清洗在10:45完成，第一段完整清洗后区间截至10:50；六个区间截至11:15。10:44完成时边界点可能是部分区间，仍以平台实际判定为准。
3. `list_anomalies`查看该incident对应anomaly；必要时分别查询open和closed。不要因为open列表为空就忽略目标是否一致。
4. main中，六串连续六点≥0.90，anomaly关闭，方可`update_incident(status="resolved",root_cause={cause:"soiling",evidence:[巡检ID,清洗ID]})`。
5. `log_step`记录恢复时间与证据。task completed、anomaly closed、incident resolved是三个不同状态。

**当前协调限制：**示例watch_events尚未路由`anomaly.recovery_progress`与恢复型`incident.updated`。运行时必须自行订阅这两种事件唤醒PE，或在等待恢复状态中按新telemetry.tick去重后重查；不能只等task.completed一次。PE的冲突响应不是要求再清洗，而是要求等待恢复证据。

### 3. partial：四串恢复，两串继续调查

触发、巡检、提议、审批、首次清洗步骤与main相同。

清洗后，PV07/09/10/12恢复，PV08/PV11仍约0.79/0.80。PE读取anomaly的recovered_targets、remaining_targets及短窗历史，核对实际设备。

1. 保留原事件，记录四串已恢复，不把六串整体标resolved。
2. `update_incident(status="investigating")`，记录仍未解决的两个target。
3. `handoff(to="ops",type="inspection_request",payload.targets=[PV08,PV11])`，要求调查顽固污垢或其他原因。
4. 不自动重复对六串全量清洗。若提出第二次任务，应有新证据和新审批；相同请求重试复用key，新任务会产生新费用。
5. 日报明确“已恢复4串、剩余2串待处理”，不能写全部正常。

当前接口支持保持开放和继续调查，没有预设第二次动作必定有效，也不自动修复剩余两串。

### 4. 微裂纹/单组件硬件异常支线

#### 4.1 12/2 18:00发现

触发为`optimizer.daily_review`的findings非空。PE：

1. `get_optimizer_findings(plant_id="plant-a",day="2026-12-02")`读取已发布日检。
2. 记录device_id=INV-12.PV03.M14、day、功率比、温差、连续可比日、覆盖量。未来day会被拒绝。
3. `get_optimizers(string_id="INV-12.PV03")`可看当前逐板数据，但18:00的实时数据不一定可比；实时排行为空不能推翻日检。
4. `query_history(ids=["INV-12.PV03.M14"],metrics=["peer_ratio","temp_delta_c"],interval="1h",start_time=已知起点,end_time=当前或更早)`查高辐照时段；可用window筛选白天。对比日检统计，不用夜间低功率确认故障消失。
5. `create_incident(title=单板功率/温度异常,targets=["INV-12.PV03.M14"],trigger={kind:"daily_review",id:记录标识},idempotency_key=本回合目标稳定key)`。
6. `handoff(to="ops",type="inspection_request",payload.targets=["INV-12.PV03"],payload.note=组件与证据引用)`。

同一未解决目标次日日检再次出现时，复用原incident。当前没有按target自动去重所有create_incident请求，运行时应维护target→incident映射。

#### 4.2 翌日上午巡检、开服务单

Ops评估预报与资源，使用`create_task(type="drone_inspection",targets=["INV-12.PV03"],asset_id="D-02",scheduled_for="2026-12-03T09:30:00+08:00",...)`。若当前时间已经晚于09:30，不可再提交过去时间，改用当前或未来可飞时间。

当前没有热成像mode参数，也没有保修目录查询。将展示描述为“硬件异常的模拟巡检/服务处理”，不声称已通过热成像确诊裂纹或确认免费保修。

完成巡检后，Ops创建服务单，例如：

```json
{"target":"INV-12.PV03.M14","incident_id":"INC-本次微裂纹事件","symptom":"组件功率持续落后且温差偏高，请处理硬件异常","evidence":["optimizer:INV-12.PV03.M14@2026-12-02","task:T-本次已完成巡检"],"idempotency_key":"demoA:module14:vendor:1"}
```

用`create_vendor_ticket`，保存ticket_id。引用必须是真实已发布证据：未来日检、未完成任务、不相关目标会被拒绝。warranty_decision与charge_rm未知，不能口头改成免费。

#### 4.3 厂商回复和到场

`get_vendor_ticket(ticket_id)`检查状态。提前开出的匹配支线服务单，剧本为12/4 15:00回复、12/5 14:00到场；晚开单不会倒填过去。

- 收到`vendor_ticket.reply`后读取reply及visit_at，通知PE/Manager并更新事件时间线。
- status=needs_evidence时收集更强的真实证据。当前没有原单追加证据工具，需新建服务请求并记录旧单关系，不能假装旧单已经受理。
- status=technician_arrived后才推进厂商关联维修。到场不会自动隔离，也不会自动换板。

#### 4.4 隔离与换板

1. Ops先确认厂商已到场，再调用`request_isolation(target="INV-12.PV03",incident_id=微裂纹事件,reason=维修,duration_minutes=120,idempotency_key=稳定key)`。
2. Manager `get_isolation`确认目标、预计影响和请求原因，再`decide_isolation(decision="approve")`。
3. 检查返回status=active、started_at、expires_at。按当前工作协议模拟维修约1小时。
4. 隔离时整串电流0、status=planned_outage，不当作新故障。用get_device_realtime读取这一状态。
5. 在隔离期限内调用`complete_module_replacement(isolation_id=本次隔离,module_id="INV-12.PV03.M14",evidence=真实组件硬件证据,idempotency_key=稳定key)`。

**重要边界：**当前完成条件为`now < expires_at`。14:00隔离60分钟后，15:00再提交会冲突。示例使用120分钟授权窗口、约60分钟实际维修，在15:00提交并提前结束隔离。120分钟不是强制停机两小时。

**当前顺序限制：**后端没有强制厂商已到场或最低维修耗时。运行时必须检查ticket.status并维护维修开始/预计完成时刻，不能批准隔离后立即提交完成来跳过剧情。此处是调用协议，尚不是完整后端状态机约束。

#### 4.5 修复验收

完成记录不等于恢复确认。PE等待后续已完成数据区间，再调用：

1. `get_isolation`确认completed。
2. `get_optimizers(string_id="INV-12.PV03")`确认第14块恢复到同串水平、温差回落、comparable=true。
3. `get_device_realtime(device_id="INV-12.PV03")`确认恢复接入。
4. `query_history`取维修后的有效短窗，作为可见证据。
5. `update_incident(status="resolved",root_cause={cause:"module_hardware_fault",evidence:[巡检ID,日检引用,隔离ID]})`。

当前后端对维修结案的明确条件：原调查组件与实际更换组件都要有维修完成时间之后的新观测，观测距离当前模拟时间不超过300秒，comparable=true，peer_ratio在0.90—1.10之间，且abs(temp_delta_c)<3°C。若事件target声明整串，还会检查整串组件证据完整，不能有其他功率/温度联合异常。此处与积灰六区间恢复规则不同，不要混用。

后端要求原目标出现新鲜、可比、维修后的功率/温度恢复证据。换错健康板、仍在隔离、低辐照或缺数据时，不应自动结案。验证通过时关联服务工单关闭；再用get_vendor_ticket确认closed。

### 5. 备用 rain：等待降雨后重新评估

1. 正常调查、巡检，发现积灰。
2. Ops用get_weather_forecast看到11:00—13:00高降雨概率，将“等待雨后复核”交给Manager；由agent作出选择，不强制等待。
3. 若决定等雨，更新原事件状态/日志，运行时设置雨后复查待办。没有专用“wait_for_rain”工具，不用创建假清洗任务表示等待。
4. 雨后用get_inverter_strings或get_device_realtime+query_history复查六串，辐照不足时继续等待可比数据。
5. 此分支小雨不移除积灰，仍低时重新提出清洗与审批，沿用原incident。

用户排除了实测天气current/history接口，因此agent无法通过一个公开降雨量工具精确证明“已下2mm”。讲稿可由演示画面/操作员交代雨情；agent重点以雨后可比发电表现确认是否改善，不虚构已查询的实测雨量。

雨天巡检若queued，应保留原任务或由创建者/human经REST取消，再改计划。当前没有取消任务的MCP工具；不要再建一张相同任务，让两张在雨后一起起飞。

### 6. 备用 shading：巡检改变判断

1. PE从局部低比值提出假设，Ops巡检。
2. result.finding=shading时，更新hypotheses/root_cause；查询历史遮挡案例。
3. 不批准缺少积灰证据的清洗，或明确拒绝对应待审批任务。
4. handoff给Manager/human，记录广告牌遮挡及后续现场处理需要。
5. 此分支下午影子移开会使功率回升，不能把它记成清洗收益或永久移除遮挡。跨日/同一时段再验证。

当前没有“移走广告牌/修剪树木”的执行工具；此分支结局是正确诊断、避免无效清洗并升级，不伪造现场整改完成。

### 7. 备用 comm：NULL不是零发电

1. 接到通讯告警或发现INV-03缺数据，PE调用list_alarms、get_device_realtime(INV-03)、query_history确认NULL窗口。
2. 比较get_device_realtime(METER-01)、get_plant_status、其他逆变器，检查全站能量是否支持真实停机判断。
3. 记录“通讯/采集异常，发电状态未知”，不要将NULL补成0，不派积灰清洗。
4. 恢复后重新读取状态、data_age_s及可比时段数据，再更新事件。

当前没有重启采集器/修通讯的执行工具。演示中的通讯恢复是预生成窗口结束，不能记成agent执行重启的功劳。

### 8. 18:00日报

routine.daily唤醒Manager。Manager用get_plant_status、get_energy_report、get_incident、get_task、get_vendor_ticket、get_isolation及list_anomalies收集当前结果，再submit_report。

报告必须区分已解决、部分恢复、等待审批、等待可比数据、未执行的备用计划。调用示例：

```json
{"plant_id":"plant-a","date":"2026-12-05","content":"# 当日运维报告\n\n积灰事件已完成巡检与清洗，恢复证据见关联事件。剩余问题按实际分支记录。","incident_ids":["INC-积灰事件","INC-组件事件"],"idempotency_key":"demoA:report:2026-12-05"}
```

报告日期不得晚于模拟当前日期。前端通过list_reports或GET /api/v1/reports展示；report.submitted给human，避免再次唤醒Manager循环写报告。

### 9. 事件运行时协议

| 事件/条件 | 接收者与动作 | 当前注意 |
|---|---|---|
| anomaly.detected | PE读取事件后调查 | 不重复create_incident |
| optimizer.daily_review有findings | PE查询日检，关联已有目标事件 | 次日和重连重复事件需去重 |
| handoff | data.to角色读取原事件 | 交接不自动调用下一工具 |
| task.completed | Ops检查结果；PE安排恢复检查 | 清洗完成不代表异常已恢复 |
| task.waiting | Ops读取waiting_reason并调整计划 | 示例有路由；取消只有REST |
| approval.requested | 按approver_role交mgr或human | 不按“任务都给Manager”硬编码 |
| isolation.requested | Manager决定 | 与清洗APR审批不同，是ISO流程 |
| vendor_ticket.reply/visit | 负责人及Ops/PE | 不把预约当已到场 |
| module.replacement_completed | PE安排维修后数据复核 | 不立即关单 |
| anomaly.recovery_progress / 恢复型incident.updated | PE复核后结案或继续跟进 | 当前示例漏路由，运行时必须补订阅/定点复查 |
| report.submitted | human/前端显示 | 不循环触发Manager |

持久化事件seq，业务执行和入队要有幂等约定；不要在尚未可靠入队时就永久确认消费。每角色/事件控制并发，避免同一incident两个agent回合同时派相同任务。用log_step记录简短证据/决策摘要，不提交隐藏推理过程。

### 10. 3分钟演示的时钟安排

10:25告警至11:15恢复有50模拟分钟，4倍速仍需12.5真实分钟。操作员应暂停讲解/决策，在动作已经提交后快进等待段，到关键时刻再暂停。

建议节点：09:45开场→10:25触发→巡检完成→清洗审批→清洗完成→六点验证结束。不能跨过尚未处理的审批/交接，不能让高速时钟令审批或隔离先过期。模型不能操作/admin/clock；由human或演示程序控制。

### 11. 各场景通过条件

| 场景 | 应达到 | 不应发生 |
|---|---|---|
| 阴天 | 正确解释全站同步下降 | 派局部清洗 |
| main | 六串恢复并有六点证据后结案 | 一完成任务就关事件 |
| partial | 四串恢复、两串保留调查 | 宣称全部正常、重复全量清洗 |
| 微裂纹 | 原组件硬件证据、受理、批准隔离、正确换板、维修后恢复 | 热斑直接当裂纹确诊、免费保修断言、换错板也关单 |
| rain | 等待后复核，无改善再清洗 | 把预报当实际降雨/自动改善 |
| shading | 正确识别、拒绝无效清洗并升级 | 把影子暂时移开当永久修复 |
| comm | NULL保持未知，通讯恢复后复查 | NULL当0、宣称执行了不存在的重启 |

这些流程可由当前工具表达，但外部agent运行时仍需实际实现和自主彩排。仓库的connect_agent.py只做只读连接示例，watch_events.py主要展示路由，不能单独启动完整多agent剧本。

