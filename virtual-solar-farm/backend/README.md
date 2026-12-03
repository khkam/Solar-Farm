# Virtual Solar Farm：平台后端与 MCP v1

> **队友接入文档：** [前端与 AI Agent API MCP 接入手册](../../docs/前端与%20AI%20Agent%20API%20MCP%20接入手册.md)覆盖现行50个HTTP接口、35个MCP工具的参数、权限、返回值、SSE及前端接线；[剧本 MCP 调用流程](../../docs/剧本%20MCP%20调用流程.md)逐步说明各角色的工具调用、等待条件与验收。

> **剧本工具补齐版：** 当前35个工具，新增接口、证据格式、模拟维修和事件路由见 [STORY-TOOLS.md](STORY-TOOLS.md)。实测天气查询、巡检模式选择、保修/厂商档案查询未新增。以下首版范围和接口能力描述发生冲突时以补齐版为准。

> **Dummy Data v2 更新：** 新SQLite包、14天P90、30天收益审批和完整检查点的现行操作见 [DUMMY-V2.md](DUMMY-V2.md)。以下旧版7天基线、CSV-only及仅reset说明由v2覆盖；旧参考场景仍可用于回归。

这份后端实现 API MD 的核心工具及新增剧本工具，共35个，供队友的 OpenAI Agents SDK 程序从另一台局域网电脑调用。一个 FastAPI 进程提供 REST、SSE 和三个按角色隔离的 Streamable HTTP MCP。原来的 mock 和 3D 前端代码未改写。

业务字段依据[原始REST规格](../../docs/specs/platform-rest-api-v1.md)，已确认的取舍见 [设计稿](../docs/superpowers/specs/2026-12-02-platform-mcp-v1-design.md)。文档里的指令没有被当作用户新增授权。

## 在服务器电脑启动

安装 Python 3.12，保留整个项目（本后端会读取相邻的 mock-northbound 模拟器与配置），打开 PowerShell，进入本目录：

```powershell
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -e '.[dev]'
Copy-Item .env.example .env
& .\.venv\Scripts\python.exe -m vsf_platform init
& .\.venv\Scripts\python.exe -m vsf_platform serve
```

`init` 生成 `var/credentials.json` 的四个独立随机 token，已有文件不会覆盖。服务器默认监听 `0.0.0.0:8001`。首次运行会加载历史，内置参考数据在这台电脑约需一分钟；加载期间模拟时间暂停。看到 Uvicorn 启动完成后再连接。

`http://localhost:8001/health` 检查进程及 playback 的时间、暂停和 end_of_data 状态；`/docs` 查看 REST 文档，`/openapi.json` 获取接口定义。业务请求需要 `Authorization: Bearer <对应角色 token>`。凭证、数据库和原始数据不要放进模型提示词。

服务器电脑通过 `ipconfig` 确认 LAN IPv4，并在需要时允许 Windows 防火墙的专用网络 TCP 8001 入站。客户端用 `http://服务器IP:8001`，不能使用 `0.0.0.0` 或另一台电脑自己的 localhost。若 MCP 报 Host 校验失败，在服务器 `.env` 加 `VSF_ALLOWED_HOSTS=服务器IP:8001` 后重启。固定 IP/DHCP 保留地址可避免地址变化。

## 在 agent 电脑连接

安装相同 SDK 版本：`pip install openai-agents==0.26.2 python-dotenv==1.2.4 httpx==0.29.0`。复制 `examples/check_connection.py`、`connect_agent.py`，设置客户端环境变量；也可安装本项目的 `.[dev]`。

```powershell
$env:VSF_BASE_URL='http://服务器IP:8001'
$env:VSF_ROLE='pe'
$env:VSF_CLIENT_TOKEN='<仅 pe 的 token>'
python examples/check_connection.py
```

| 角色 | MCP 地址 | 工具数 |
| --- | --- | --- |
| Platform Engineer | `/mcp/pe/` | 27 |
| Field Ops | `/mcp/ops/` | 24 |
| Farm Manager | `/mcp/mgr/` | 27 |

三种角色共用35个工具，不能用 Ops token 连接 Manager 地址。`human` token 由操作员保管，不分发给 agents。服务端按凭证确认身份，agent 参数不能提权。

`check_connection.py` 只列出和调用工具，没有模型调用。`connect_agent.py` 是一次读取状态的付费模型示例，必须另行明确设置 `OPENAI_API_KEY` 和 `OPENAI_MODEL`，生产编排由 AI 架构队友接手。运行 SDK 的电脑连接内网 MCP，同时连接 OpenAI API；本版不要求 OpenAI 云端直接访问内网。

`agent-tools/tools.json` 是 OpenAI Responses API 的严格 function-tool 声明；`roles.json` 是角色白名单；`response_examples.json` 是内置参考场景与out-v3实际调用生成的35个工具示例。使用 Agents SDK 的 `mcp_servers` 时直接发现工具，**无需再注册一份同名 function tools**。这些 JSON 文件本身不是可执行客户端。nullable 字段在严格 schema 中仍列为 required，模型可传 null；手写调用允许省略 nullable 字段。

统一返回 `{ok,summary,as_of,data}`；失败为 `{ok:false,error:{code,message,hint}}`。请检查 `ok`，不要只看 HTTP/MCP 传输成功。列表每页最多 50 项；历史最多 48 个预览点，附全范围统计、total 和 truncated；5m/15m 查询最多 31 天，三个月请使用 1h/1d。

## 历史数据交接

默认不依赖外部文件：使用现有物理模拟器的固定参考历史，2026-11-15 至 11-30，回放起点 11-29 09:45（UTC+8）。正式三个月数据到达后配置 `VSF_DATA_DIR`，并将 `VSF_CLOCK_START` 设置在该数据范围内。

```text
data-bundle/
  history/inverter_5min.csv     # 必须；也支持 .csv.gz
  history/emi_5min.csv         # 传感器；没有辐照数据时不作可比较异常判断
  history/meter_5min.csv       # 可选
  history/ess_5min.csv         # 可选
  history/ac_distribution_5min.csv
  history/optimizer_5min.csv
  plant.json                  # 可选，结构沿用 mock-northbound/config/plant.json
  scenario.json               # 私有现场事实；不传给 agent
  weather_forecast.json       # 可选，预报资料
  alarms.json                 # 可选，带发生/清除时间的告警档案
```

当前适配器接收 **FusionSolar 扁平 CSV**，不是任意形式的 API JSON。每行含 `devName`（也可用 device_id）和毫秒 `collectTime`；也支持带时区的 `as_of`。旧格式 `localTime` 没有时区时按 UTC+8 解释。时间必须对齐五分钟。资源必须属于 plant.json 定义的拓扑；相同设备/时间的相同记录幂等，冲突记录拒绝导入。

逆变器最小示例：

```csv
collectTime,devName,inverter_state,active_power,mppt_power,day_cap,total_cap,pv1_u,pv1_i
1795917600000,INV-09,512,110,115.2,100,10000,800,6.4
```

完整读取所有组串须提供 pv1_u/pv1_i 至 pv18_u/pv18_i；缺值保留 null。传感器字段为 radiant_line（W/m²）、radiant_total（MJ/m²）、temperature、pv_temperature、wind_speed、wind_direction。电表 active_power 单位依据 plant.json 的 meter.active_power_unit（kW 或 W）；API 统一转换成带单位后缀的字段。其余原始字段映射见 `vsf_platform/data.py`，输出以 API MD 为准。

正式数据尚未提供，届时需要按实际文件核对字段、单位、拓扑和累计电量语义；如果队友交付的是嵌套的标准化 JSON，应补对应输入适配器。不要仅改后缀就当作兼容。该适配不会改变对 agent 的工具契约。

scenario.json 示例：

```json
{"faults":[{"type":"soiling","targets":["INV-09.PV07"],"start":"2026-11-29T00:00:00+08:00","loss_ratio":0.2}]}
```

现场事实必须与历史中已经存在的损失一致，**不是再叠加一次故障**。支持 soiling、shading、string_open、module_hotspot；渐增积尘可用 rate_per_day。清理只移除目标上已有的可清除积尘，遮挡/损坏保留。缺少 scenario.json 时现场任务返回 not_supported；巡检结果为结构化模拟证据，image_url 为 null，不包含真实照片或视觉识别。

预报为对象数组：每项含 time、可选 issued_at，以及 rain_probability、cloud_cover、irradiance_forecast_w_m2、wind_speed_m_s；未知值为 null。issued_at 不可晚于当前模拟时间。告警为数组，支持标准化 alarm_id/device_id/name/severity/raised_at/cleared_at，或北向 alarmId/devName/alarmName/lev/raiseTime/clearTime。API 不会提前显示未来告警或清除时间。

原始文件只读，未来行保留在私有输入索引；API 查询表只发布截至 sim_now 的观测。清理/限功率效果写在独立运行数据库，随后电流、功率、能量和历史查询共同使用有效读数。改变数据集时须使用新数据库或先离线 reset，防止混用旧任务和新历史。

## 自主权限与回放

固定检测：10:00–15:00、辐照 >300 W/m²、并网状态512，baseline_ratio <0.85 连续6个相邻五分钟点；恢复须 >=0.9 连续6点。离线、缺点、不适合比较的点不拼接。基线用过去7个自然日，至少3天有效数据。无自动调阈值工具。

无人机无需审批，耗时6个模拟分钟；清洗 RM50/串，耗时4分钟加每串1.5分钟，由 AI Manager 审批。6串 RM300、约13分钟。审批120个模拟分钟过期。任务结果完成后才可见；错误原因的清洗不会使事件自动恢复，关联异常未满足恢复窗口时 agent 不能结案。

首版只模拟全电站功率限制，必须 human 审批，并设置 expiry；Manager 无法代批。单台逆变器控制、ESS dispatch、crew_visit 返回 not_supported。停机维修只记录与升级给人类，本版本不会实际执行。服务没有接入实体设备。

暂停、倍率和快进由 human 调用 `POST /admin/clock`，例如 `{"paused":true}` 或 `{"advance_minutes":60}`。业务状态随模拟时间推进；到历史末尾暂停。不提供回拨，重演须先停止进程，再运行：

```powershell
& .\.venv\Scripts\python.exe -m vsf_platform reset --yes
& .\.venv\Scripts\python.exe -m vsf_platform serve
```

reset 清除本次业务和已发布观测，保留原始文件、凭证和事件序号计数；清理 agent 自己的旧事件检查点/会话后重新演示。只对本平台识别的数据库生效，必须停止服务器后操作。正常重启则恢复任务、动作、幂等结果和观测位置，不按停机的真实时长快进。

任务、指令、交接和 REST 创建事件的重试请使用稳定 idempotency_key / `Idempotency-Key`；同一角色同一操作同一 key 不会重复派单，换参数复用 key 返回 conflict。不要给同一业务重试生成新 key。

## SSE 与队友的 agent runtime

消费 `GET /api/v1/events?plant_id=plant-a&since=<seq>`，按 id/seq 重连补发。事件统一含 seq、type、time、plant_id、incident_id、data；空闲时 heartbeat。示例 `examples/watch_events.py` 打印唤醒路由，不调用模型。

| 事件 | 接收方 |
| --- | --- |
| anomaly.detected / major alarm.raised | PE；critical 同时给 Manager |
| handoff | data.to |
| task.completed / task.failed | Ops；完成同时通知 PE 核验 |
| approval.requested | 清洗给 Manager；控制给 human |
| approval.decided / alarm.cleared | 关联事件负责人 |
| command.applied / verified / failed | PE |
| incident.stale | Manager |
| routine.* | data.agent |

runtime 需持久化队列和 seq、按事件/incident 去重、限制每角色并发，并在失败后继续处理。示例的内存检查点不能直接当生产队列。agent 用 log_step 写简短证据/决策说明；`POST /api/v1/agents/{pe|ops|mgr}/status` 可提交 idle/thinking/walking/waiting，只能提交自己的状态。服务器不会编造 agent 思考。

每次进程启动向三角色发送 routine.startup；按模拟时间每小时通知 PE，18:00 日报与每周一09:00周报通知 Manager。有关联 incident 的工具调用会自动记 action/observation；tool_calls 记录成功、失败和实际耗时。对工具执行的审计不是 agent 内部推理。

## 验证与已知范围

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe examples/verify_reference.py
& .\.venv\Scripts\python.exe examples/demo_loop.py
& .\.venv\Scripts\python.exe -m vsf_platform export-contracts
```

demo_loop 是人工写定的工具联调流程，使用临时数据库；它验证检测→无人机→清洗审批→完成→观察恢复→结案，并生成所有23个工具的真实响应示例。它不证明 AI 已自主完成这些决策。

内置回归目标：INV-09 PV07–12 在11月29日10:25触发，28日损失约61kWh；对照 INV-05 PV14 的遮挡保留。90天测试覆盖90个自然日的稀疏五分钟样本、48点预览、31天细查询限制和能量分页，并非完整12台设备三个月数据的容量测试。

已验证本机实际 Agents SDK 经 HTTP 发现角色工具、调用工具、REST一致性和 SSE 重连。SDK 0.26.2 调用 MCP 1.x transport 有3条上游弃用警告，测试不受影响。正式三个月数据、另一台电脑的网络/防火墙、付费模型自主决策和3D前端接入仍需团队联调。

局域网 HTTP 适用于本版受控演示。以后跨网可在同一服务前接 VPN/HTTPS 反向代理并更新连接配置及 Host 校验；工具名称和业务 schema 可保留，网络与身份配置仍须重新验证。

