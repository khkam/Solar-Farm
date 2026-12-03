# Virtual Solar Farm — Platform REST API v1 (draft)

Nov 26, 2026 · @JY

## 概述与约定

平台定时拉取 FusionSolar 北向数据并存入自己的时序库，agent 和 3D 前端只调用本平台的 REST API。北向只是数据来源和字段参考；演示时由模拟器替代北向，agent 侧无感知。

&#91;embedded content: 平台架构 · 数据源 → 平台 → agent 与 3D 前端\]

虚线是反向链路：平台把审批通过的指令和现场任务发给数据源一侧，演示时由模拟器执行。

**设计原则**

- 面向 agent：返回字段少而扁平，直接给出衍生指标（同类比值、基线偏差、损失），减少 agent 自己计算。
- 统一单位和命名：字段名带单位后缀（`ac_power_kw`、`irradiance_w_m2`），状态码翻译成可读文字，同时保留原始码。
- 人在回路：会花钱或影响发电的动作（清洗工单、功率限制、储能调度）先进入审批，Farm Manager 批准后才执行。
- 可追溯：agent 的每一步推理和交接都写回平台，3D 前端点开角色看到的就是这些记录。

**通用约定**

| 项目 | 约定 |
| --- | --- |
| Base URL | `https://<host>/api/v1` |
| 认证 | 演示版不校验 key。MCP 用路径区分角色；REST 写操作带 `X-Agent-Role: pe \| ops \| mgr \| human`，按 `roles.json` 校验。上线时再换成每个 agent 一把 key |
| 时间 | ISO 8601，带时区，如 `2026-11-29T10:25:00+08:00`；查询参数统一叫 `start_time`、`end_time`（与工具参数同名）。平台的「现在」永远是模拟时钟，见实现规格第 1 条 |
| 单位 | 功率 kW，电量 kWh，电压 V，电流 A，温度 °C，辐照 W/m²，比例为 0–1 小数 |
| 数据新鲜度 | 实时类接口都返回 `as_of`（数据采集时间）和 `data_age_s`；北向约 5 分钟刷新一次 |
| ID | 可读 ID：`plant-a`、`INV-09`、`INV-09.PV07`、`INV-12.PV03.M14`；北向原始 ID 放在 `source` 对象里 |
| 列表 | 列表放在信封的 `data.items`，参数 `limit`（1–50，默认 50）、`cursor`；还有下一页时返回 `data.next_cursor`、`truncated`、`total` |
| 错误 | REST 和 MCP 返回同一个信封。失败时 `{ "ok": false, "error": { "code", "message", "hint" } }`，REST 同时给 HTTP 状态码，映射见实现规格第 7 条 |
| 幂等 | 创建类 POST 支持 `Idempotency-Key` 头，避免 agent 重试时重复派单 |

## 资源模型

八类资源：电站、设备、组串、优化器来自北向数据；告警来自北向告警；事件、任务、指令、审批是平台自己的业务对象。层级为 电站 → 设备 → 组串 → 优化器。

| 资源 | ID 格式 | 示例 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| plant 电站 | `plant-<slug>` | `plant-a` | 北向 Plant List | `source.plant_code` = 北向 plantCode |
| device 设备 | 设备名 | `INV-09`、`EMI-01`、`METER-01`、`ESS-01`、`ACD-01` | 北向 Device List | `source.dev_id`、`source.dev_dn` |
| string 组串 | `<逆变器>.PV<nn>` | `INV-09.PV07` | 逆变器实时数据的 pvN\_u / pvN\_i | 平台拆出来的虚拟资源 |
| optimizer 优化器 | `<组串>.M<nn>` | `INV-12.PV03.M14` | 北向 devTypeId 46 | 按组串内位置编号，3D 场景用它定位组件 |
| alarm 告警 | `ALM-<n>` | `ALM-20481` | 北向 getAlarmList | 保留原始 alarmId |
| incident 事件 | `INC-<n>` | `INC-0142` | 平台 | agent 的工作单元：一次异常从发现到关闭 |
| task 现场任务 | `T-<n>` | `T-0231` | 平台 | 无人机巡检、机器人清洗、人员到场 |
| command 控制指令 | `CMD-<n>` | `CMD-0007` | 平台 → 北向控制或模拟器 | 逆变器功率限制、储能充放电 |
| approval 审批 | `APR-<n>` | `APR-0031` | 平台 | 任务或指令触发审批策略时自动生成 |

设备类型 `type` 的取值：`inverter`（1）、`emi`（10）、`meter`（17）、`ess`（41）、`optimizer`（46）、`power_sensor`（47）、`ac_distribution`（60010）、`logger`（2 / 63），括号内是对应的北向 devTypeId。

## 电站 Plants

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/plants` | 电站列表 |
| GET | `/plants/{plant_id}` | 电站基本信息 |
| GET | `/plants/{plant_id}/realtime` | 电站实时概览 |

**电站基本信息**（`/plants`、`/plants/{plant_id}`）

| 字段 | 类型 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| plant\_id | string | 平台电站 ID | — |
| name | string | 电站名称 | plantName |
| address | string | 详细地址 | plantAddress |
| latitude / longitude | number | 纬度 / 经度 | latitude / longitude |
| capacity\_kwp | number | 装机容量 | capacity（换算为 kWp） |
| grid\_connection\_date | date | 并网日期 | gridConnectionDate |
| grid\_connection\_state | enum | `connected` 并网运行 / `disconnected` 已并网但当前断开 / `not_connected` 尚未并网 | 平台推算：并网日期 + 电表和逆变器实时状态 |
| contact\_person / contact\_method | string | 联系人 / 联系方式 | contactPerson / contactMethod |
| timezone | string | 如 `Asia/Kuala_Lumpur` | 平台配置 |
| tariff\_per\_kwh / currency | number / string | 电价与币种，用于算收益和损失 | 平台配置 |
| device\_counts | object | 各类设备数量，如 `{ "inverter": 12, "string": 216, "optimizer": 396 }` | Device List 汇总 |
| source | object | `{ "plant_code": "NE=51000001" }` | plantCode |

**电站实时概览**（`/plants/{plant_id}/realtime`）

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| as\_of / data\_age\_s | — / s | 数据采集时间与数据年龄 | currentTime |
| health | enum | `healthy` / `faulty` / `disconnected` | real\_health\_state（3 / 2 / 1） |
| grid\_connection\_state | enum | 同上 | 平台推算 |
| ac\_power\_kw | kW | 全站逆变器有功功率之和 | 各逆变器 active\_power |
| export\_power\_kw | kW | 并网点上网功率（负值为下网） | 电表 active\_power |
| irradiance\_w\_m2 | W/m² | 斜面辐照度 | EMI radiant\_line |
| energy\_today\_kwh / energy\_month\_kwh / energy\_total\_kwh | kWh | 当日 / 当月 / 累计发电量 | day\_power / month\_power / total\_power |
| on\_grid\_energy\_today\_kwh | kWh | 当日上网电量 | daily\_on\_grid\_energy |
| consumption\_today\_kwh | kWh | 当日用电量 | daily\_use\_energy |
| revenue\_today / revenue\_total | 币种 | 当日 / 累计收益 | day\_income / total\_income |
| performance\_ratio\_today | 0–1 | 当日系统效率（实际发电 ÷ 理论发电） | 平台计算 |
| inverters\_by\_state | object | 各状态逆变器数量，如 `{ "grid_connected": 11, "limited": 1 }` | inverter\_state 汇总 |
| open\_alarms / open\_incidents | 个 | 未关闭的告警 / 事件数 | 平台 |

## 设备 Devices

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/plants/{plant_id}/devices?type=inverter&state=fault` | 设备列表，可按类型、状态过滤 |
| GET | `/devices/{device_id}` | 设备基本信息 |
| GET | `/devices/{device_id}/realtime` | 单台设备实时数据 |
| GET | `/plants/{plant_id}/devices/realtime?type=inverter` | 同类设备批量实时数据（一次拿全 12 台逆变器） |

**设备基本信息**

| 字段 | 类型 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| device\_id / name | string | 设备 ID 与名称 | devName |
| type / type\_id | enum / int | 设备类型与北向类型号 | devTypeId |
| plant\_id | string | 所属电站 | stationCode |
| parent\_id | string | 上级设备（优化器 → 组串，组串 → 逆变器） | 平台建模 |
| serial | string | 设备 SN | esnCode |
| model | string | 型号 | model / invType |
| software\_version | string | 软件版本 | softwareVersion |
| rated\_power\_kw | number | 额定功率（逆变器 185、储能 500） | 平台配置 |
| string\_count / optimizer\_count | int | 接入组串数 / 优化器数 | 平台建模 / optimizerNumber |
| latitude / longitude | number | 设备位置 | latitude / longitude |
| scene\_position | object | 3D 场景坐标 `{ x, z }` | 平台配置 |
| source | object | `{ "dev_id": 1000000033554909, "dev_dn": "NE=..." }` | id / devDn |

所有实时接口都带 `device_id`、`as_of`、`data_age_s`、`online`（true / false）。通信中断时 `online=false`，其余数值为 null。

### 逆变器 inverter

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| state / state\_code | enum / int | `no_irradiance` `starting` `grid_connected` `limited` `derating` `fault` `dc_switch_off` `comm_lost` | inverter\_state（40960 / 256 / 512 / 513 / 514 / 768 / 774 / 45056） |
| ac\_power\_kw / reactive\_power\_kvar | kW / kVar | 有功 / 无功功率 | active\_power / reactive\_power |
| dc\_power\_kw | kW | 直流输入总功率 | mppt\_power |
| load\_ratio | 0–1 | 有功功率 ÷ 额定功率 | 平台计算 |
| efficiency | 0–1 | 转换效率 | efficiency（% 换算） |
| internal\_temp\_c | °C | 机内温度 | temperature |
| grid\_voltage\_v | object | `{ ab, bc, ca, a, b, c }` 线电压与相电压 | ab\_u … c\_u |
| grid\_current\_a | object | `{ a, b, c }` | a\_i / b\_i / c\_i |
| power\_factor / grid\_frequency\_hz | — / Hz | 功率因数 / 频率 | power\_factor / elec\_freq |
| energy\_today\_kwh / energy\_total\_kwh | kWh | 当日 / 累计发电量 | day\_cap / total\_cap |
| dc\_energy\_total\_kwh | kWh | 直流累计电量 | mppt\_total\_cap |
| mppt | array | `[{ mppt: 1, energy_total_kwh, strings: ["INV-09.PV01", "INV-09.PV02"] }]` | mppt\_N\_cap |
| strings\_summary | object | `{ total: 18, normal: 12, low: 6, zero: 0 }`，明细走组串接口 | 平台计算 |
| power\_limit\_kw | kW | 当前生效的功率限制（无则 null） | 平台指令记录 |
| started\_at / stopped\_at | 时间 | 当日开机 / 关机时间 | open\_time / close\_time |

### 环境监测仪 emi

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| irradiance\_w\_m2 | W/m² | 斜面辐照度 | radiant\_line |
| irradiation\_today\_kwh\_m2 | kWh/m² | 当日累计辐照量 | radiant\_total（MJ/m² ÷ 3.6） |
| ambient\_temp\_c / module\_temp\_c | °C | 环境 / 组件温度 | temperature / pv\_temperature |
| wind\_speed\_m\_s / wind\_direction\_deg | m/s / ° | 风速 / 风向 | wind\_speed / wind\_direction |

### 并网电表 meter

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| active\_power\_kw | kW | 正值上网，负值下网（平台统一换算成 kW） | active\_power |
| active\_power\_phase\_kw | object | `{ a, b, c }` | active\_power\_a / b / c |
| reactive\_power\_kvar / power\_factor | kVar / — | 无功功率 / 功率因数 | reactive\_power / power\_factor |
| voltage\_v / current\_a | object | `{ ab, bc, ca, a, b, c }` / `{ a, b, c }` | ab\_u … c\_i |
| export\_energy\_total\_kwh / import\_energy\_total\_kwh | kWh | 累计上网 / 下网电量 | active\_cap / reverse\_active\_cap |
| export\_energy\_today\_kwh / import\_energy\_today\_kwh | kWh | 当日上网 / 下网电量 | 平台按日差分 |

### 储能 ess

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| mode | enum | `idle` / `charging` / `discharging` | 充放电功率正负推算 |
| power\_kw | kW | 正值充电，负值放电 | ch\_discharge\_power（W 换算） |
| soc / soh | 0–1 | 电量 / 健康度 | battery\_soc / battery\_soh（% 换算） |
| capacity\_kwh / max\_power\_kw | kWh / kW | 额定容量 / 最大功率 | 平台配置 |
| charge\_energy\_total\_kwh / discharge\_energy\_total\_kwh | kWh | 累计充 / 放电量 | charge\_cap / discharge\_cap |
| active\_dispatch | object | 当前生效的调度指令，如 `{ command_id, mode: "force_charge", until }` | 平台指令记录 |

### 优化器 optimizer

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| status | enum | `normal` / `faulty` / `offline` / `disconnected` | 平台定义 |
| string\_id / position | string / int | 所属组串 / 串内位置（1–22） | 平台建模 |
| input\_voltage\_v / input\_current\_a | V / A | 组件侧输入 | 平台定义 |
| output\_voltage\_v / output\_current\_a | V / A | 组串侧输出 | 平台定义 |
| output\_power\_w | W | 输出功率（组件级保留 W） | 平台定义 |
| peer\_ratio | 0–1+ | 本块 ÷ 同串其余组件中位数 | 平台计算 |
| temp\_c | °C | 优化器温度 | 平台定义 |
| energy\_today\_kwh | kWh | 当日发电量 | 平台定义 |

优化器字段北向文档没有列出，是平台自定义；接真实电站时需要确认北向是否提供。

### 厂区交流配电 ac\_distribution

| 字段 | 单位 | 说明 | 北向来源 |
| --- | --- | --- | --- |
| voltage\_v / current\_a | V / A | 交流电压 / 电流 | ac\_voltage / ac\_current |
| frequency\_hz | Hz | 频率 | ac\_frequency |
| active\_power\_kw | kW | 厂用电负荷（控制室、监控、无人机机库） | active\_power |
| feeders | array | 各支路负荷，如 `[{ name: "drone_dock", power_kw: 1.2 }]` | 平台自定义 |

北向文档中 60010 属于 Power-M 场景；本平台把它用作厂区自用电配电。

## 组串与优化器 Strings & Optimizers

组串是 agent 定位问题的主要粒度。平台把逆变器的 pvN\_u / pvN\_i 拆成独立资源，并直接算好同类比值和基线偏差。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/devices/{inverter_id}/strings` | 一台逆变器的全部组串实时数据 |
| GET | `/strings/{string_id}` | 单串详情（含组件数、所属 MPPT、优化器列表） |
| GET | `/strings/{string_id}/optimizers` | 该串各优化器实时数据 |
| GET | `/plants/{plant_id}/strings/ranking?metric=baseline_ratio&order=asc&limit=10` | 全站表现最差的组串，agent 巡检的第一步 |

**组串实时字段**

| 字段 | 单位 | 说明 |
| --- | --- | --- |
| string\_id / inverter\_id / mppt | — | `INV-09.PV07` / `INV-09` / 4 |
| modules / module\_wp | 块 / Wp | 串内组件数（22）/ 单块容量（580） |
| voltage\_v / current\_a / power\_kw | V / A / kW | 来自 pvN\_u、pvN\_i，功率由平台计算 |
| peer\_ratio | 0–1+ | 本串电流 ÷ 全站同时刻组串电流中位数 |
| baseline\_ratio | 0–1+ | peer\_ratio ÷ 本串过去 7 天 10:00–15:00 的 peer\_ratio 中位数；去掉了组件固有差异 |
| status | enum | `normal` / `low`（baseline\_ratio < 0.85）/ `zero`（有辐照但电流为 0）/ `no_data` |
| low\_since | 时间 | 持续偏低的起始时刻（正常时为 null） |
| est\_loss\_today\_kwh | kWh | 按同类中位数推算的当日损失 |
| optimizer\_count | 个 | 接了优化器时为数量，否则为 0 |
| comparable | bool | 当前时刻是否适合比较：逆变器非并网状态、辐照 < 300 W/m² 或限发时为 false，提醒 agent 不要拿这个时刻下结论 |

响应示例（积灰演示，29 日 10:25）：

```json
{
  "string_id": "INV-09.PV07", "inverter_id": "INV-09", "mppt": 4,
  "voltage_v": 838.2, "current_a": 6.41, "power_kw": 5.37,
  "peer_ratio": 0.80, "baseline_ratio": 0.81, "status": "low",
  "low_since": "2026-11-29T09:55:00+08:00", "est_loss_today_kwh": 14.2,
  "comparable": true, "as_of": "2026-11-29T10:25:00+08:00", "data_age_s": 40
}
```

优化器字段见设备一节。一串有优化器时，`/strings/{id}/optimizers` 可以把问题从「哪一串」缩小到「哪一块」：积灰时整串均匀偏低，热斑或碎裂时只有一两块 peer\_ratio 明显偏低。

## 历史与分析 History & Analytics

历史数据来自平台自己的时序库，不受北向「10 台设备、3 天」的限制。北向的小时 / 日 / 月 / 年报表合并成一个 `energy` 接口。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/history` | 任意资源、任意指标的时间序列 |
| GET | `/plants/{plant_id}/energy` | 发电量、辐照量、系统效率、收益的周期汇总 |
| POST | `/analytics/loss` | 计算某个对象在一段时间内的发电损失 |
| GET | `/analytics/anomalies` | 平台检测规则发现的异常 |

**`GET /history` 参数**

| 参数 | 示例 | 说明 |
| --- | --- | --- |
| ids | `INV-09.PV07,INV-09.PV01` | 资源 ID，最多 20 个，可混合类型 |
| metrics | `current_a,peer_ratio` | 任意实时字段名 |
| start\_time / end\_time | ISO 时间 | 5 分钟粒度最长 31 天，1 小时及以上不限 |
| interval | `5m` / `15m` / `1h` / `1d` | 采样间隔 |
| agg | `avg` / `min` / `max` / `last` / `sum` | 降采样方式，默认 avg |
| window | `10:00-15:00` | 只取每天这个时段（排除早晚影响） |
| comparable\_only | `true` | 去掉 comparable=false 的点 |

响应示例：

```json
{
  "interval": "1d", "agg": "avg", "window": "10:00-15:00",
  "series": [
    { "id": "INV-09.PV07", "metric": "peer_ratio",
      "points": [["2026-11-26", 0.96], ["2026-11-27", 0.91], ["2026-11-28", 0.85], ["2026-11-29", 0.80]] }
  ]
}
```

**`GET /plants/{plant_id}/energy`**：参数 `from`、`to`、`interval`（`1h` / `1d` / `1mo` / `1y`）。每个周期返回 `energy_kwh`（发电量）、`on_grid_kwh`（上网）、`consumption_kwh`（用电）、`irradiation_kwh_m2`（辐照量）、`theoretical_kwh`（理论发电量）、`performance_ratio`、`specific_yield_kwh_kwp`（等效利用小时）、`revenue`。

**`POST /analytics/loss`**

| 请求字段 | 说明 |
| --- | --- |
| targets | `["INV-09.PV07", ..., "INV-09.PV12"]` |
| start\_time / end\_time | 时间范围 |
| method | `peer_median`（默认，按同类中位数）/ `baseline`（按自身基线） |

响应：`expected_kwh`、`actual_kwh`、`loss_kwh`、`loss_value`（按电价）、`loss_per_day_kwh`、`method`、`assumptions`。演示数据中 INV-09 PV7–12 在 28 日损失约 64 kWh、29 日约 86 kWh。

**`GET /analytics/anomalies`**：参数 `plant_id`、`status`（`open` / `closed`）、`from`、`to`。每条异常包含 `anomaly_id`、`rule`（如 `string_below_baseline`）、`targets`、`started_at`、`metric`、`value`、`threshold`、`incident_id`（已关联的事件）。默认规则：baseline\_ratio < 0.85 持续 30 分钟，限 10:00–15:00、辐照 > 300 W/m²、逆变器并网状态。

## 告警与事件 Alarms & Incidents

告警是设备自己报的（来自北向）；事件是平台的工作单元，由告警或异常触发，一直跟到关闭。积灰这类问题没有告警，只会以异常的形式开出事件。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/alarms?plant_id=&status=active&severity=major&device_id=&from=&to=` | 告警列表 |
| GET | `/alarms/{alarm_id}` | 告警详情 |
| GET | `/incidents?status=open&assignee=pe` | 事件列表 |
| POST | `/incidents` | 开事件（通常由平台自动开，agent 也可以手动开） |
| GET / PATCH | `/incidents/{incident_id}` | 查看 / 更新状态、负责人、假设、结论 |
| POST | `/incidents/{incident_id}/steps` | 写入一条推理步骤（3D 角色卡的 ReAct 轨迹） |
| POST | `/incidents/{incident_id}/handoffs` | agent 之间交接（3D 里角色走过去交待） |

**告警字段**

| 字段 | 说明 | 北向来源 |
| --- | --- | --- |
| alarm\_id / code / name | 平台 ID / 告警码 / 告警名称 | alarmId / alarmName |
| severity | `critical` / `major` / `minor` / `warning` | lev（1–4） |
| status | `active` / `cleared` | 平台按北向告警是否还在列表里判断 |
| device\_id / device\_type | 告警设备 | devName / devTypeId / esnCode |
| raised\_at / cleared\_at | 产生 / 恢复时间 | raiseTime / 平台记录 |
| cause / repair\_suggestion | 原因 / 处理建议 | alarmCause / repairSuggestion |
| incident\_id | 关联的事件 | 平台 |

**事件字段**

| 字段 | 说明 |
| --- | --- |
| incident\_id / title | `INC-0142` / 「INV-09 PV7–12 电流偏低」 |
| status | `open` → `investigating` → `awaiting_field` → `awaiting_approval` → `in_progress` → `resolved` → `closed` |
| trigger | `{ kind: "anomaly" 或 "alarm", id }` |
| targets | 涉及的设备或组串 |
| assignee | 当前负责的 agent：`mgr` / `pe` / `ops` |
| hypotheses | `[{ cause: "soiling", confidence: 0.7 }, { cause: "shading", confidence: 0.2 }]` |
| root\_cause | 确认后的原因与依据（如无人机任务 ID） |
| est\_loss\_kwh / est\_loss\_value | 截至目前的损失 |
| linked | 关联的 tasks、commands、approvals |
| timeline | 时间线：状态变化、步骤、交接 |
| metrics | 发现用时、确认用时、解决用时 |

**推理步骤**（`POST /incidents/{id}/steps`）：`agent`、`kind`（`trigger` / `thought` / `action` / `observation` / `decision` / `result`）、`text`、`tool_call`（可选，`{ method, path, params, response_summary }`）。平台存下后通过事件流推给 3D 前端。

**交接**（`POST /incidents/{id}/handoffs`）：`from`、`to`、`type`（`inspection_request` / `cleaning_proposal` / `work_order` / `report`）、`summary`、`payload`。交接会把事件的 assignee 改成接收方。

## 现场任务、天气、控制指令与审批

物理动作走 tasks，系统控制走 commands；两者在触发审批策略时都先生成 approval，Farm Manager 批准后才执行。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/assets?type=drone` | 无人机、清洗机器人、班组的可用状态 |
| POST | `/tasks` | 创建现场任务 |
| GET | `/tasks/{task_id}` | 任务状态与结果 |
| POST | `/tasks/{task_id}/cancel` | 取消任务 |
| GET | `/plants/{plant_id}/weather/forecast?hours=6` | 逐小时天气预报 |
| POST | `/commands` | 创建控制指令 |
| GET | `/commands/{command_id}` | 指令状态 |
| GET | `/approvals?status=pending` | 待审批列表 |
| POST | `/approvals/{approval_id}/decision` | 批准或驳回 |

**资产**（`/assets`）：`asset_id`（`D-02`、`R-09`、`CREW-A`）、`type`（`drone` / `cleaning_robot` / `crew`）、`status`（`available` / `busy` / `charging` / `offline`）、`battery`（0–1）、`location`、`assigned_rows`（机器人负责的组串）。

**现场任务**

| 字段 | 说明 |
| --- | --- |
| type | `drone_inspection` / `robot_cleaning` / `crew_visit` |
| targets | `["INV-09.PV07", ..., "INV-09.PV12"]` |
| asset\_id | 指定设备，留空则平台自动分配 |
| incident\_id / reason | 关联事件 / 派单理由 |
| priority / scheduled\_for | `low` / `medium` / `high`；留空即刻执行 |
| est\_cost / currency | 平台估算成本，超过阈值触发审批 |
| status | `pending_approval` / `queued` / `in_progress` / `completed` / `failed` / `cancelled` |
| eta / started\_at / completed\_at | 时间 |
| result | 巡检：`{ finding: "soiling", coverage: 0.79, cracks: false, hotspots: 0, image_url }`；清洗：`{ cleaned: true, strings: [...] }` |

`finding` 的取值：`soiling` / `shading` / `damaged_connector` / `cracked_module` / `hotspot` / `no_anomaly`。

**天气预报**：每小时 `time`、`rain_probability`（0–1）、`cloud_cover`（0–1）、`irradiance_forecast_w_m2`、`wind_speed_m_s`。Field Ops 用它决定「现在飞还是明天飞」。

**控制指令**

| 字段 | 说明 |
| --- | --- |
| type | `inverter_power_limit` / `ess_dispatch` |
| targets | 逆变器列表，或 `["plant-a"]` 表示全站 |
| params | 功率限制：`{ limit_kw 或 limit_ratio, until }`；储能：`{ mode: "force_charge" 或 "force_discharge" 或 "auto", power_kw, target_soc 或 duration_min }` |
| reason / incident\_id | 理由 / 关联事件 |
| expected\_effect | agent 预估的效果，如 `{ saved_kwh: 120 }`，审批人可见 |
| status | `pending_approval` / `approved` / `rejected` / `executing` / `applied` / `verified` / `failed` |
| verification | 平台执行后用实时数据核对：`{ checked_at, ok, observed: { state: "limited", ac_power_kw: 129.5 } }` |

指令在平台层转成北向控制接口（电池充放电任务、逆变器有功功率设置任务），演示时转给模拟器。

**审批**

| 字段 | 说明 |
| --- | --- |
| approval\_id / subject | `APR-0031` / `{ kind: "task" 或 "command", id }` |
| requested\_by / approver\_role | 发起的 agent / 审批角色（默认 `farm_manager`） |
| summary | 一句话说明要做什么 |
| cost / benefit | 成本与预估收益，如 `{ cost: 300, loss_per_day: 19, payback_days: 16 }` |
| status | `pending` / `approved` / `rejected` / `expired` |
| decision | `{ by, decision, comment, decided_at }` |

默认策略：无人机巡检不需审批；清洗工单和所有控制指令需要审批。阈值写在平台配置里。

## 事件流 Events（给 3D 前端）

3D 场景里的一切动画都由这里的事件驱动：角色走动对应 handoff，无人机起飞对应 task.started，角色卡里的推理对应 incident.step。

`GET /events?plant_id=plant-a&since=<seq>`，Server-Sent Events，每条带递增的 `seq`，断线重连时用 `since` 补发。

| 事件 type | 触发时机 | 3D 前端的表现 |
| --- | --- | --- |
| `telemetry.tick` | 每 5 秒：全站功率、辐照、时钟 | 更新左上角功率和时钟 |
| `string.status_changed` | 组串变为 low / zero / normal | 对应面板变色 |
| `alarm.raised` / `alarm.cleared` | 告警产生 / 恢复 | 设备上方出现 / 消失告警标记 |
| `anomaly.detected` | 检测规则触发 | 异常区域亮起橙色框 |
| `incident.created` / `incident.updated` | 事件状态变化 | 更新区域标签文字 |
| `incident.step` | agent 写入一条推理步骤 | 角色头顶思考气泡，角色卡追加一条 |
| `agent.status` | agent 状态变化（idle / thinking / walking / waiting） | 名牌圆点颜色、姿势 |
| `handoff` | agent 交接 | 发起方走向接收方，到达后显示对话气泡 |
| `task.started` / `task.progress` / `task.completed` | 现场任务变化 | 无人机起飞、扫描、返航；机器人移动 |
| `approval.requested` / `approval.decided` | 审批发起 / 结果 | Farm Manager 思考 → 批准气泡 |
| `command.applied` / `command.verified` | 指令下发 / 核对完成 | 逆变器状态灯变化、储能电量条变化 |

示例：

```json
{ "seq": 1204, "type": "handoff", "time": "2026-11-29T10:27:40+08:00",
  "incident_id": "INC-0142", "from": "pe", "to": "ops",
  "handoff_type": "inspection_request",
  "summary": "请检查 INV-09 PV7–12，疑似积灰" }
```

## Agent 工具清单与落地说明

每个工具对应一个接口，可以直接做成 function calling 或 MCP 工具。三个角色共用读取类工具，执行和审批工具按角色分配。

| # | 工具 | 接口 | Platform Engineer | Field Ops | Farm Manager |
| --- | --- | --- | --- | --- | --- |
| 1 | get\_plant\_status | `GET /plants/{id}/realtime` | ✓ | ✓ | ✓ |
| 2 | list\_devices | `GET /plants/{id}/devices` | ✓ | ✓ |  |
| 3 | get\_device\_realtime | `GET /devices/{id}/realtime` | ✓ | ✓ | ✓ |
| 4 | get\_inverter\_strings | `GET /devices/{id}/strings` | ✓ |  |  |
| 5 | rank\_strings | `GET /plants/{id}/strings/ranking` | ✓ |  |  |
| 6 | get\_optimizers | `GET /strings/{id}/optimizers` | ✓ |  |  |
| 7 | query\_history | `GET /history` | ✓ |  | ✓ |
| 8 | get\_energy\_report | `GET /plants/{id}/energy` | ✓ |  | ✓ |
| 9 | estimate\_loss | `POST /analytics/loss` | ✓ |  | ✓ |
| 10 | list\_alarms | `GET /alarms` | ✓ | ✓ | ✓ |
| 11 | list\_anomalies | `GET /analytics/anomalies` | ✓ | ✓ | ✓ |
| 12 | get\_weather\_forecast | `GET /plants/{id}/weather/forecast` |  | ✓ | ✓ |
| 13 | list\_assets | `GET /assets` |  | ✓ |  |
| 14 | get\_incident | `GET /incidents/{id}` | ✓ | ✓ | ✓ |
| 15 | update\_incident | `PATCH /incidents/{id}` | ✓ | ✓ | ✓ |
| 16 | log\_step | `POST /incidents/{id}/steps` | ✓ | ✓ | ✓ |
| 17 | handoff | `POST /incidents/{id}/handoffs` | ✓ | ✓ | ✓ |
| 18 | create\_task | `POST /tasks` |  | ✓ |  |
| 19 | get\_task | `GET /tasks/{id}` | ✓ | ✓ | ✓ |
| 20 | propose\_command | `POST /commands` | ✓ |  |  |
| 21 | get\_command | `GET /commands/{id}` | ✓ |  | ✓ |
| 22 | list\_approvals | `GET /approvals` |  |  | ✓ |
| 23 | decide\_approval | `POST /approvals/{id}/decision` |  |  | ✓ |
|  | **合计** |  | **18** | **13** | **16** |

**演示剧情对应的调用顺序**

1. **发现**：检测规则触发 `anomaly.detected`，平台自动开出 INC-0142，指派给 Platform Engineer。
2. **远程诊断（Platform Engineer）**：`get_inverter_strings`（INV-09）→ `get_device_realtime`（EMI-01，排除辐照和限发原因）→ `query_history`（PV7–12 近 4 天的 `baseline_ratio`，看到逐日下滑）→ `estimate_loss`。结论：六串均匀、逐日下降，疑似积灰，也不排除遮挡，需要现场目视确认。`update_incident` 写入假设和损失，然后 `handoff` 给 Field Ops（type: `inspection_request`）。这一步不提清洗。
3. **安排巡检（Field Ops）**：`list_assets`（挑一台可用且电量够的无人机）→ `get_weather_forecast`（确认未来一小时可以飞）→ `create_task`（`drone_inspection`，无人机巡检不需要审批）。然后等无人机飞完，agent 进入等待状态。
4. **无人机汇报**：平台发 `task.completed`，叫醒 Field Ops。`get_task` 拿到结果：`finding: soiling`，覆盖率 79%，无裂纹、无热斑。
5. **决定是否清洗（Field Ops）**：按下方「Field Ops 判断依据」做决定。演示中是积灰、未来 6 小时没有雨（干旱期）、R-09 可用，所以 `create_task`（`robot_cleaning`）。清洗要花钱，平台自动生成审批单，任务状态为 `pending_approval`。Field Ops `log_step` 说明为什么现在洗而不是等下雨。
6. **审批（Farm Manager）**：`approval.requested` 叫醒 Farm Manager。`list_approvals` 看到成本 RM300、每天损失约 RM19、约 16 天回本，`get_incident` 看无人机证据，然后 `decide_approval` 批准。
7. **清洗**：平台把任务发给机器人 R-09，约 13 个模拟分钟完成。`task.completed` 叫醒 Field Ops，确认清洗完成后 `handoff` 给 Platform Engineer（type: `report`），请它验证。
8. **验证与关闭（Platform Engineer）**：等下一轮采集后 `get_inverter_strings`，确认 PV7–12 的 `status` 回到 `normal`，写入 `result` 步骤，`update_incident` 设为 `resolved`。Farm Manager 收到一句话结案摘要。

**Field Ops 判断依据**（写进 Field Ops 的 system prompt，由 agent 自己判断，不硬编码）

| 无人机结果 | 天气与资产 | Field Ops 的动作 |
| --- | --- | --- |
| `soiling` | 未来 6 小时下雨概率低，机器人可用 | 创建清洗任务，等待审批 |
| `soiling` | 未来 6 小时很可能下大雨 | 先不洗，记录原因；雨后由 Platform Engineer 复查，没恢复再洗 |
| `soiling` | 机器人忙或电量不足 | 排到机器人空闲时，告知 Farm Manager 预计时间 |
| `shading` | — | 不洗。交回 Platform Engineer，作为长期问题记录 |
| `damaged_connector` / `hotspot` / `cracked_module` | — | 不洗。交回 Platform Engineer 并通知 Farm Manager，需要派人维修（v1 不支持 `crew_visit`，只记录和上报） |
| `no_anomaly` | — | 交回 Platform Engineer，请它重新检查数据 |

**和已有 mock 的关系**

- 现有 `vsf-mock` 保留为「北向模拟器」，继续输出北向格式。
- 平台层新写一个数据采集器，每 5 分钟拉取北向（或模拟器）、写入时序库，并计算 peer\_ratio、baseline\_ratio 等衍生指标。
- 模拟器里现有的 `/sim/actions/*`（无人机、清洗）和天气预报，由平台的 tasks 和 weather 接口在内部调用。
- 演示时可以把采集器和平台 API 做成同一个进程，省掉部署时序库；接口形状不变。

**已定的默认值**（原「待确认的问题」）

- 优化器：只有 INV-12 装了，数据由模拟器产生。接真实电站时再确认北向是否提供。
- 审批阈值：见实现规格第 11 条。
- 数据保留：演示期间不删数据，上线再定。
- 异常规则：v1 只做「组串低于基线」这一条，其他规则留在末尾的待决策清单里。

## 后端结构决策：REST 与 MCP 同进程、共用 service 层

**决定**：后端是普通的 FastAPI 服务。REST 和 MCP 是挂在同一进程里的两个入口，都直接调用同一套 service 层函数。MCP 不单独起服务，也不通过 HTTP 转调 REST。

```
                 ┌────────────── FastAPI 进程 ──────────────┐
 3D 前端 ──REST/SSE──▶ /api/*  ─┐                            │
 Agents  ──MCP──────▶ /mcp/<role> ─┼─▶ service 层（23 个工具的逻辑）
 调试    ──curl─────▶ /api/*  ─┘        │                    │
                 │   collector · 检测规则 · 调度器 ──▶ SQLite │
                 └──────────────────────────────────────────┘
                                │ 每 5 分钟拉一次
                          mock 北向（vsf-mock/server.py）
```

**为什么不把整个后端做成 MCP**

- 后端的一大半不是给 agent 调用的：collector 定时拉数、检测规则、调度器、给前端的 SSE 推送，这些都表达不成 MCP 工具。
- 3D 前端需要 REST 和 SSE。
- 现场排错时，用 curl 调 REST 远比起一个 MCP 客户端快。

**为什么不让独立的 MCP 服务去调 REST**

- 多一个进程、多一跳 HTTP，就多一份延迟和一个故障点。
- 参数校验和错误信息要做两遍，agent 拿到的提示容易走样。

**约定**

- 每个工具的逻辑只在 service 层写一次。REST 路由和 MCP 工具各自是三到五行的薄包装，返回同一个信封 `{ok, summary, as_of, data, hints}`。
- MCP 按角色分三个入口 `/mcp/pe`、`/mcp/ops`、`/mcp/mgr`，每个只暴露 `roles.json` 里该角色的工具。
- SQLite 只有一个写线程（WAL 模式）。采集、事件、任务、审批、log\_step 的写操作都提交到这个线程的队列；读取用独立连接。
- 调度器被事件触发后，用 OpenAI Agents SDK 启动对应角色的 agent，连接它的 `/mcp/<role>`。开发时用 `codex mcp add` 把同一个地址接进 Codex CLI 做手动测试。

**实现顺序**（每一步都要能单独验证）

1. service 层和 SQLite 表结构，加单元测试：用 mock 数据回放，INV-09 的 PV7–12 要在 29 日 10:25 左右被检测出来，INV-05 的 PV14 要在 18 日被检测出来，其他日期不能误报。
2. REST 路由，用 curl 跑通 23 个工具对应的接口。
3. MCP 入口，用 Codex CLI 逐个调用工具测试。
4. 调度器和 agent 运行时，跑通积灰的完整流程：检测 → 无人机巡检 → 清洗审批 → 机器人清洗 → 验证恢复。
5. 给 3D 前端的 SSE 事件流。

## 实现规格（v1）

写代码以本节为准。前文与本节冲突时，以本节为准。代码里的 Python 包名用 `vsf_platform`，不要用 `platform`，它会和标准库重名。

### 1. 模拟时钟

- 平台里所有「现在」都取模拟时钟 `sim_now`，禁止调用 `datetime.now()` 或 `time.time()` 做业务判断。
- clock 模块每 1 秒（真实时间）调一次 mock 的 `GET /sim/state`，读 `time_ms`、`speed`、`paused`；两次同步之间按 `speed` 外推。
- 平台代码允许调用的 `/sim/*` 只有 `/sim/state`。`/sim/clock`、`/sim/fast_forward`、`/sim/faults` 只给人在演示控制台上用；`/sim/truth` 和 `out/truth/` 只给测试打分用，平台和 agent 都禁止读取。
- SQLite 里时间一律存整数 epoch 秒（列名 `ts`）。对外输出 `Asia/Kuala_Lumpur` 本地 ISO 时间（`+08:00`）。
- 采集点时间 `ts = floor(sim_now / 300) × 300`。

### 2. 冷启动导入

- 启动时如果库是空的：先从 mock 的 `/thirdData/stations` 和 `/thirdData/getDevList` 建电站、设备、组串表，再导入 `vsf-mock/out/history/*.csv.gz`、`out/kpi/station_*.csv`、`out/alarms.json`。
- **只导入 `collectTime ≤ sim_now` 的行。** 历史文件写到 29 日 10:30，时钟从 09:45 开始，多出来的是「未来」数据。
- 导入后按第 4 条回算全部衍生指标和每日基线。冷启动不回放检测规则，不生成历史异常或事件；检测从 `sim_now` 开始。
- 导入的历史告警全部标为 `cleared`，`cleared_at` 留空；随后第一次 `getAlarmList` 会把仍在活动的告警重新标为 `active`。
- 演示重置：`python -m vsf_platform.reset` 删库重导，并调 `/sim/clock` 把时间设回场景的 `clock_start`。

### 3. 采集器

- `sim_now` 每跨过一个 5 分钟边界就跑一轮：`getStationRealKpi`；`getDevRealKpi` 按设备类型批量调（每次最多 100 台，优化器 396 个分 4 次）；`getAlarmList`。
- 登录：`POST /thirdData/login`，从响应头拿 `xsrf-token`，后续请求带上；返回未登录错误时重新登录一次。
- 时间跳跃：本轮 `ts` 与上一个已入库的点相差超过 5 分钟（快进或断线恢复）时，用 `getDevHistoryKpi` 回填缺口（每次最多 10 台、3 天，分批调）。缺口超过 3 天只回填最近 3 天，并记一条 warning。优化器不回填。
- 单位换算：W → kW；% → 0–1（效率、SOC、SOH）；MJ/m² → kWh/m²（÷ 3.6）。
- 通信中断：逆变器状态码 45056 或数值为空时 `online=false`，数值存 null，不参与中位数计算。
- 每轮结束：写一条 `telemetry.tick` 事件，然后调用规则引擎。

### 4. 衍生指标（算法与 `examples/monitor_rule.py` 一致）

- 组串：`current_a = pvN_i`，`voltage_v = pvN_u`，`power_kw = u × i / 1000`。
- `peer_median_a`：同一时刻、逆变器状态为 512 的全部组串电流的中位数。
- `peer_ratio = current_a / peer_median_a`；中位数 ≤ 0.1 A 时为 null。
- `comparable`：逆变器状态为 512，且 EMI 辐照 > 300 W/m²。
- 每日基线：每天第一轮采集时计算并存入 `string_baseline` 表。每串先算前 7 个自然日的「日比值」（当天 10:00–15:00 且 comparable 的 `peer_ratio` 中位数），再取这几个日比值的中位数。不足 3 天时为 null。
- `baseline_ratio = peer_ratio / baseline`。
- `status` 按优先级判断：`no_data`（无数据或离线）→ `zero`（comparable 且电流 < 0.1 A）→ `low`（`baseline_ratio` < 0.85）→ `normal`。
- `low_since`：当前这段连续 `low` 的第一个点。
- `est_loss_today_kwh`（peer\_median 法）：当天所有状态 512 的点求和 Σ max(0, `peer_median_a` − `current_a`) × `voltage_v` / 1000 × 5/60。
- 优化器 `peer_ratio = output_power_w / 同串其余优化器 output_power_w 的中位数`。
- `performance_ratio_today = energy_today_kwh / (irradiation_today_kwh_m2 × capacity_kwp)`。
- `grid_connection_state`：早于并网日期为 `not_connected`；电表离线或全部逆变器故障为 `disconnected`；其他为 `connected`。

### 5. 检测规则（v1 只做一条）

- `string_below_baseline`：每轮对每串取最近 6 个点（30 分钟）。6 个点全部满足「本地时间 10:00–15:00、comparable、`baseline_ratio` < 0.85」时触发，`started_at` 取这 6 个点中的第一个。
- 同一台逆变器上 30 分钟内触发的组串合并成一个异常，`targets` 列出全部组串。
- 恢复：异常涉及的组串在 comparable 时段连续 6 个点 `baseline_ratio` ≥ 0.9，异常改为 `closed`，并写入关联事件的时间线。
- 规则引擎写成纯函数 `evaluate(rows) -> list[Anomaly]`，不访问数据库和时钟，这样测试可以直接回放历史。

### 6. 告警同步

- 每轮 `getAlarmList`：出现新的（alarmId, devName, raiseTime）→ 写入，发 `alarm.raised`；上一轮有、这一轮没有 → `cleared_at = sim_now`，发 `alarm.cleared`。
- 级别映射：lev 1 → critical，2 → major，3 → minor，4 → warning。

### 7. 统一返回格式

- service 函数统一返回信封 `{ok, summary, as_of, data, truncated?, total?, hints?}`。失败返回 `{ok: false, error: {code, message, hint}}`。
- REST 直接返回同一个 JSON。成功为 200（创建为 201）；失败按错误码映射：`invalid_argument` 400、`not_allowed` 403、`not_found` 404、`conflict` 409、`not_supported` 422、`upstream_unavailable` 503。
- `summary` 由 service 生成：一句英文，带关键数字。字段名、取整规则和长度限制见「给 OpenAI 模型的工具 schema 与返回格式」一节和 `response_examples.json`。

### 8. 存储表结构（SQLite）

| 表 | 主键 | 主要字段 |
| --- | --- | --- |
| `plants` | plant\_id | 电站基本信息各字段、source\_plant\_code |
| `devices` | device\_id | type、type\_id、name、parent\_id、serial、model、software\_version、rated\_power\_kw、source\_dev\_id、source\_dev\_dn、lat、lon、scene\_x、scene\_z |
| `strings` | string\_id | inverter\_id、pv\_index、mppt、modules、module\_wp、optimizer\_count |
| `inverter_5m` | (device\_id, ts) | online、state\_code、ac\_power\_kw、reactive\_power\_kvar、dc\_power\_kw、efficiency、internal\_temp\_c、电压电流、power\_factor、grid\_frequency\_hz、energy\_today\_kwh、energy\_total\_kwh |
| `string_5m` | (string\_id, ts) | voltage\_v、current\_a、power\_kw、peer\_median\_a、peer\_ratio、baseline\_ratio、comparable、status |
| `emi_5m` / `meter_5m` / `ess_5m` / `acd_5m` / `optimizer_5m` | (id, ts) | 与「设备」一节中对应设备的实时字段同名 |
| `string_baseline` | (string\_id, day) | baseline、days\_used |
| `alarms` | alarm\_id | source\_alarm\_id、code、name、severity、device\_id、raised\_at、cleared\_at、status、cause、repair\_suggestion、incident\_id |
| `anomalies` | anomaly\_id | rule、targets（JSON）、started\_at、ended\_at、metric、value、threshold、status、incident\_id |
| `incidents` | incident\_id | title、status、trigger\_kind、trigger\_id、targets、assignee、hypotheses、root\_cause、est\_loss\_kwh、created\_at、updated\_at、resolved\_at |
| `incident_timeline` | id | incident\_id、ts、kind（status / step / handoff / link）、agent、payload（JSON） |
| `tasks` / `commands` / `approvals` | 各自 ID | 字段同前文对应章节，另加 source\_task\_id、created\_by、idempotency\_key |
| `events` | seq（自增） | ts、type、incident\_id、payload（JSON）；同时是 SSE 和调度器的数据来源 |
| `tool_calls` | id | ts、agent、tool、args、ok、latency\_ms、incident\_id |

- 所有 `_5m` 表都建 `(ts)` 索引。v1 不建小时和日汇总表，查询时用 GROUP BY 现算。

### 9. 现场任务与模拟器对接

| 平台 task type | 调用 mock | 参数映射 | 模拟耗时 |
| --- | --- | --- | --- |
| `drone_inspection` | `POST /field/drone_inspections` | `{inverter: 9, strings: [7, …, 12], drone: "D-02"}` | 6 分钟 |
| `robot_cleaning` | `POST /field/cleanings` | `{inverter: 9, strings: [7, …, 12], robot: "R-09", work_order: <task_id>}` | 4 分钟 + 每串 1.5 分钟 |
| `crew_visit` | 无 | v1 返回 `not_supported` | — |

- 一个任务的 targets 必须属于同一台逆变器，否则返回 `invalid_argument`。
- 任务观察器：每 2 秒（真实时间）查询一次进行中的任务 `GET /field/tasks/{source_task_id}`。状态变为 completed 时映射结果、更新任务，并发 `task.completed`。
- 结果映射：`coverage_pct` → `coverage`（÷ 100）；`image` → `image_url = /static/inspections/<image>.jpg`；优化器名 `OPT-12-03-14` → `INV-12.PV03.M14`。
- `/assets` 来自 `GET /field/assets`。天气预报来自 `GET /field/weather_forecast`：`hour` 改名为 `time`；mock 不提供的 `irradiance_forecast_w_m2`、`wind_speed_m_s` 返回 null。

### 10. 控制指令

- v1 只支持全站限功率（`inverter_power_limit`，targets 为 `["plant-a"]`），映射到 mock 的 `POST /sim/faults {type: "curtailment", cap_kw, end}`。单台逆变器限功率和 `ess_dispatch` 返回 `not_supported`，等 mock 补上接口再做。
- 核对：执行后的下一轮采集里，全站功率 ≤ 限值 × 1.02 → `verified`，否则 → `failed`。
- 积灰主流程不用控制指令。

### 11. 审批默认值

- 无人机巡检：不需要审批，成本 0。
- 机器人清洗：一律需要审批，`est_cost = 50 MYR × 串数`。
- 控制指令：一律需要审批。
- 审批单写明收益：`loss_per_day` = 目标组串最近一天的 `est_loss` × 电价；`payback_days = cost / loss_per_day`。
- 120 个模拟分钟没人处理 → 审批 `expired`，对应任务改为 `cancelled`。

### 12. 事件流 payload

每条事件都是 `{seq, type, time, plant_id, incident_id, data}`（`incident_id` 可为 null），`data` 按类型：

| type | data |
| --- | --- |
| `telemetry.tick` | plant\_ac\_kw、irradiance\_w\_m2、speed |
| `string.status_changed` | string\_id、from、to、baseline\_ratio |
| `alarm.raised` / `alarm.cleared` | alarm\_id、device\_id、name、severity |
| `anomaly.detected` | anomaly\_id、rule、targets、value |
| `incident.created` / `incident.updated` | title、status、assignee |
| `incident.step` | agent、kind、text |
| `agent.status` | agent、status |
| `handoff` | from、to、type、summary |
| `task.started` / `task.progress` / `task.completed` | task\_id、type、asset\_id、targets、status、progress（0–1）、result |
| `approval.requested` / `approval.decided` | approval\_id、subject、summary、decision |
| `command.applied` / `command.verified` | command\_id、type、status |

### 13. 验收数字（写进测试）

- 用 demo 场景的历史数据回放规则：只能触发两处，INV-05 PV14（18 日）和 INV-09 PV7–12（29 日，10:25 触发，`started_at` 为 10:00）。其他组串和日期一条都不能有。
- INV-09 PV7–12 每天 `peer_ratio` 中位数：26–29 日约为 0.96、0.91、0.85、0.80。
- `est_loss`（peer\_median 法）：28 日 INV-09 PV7–12 合计约 61 kWh，容差 ±10%。
- 对 INV-09 PV7–12 派无人机巡检，结果必须是 `soiling`；清洗完成后的下一轮采集，这 6 串的 `status` 回到 `normal`。

## Agent 唤醒与路由

agent 不轮询数据，由后端的调度器按事件唤醒。告警、异常、交接、任务完成、审批请求都会自动叫醒对应的 agent；唤醒消息里带上事件摘要，agent 不用先查一遍就能开始工作。

| 事件 | 条件 | 叫醒谁 | 平台自动做的事 |
| --- | --- | --- | --- |
| `alarm.raised` | 紧急或重要级别 | Platform Engineer | 开事件或归并到已有事件；紧急级别同时发一条摘要给 Farm Manager |
| `alarm.raised` | 次要或提示级别 | 不单独叫醒 | 挂到已有事件，或留到下次每小时巡检处理 |
| `alarm.cleared` | 已关联事件 | 事件负责人 | 记入事件时间线，由负责人确认是否关闭 |
| `anomaly.detected` | 任意检测规则触发 | Platform Engineer | 开事件或归并 |
| `handoff` | — | 接收方 | 把事件负责人改成接收方 |
| `task.completed` / `task.failed` | — | 任务创建者（通常是 Field Ops） | 把结果写进事件 |
| `approval.requested` | — | Farm Manager | — |
| `approval.decided` | — | 申请方 | 批准后放行对应的任务或指令 |
| `command.verified` / `command.failed` | — | 指令提出者（Platform Engineer） | — |
| `incident.stale` | 事件 30 个模拟分钟无进展 | Farm Manager | 升级提醒 |
| `routine.*` | 按模拟时钟定时 | 对应角色 | 开机检查、每小时巡检、日报、周报 |

**路由规则**

- 归并：同一台设备、同一台逆变器下的组串或优化器，30 分钟内的告警和异常归入同一个事件。例如 INV-11 的「风扇异常」和「机内温度高」只开一个事件。
- 串行：每个 agent 同一时刻只处理一件事。忙的时候新事件进队列，按严重程度排序，同一事件的多条消息合并成一次唤醒。
- 去抖：告警在 10 分钟内反复产生和恢复时，等它稳定 5 分钟再叫醒。
- 唤醒消息内容：事件类型、一句话摘要、事件 ID、涉及的设备或组串、当前模拟时间。
- 权限：被唤醒的 agent 只加载自己角色的工具。

积灰演示里没有告警，由 `anomaly.detected` 叫醒 Platform Engineer；风扇故障（INV-11）和组串断路（INV-05）则由 `alarm.raised` 直接叫醒。

## 给 OpenAI 模型的工具 schema 与返回格式

23 个工具全部用 Responses API 的 function tool 格式并开启 strict 模式，定义在 `agent-tools/tools.json`，按角色分配见 `roles.json`（Platform Engineer 18 个、Field Ops 13 个、Farm Manager 16 个）。全部工具定义合计约 4,300 tokens。

**参数 schema 规则（strict 模式要求）**

- 每个对象的所有字段都列在 `required` 里，并设 `additionalProperties: false`。
- 可选参数写成「类型或 null」，如 `"type": ["string", "null"]`，模型不用时传 null。
- 能枚举的都用 enum；数量类参数带上下限（如 `limit` 1–50）。
- 时间参数名用 `start_time` / `end_time`，避免 `from` 在 Python 里是关键字。
- 每个工具描述都写明「什么时候用」，参数描述带真实 ID 示例。

**返回格式（所有工具一致）**

| 字段 | 说明 |
| --- | --- |
| ok | true 或 false |
| summary | 平台写好的一句英文结论，带关键数字；模型不解析 data 也能回答 |
| as\_of | 数据时间，本地 ISO 格式 |
| data | 扁平对象，最多两层，字段名带单位 |
| truncated / total | 列表最多 50 条，超出时告诉模型还有多少 |
| hints | 最多 2 条下一步建议，用真实工具名和 ID |
| error | 失败时 `{ code, message, hint }`，hint 告诉模型怎么改 |

其他约定：数字统一取整（功率和电量 1 位小数、电压取整、电流和比值 2 位小数、金额取整）；历史数据只返回统计量和最多 48 个点；不返回毫秒时间戳；单次返回控制在约 1,500 tokens 以内。完整示例见 `response_examples.json`。

**推理过程怎么显示在 3D 里**：OpenAI 的推理模型不返回完整的思考内容，所以角色卡上的「思考」由 agent 主动调用 `log_step` 写入（每条一两句）；工具调用本身由平台自动记录为 action / observation。

## 待决策的补充项（2026-11-26 评估）

以下是对数据参数和后端骨架的缺口评估，尚未决定是否实施。勾选表示决定做。

**必须补（影响 agent 判断或演示）**

- [ ] 理论应发值：加基于物理的 `expected_power_kw` 和实际与理论之比（逆变器、组串、优化器），用来发现全站或整串均匀下降的问题
- [ ] 降雨数据：现场系统补历史天气接口（逐日降雨量），并新增对应工具
- [ ] 运维历史：运维记录表（清洗、维修、更换），组串返回带 `last_cleaned_at`
- [ ] 检测规则补全：优化器规则（功率 < 同串中位数 80% 或温度高 15 °C 以上）、逆变器效率或温度异常、电表与逆变器电量对账、数据过期
- [x] 事件合并：同一台逆变器、同一时间窗口内的异常归并为一个事件
- [x] 工具权限隔离：MCP 按角色分路径（`/mcp/pe`、`/mcp/ops`、`/mcp/mgr`）或按 key 过滤，服务层再校验
- [ ] 工具 schema 补相对时间（`last_1h` / `last_24h` / `last_3d` / `last_7d`）和 ID 自动纠正（返回 `resolved_from`）

**应该补（影响稳定性）**

- [ ] 时钟跳转与断线补数：采集器发现时间跳跃或通信恢复时，用历史接口回填
- [x] agent 唤醒去抖：同一事件处理中不重复唤醒，每个 agent 同时只处理一件事
- [ ] 演示重置与录播兜底：数据库快照加时钟复位；录制一次成功运行的事件流，现场失败时回放

**加分项**

- [ ] agent 可观测性：工具耗时、成功率、token 用量，开启 OpenAI tracing，做一页指标面板
- [ ] 用真值自动打分：对比 agent 判断与 `/sim/truth`，统计准确率、发现用时、误报

**待定的设计问题**

- [ ] 优化器覆盖范围：只装在 INV-12（现状），还是全站 4,752 块都装
