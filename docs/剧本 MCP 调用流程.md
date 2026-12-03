# 剧本 MCP 调用流程

适用：out-v3数据包、当前35工具后端。所有时间为MYT（UTC+8），以下是运行时应执行的调用协议，不表示后端已强制所有顺序。调用返回`ok=false`必须处理，不能继续假设动作成功。

## 1. 开始之前

### 1.1 三角色与操作员

| 身份 | 标识 | 职责 |
|---|---|---|
| Wei Jie | pe | 数据判断、建立调查、损失证据、恢复验收、结案 |
| Ravi | ops | 巡检、清洗提议、模拟厂商开单、隔离申请、维修完成记录 |
| Aisyah | mgr | 清洗审批、隔离审批、异常升级、日报 |
| 业主/操作员 | human | 需要人工授权的决定、模拟时钟、检查点及人工接管；没有human MCP入口 |

同一个工具调用必须使用对应角色的MCP连接。`handoff(to="ops")`只记录交接并发事件，不会自动执行下一位agent。生产运行时需消费SSE、路由给agent、持久化队列并执行。

### 1.2 ID不要混用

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

### 1.3 起点与前史

从12/5 09:45直接启动源数据，只会有观测和已计算日检，不会凭空出现agent保修单。要展示“厂商已约14:00”，先真实跑完微裂纹前史，暂停在12/5 09:45，保存平台和外部agent完整检查点。

检查点恢复需包括agent的会话、待办、事件seq和本回合业务ID。旧版本数据/检查点不能与out-v3混用。不要通过把时间倒拨或只清空任务假装恢复。

## 2. 主线 main：六串积灰

### 2.1 前几天应发生什么

| 日期 | 数据故事 | Agent操作 |
|---|---|---|
| 11/30 | 六串正常 | 正常体检，不派单 |
| 12/1 | 阴天，全站一起下降，六串相对水平仍正常 | PE查EMI、组串、状态，解释天气影响；不清洗 |
| 12/2 | 六串约96.7% | 可记录趋势，未到85%告警线，不开积灰处置 |
| 12/3 | 约91% | 继续观察；与微裂纹调查分开 |
| 12/4 | 约87% | 接近阈值，仍未满足积灰触发条件 |
| 12/5 | 约80% | 10:00—10:25六个相邻可比区间后触发 |

### 2.2 10:25，PE接到异常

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

### 2.3 Ravi巡检

1. `get_incident`读取交接。
2. `get_weather_forecast(plant_id="plant-a",hours=6)`评估未来天气；预报不等于当前实测。
3. `list_assets(type="drone")`确认D-02可用。
4. `create_task(type="drone_inspection",targets=六串,asset_id="D-02",incident_id=当前事件,reason=证据,idempotency_key=稳定key)`。
5. 保存返回的task_id，等待`task.completed`或调用`get_task`检查。

任务耗时约6模拟分钟。若返回queued并含waiting_reason，是天气/风/未知观测阻止启动；不要当作失败后又创建同一任务。工具没有mode参数，不传visual或thermal。

巡检完成后，检查`result.finding`。main应为soiling，不能提前读取尚未完成的结果，也不能看到soiling就忽略其他当前证据。

### 2.4 储能充电干扰

10:30开始充电，第一个完整充电区间截至10:35。发现上网功率下降时，PE调用：

- `get_device_realtime(device_id="ESS-01")`：正power_kw表示充电。
- `get_device_realtime(device_id="METER-01")`：正active_power_kw表示上网。
- `get_plant_status(plant_id="plant-a")`：比较光伏AC与净上网功率。

解释`电表≈光伏AC×0.988−站内负荷−ESS`。不要为这个正常充电额外派巡检。无需调用ess_dispatch；当前该控制仍不支持。

### 2.5 提议清洗与审批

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

### 2.6 恢复验收与结案

1. task.completed只代表任务完成。PE读取`get_task`确认，再查组串和短窗历史。
2. 若清洗在10:45完成，第一段完整清洗后区间截至10:50；六个区间截至11:15。10:44完成时边界点可能是部分区间，仍以平台实际判定为准。
3. `list_anomalies`查看该incident对应anomaly；必要时分别查询open和closed。不要因为open列表为空就忽略目标是否一致。
4. main中，六串连续六点≥0.90，anomaly关闭，方可`update_incident(status="resolved",root_cause={cause:"soiling",evidence:[巡检ID,清洗ID]})`。
5. `log_step`记录恢复时间与证据。task completed、anomaly closed、incident resolved是三个不同状态。

**当前协调限制：**示例watch_events尚未路由`anomaly.recovery_progress`与恢复型`incident.updated`。运行时必须自行订阅这两种事件唤醒PE，或在等待恢复状态中按新telemetry.tick去重后重查；不能只等task.completed一次。PE的冲突响应不是要求再清洗，而是要求等待恢复证据。

## 3. partial：四串恢复，两串继续调查

触发、巡检、提议、审批、首次清洗步骤与main相同。

清洗后，PV07/09/10/12恢复，PV08/PV11仍约0.79/0.80。PE读取anomaly的recovered_targets、remaining_targets及短窗历史，核对实际设备。

1. 保留原事件，记录四串已恢复，不把六串整体标resolved。
2. `update_incident(status="investigating")`，记录仍未解决的两个target。
3. `handoff(to="ops",type="inspection_request",payload.targets=[PV08,PV11])`，要求调查顽固污垢或其他原因。
4. 不自动重复对六串全量清洗。若提出第二次任务，应有新证据和新审批；相同请求重试复用key，新任务会产生新费用。
5. 日报明确“已恢复4串、剩余2串待处理”，不能写全部正常。

当前接口支持保持开放和继续调查，没有预设第二次动作必定有效，也不自动修复剩余两串。

## 4. 微裂纹/单组件硬件异常支线

### 4.1 12/2 18:00发现

触发为`optimizer.daily_review`的findings非空。PE：

1. `get_optimizer_findings(plant_id="plant-a",day="2026-12-02")`读取已发布日检。
2. 记录device_id=INV-12.PV03.M14、day、功率比、温差、连续可比日、覆盖量。未来day会被拒绝。
3. `get_optimizers(string_id="INV-12.PV03")`可看当前逐板数据，但18:00的实时数据不一定可比；实时排行为空不能推翻日检。
4. `query_history(ids=["INV-12.PV03.M14"],metrics=["peer_ratio","temp_delta_c"],interval="1h",start_time=已知起点,end_time=当前或更早)`查高辐照时段；可用window筛选白天。对比日检统计，不用夜间低功率确认故障消失。
5. `create_incident(title=单板功率/温度异常,targets=["INV-12.PV03.M14"],trigger={kind:"daily_review",id:记录标识},idempotency_key=本回合目标稳定key)`。
6. `handoff(to="ops",type="inspection_request",payload.targets=["INV-12.PV03"],payload.note=组件与证据引用)`。

同一未解决目标次日日检再次出现时，复用原incident。当前没有按target自动去重所有create_incident请求，运行时应维护target→incident映射。

### 4.2 翌日上午巡检、开服务单

Ops评估预报与资源，使用`create_task(type="drone_inspection",targets=["INV-12.PV03"],asset_id="D-02",scheduled_for="2026-12-03T09:30:00+08:00",...)`。若当前时间已经晚于09:30，不可再提交过去时间，改用当前或未来可飞时间。

当前没有热成像mode参数，也没有保修目录查询。将展示描述为“硬件异常的模拟巡检/服务处理”，不声称已通过热成像确诊裂纹或确认免费保修。

完成巡检后，Ops创建服务单，例如：

```json
{"target":"INV-12.PV03.M14","incident_id":"INC-本次微裂纹事件","symptom":"组件功率持续落后且温差偏高，请处理硬件异常","evidence":["optimizer:INV-12.PV03.M14@2026-12-02","task:T-本次已完成巡检"],"idempotency_key":"demoA:module14:vendor:1"}
```

用`create_vendor_ticket`，保存ticket_id。引用必须是真实已发布证据：未来日检、未完成任务、不相关目标会被拒绝。warranty_decision与charge_rm未知，不能口头改成免费。

### 4.3 厂商回复和到场

`get_vendor_ticket(ticket_id)`检查状态。提前开出的匹配支线服务单，剧本为12/4 15:00回复、12/5 14:00到场；晚开单不会倒填过去。

- 收到`vendor_ticket.reply`后读取reply及visit_at，通知PE/Manager并更新事件时间线。
- status=needs_evidence时收集更强的真实证据。当前没有原单追加证据工具，需新建服务请求并记录旧单关系，不能假装旧单已经受理。
- status=technician_arrived后才推进厂商关联维修。到场不会自动隔离，也不会自动换板。

### 4.4 隔离与换板

1. Ops先确认厂商已到场，再调用`request_isolation(target="INV-12.PV03",incident_id=微裂纹事件,reason=维修,duration_minutes=120,idempotency_key=稳定key)`。
2. Manager `get_isolation`确认目标、预计影响和请求原因，再`decide_isolation(decision="approve")`。
3. 检查返回status=active、started_at、expires_at。按当前工作协议模拟维修约1小时。
4. 隔离时整串电流0、status=planned_outage，不当作新故障。用get_device_realtime读取这一状态。
5. 在隔离期限内调用`complete_module_replacement(isolation_id=本次隔离,module_id="INV-12.PV03.M14",evidence=真实组件硬件证据,idempotency_key=稳定key)`。

**重要边界：**当前完成条件为`now < expires_at`。14:00隔离60分钟后，15:00再提交会冲突。示例使用120分钟授权窗口、约60分钟实际维修，在15:00提交并提前结束隔离。120分钟不是强制停机两小时。

**当前顺序限制：**后端没有强制厂商已到场或最低维修耗时。运行时必须检查ticket.status并维护维修开始/预计完成时刻，不能批准隔离后立即提交完成来跳过剧情。此处是调用协议，尚不是完整后端状态机约束。

### 4.5 修复验收

完成记录不等于恢复确认。PE等待后续已完成数据区间，再调用：

1. `get_isolation`确认completed。
2. `get_optimizers(string_id="INV-12.PV03")`确认第14块恢复到同串水平、温差回落、comparable=true。
3. `get_device_realtime(device_id="INV-12.PV03")`确认恢复接入。
4. `query_history`取维修后的有效短窗，作为可见证据。
5. `update_incident(status="resolved",root_cause={cause:"module_hardware_fault",evidence:[巡检ID,日检引用,隔离ID]})`。

当前后端对维修结案的明确条件：原调查组件与实际更换组件都要有维修完成时间之后的新观测，观测距离当前模拟时间不超过300秒，comparable=true，peer_ratio在0.90—1.10之间，且abs(temp_delta_c)<3°C。若事件target声明整串，还会检查整串组件证据完整，不能有其他功率/温度联合异常。此处与积灰六区间恢复规则不同，不要混用。

后端要求原目标出现新鲜、可比、维修后的功率/温度恢复证据。换错健康板、仍在隔离、低辐照或缺数据时，不应自动结案。验证通过时关联服务工单关闭；再用get_vendor_ticket确认closed。

## 5. 备用 rain：等待降雨后重新评估

1. 正常调查、巡检，发现积灰。
2. Ops用get_weather_forecast看到11:00—13:00高降雨概率，将“等待雨后复核”交给Manager；由agent作出选择，不强制等待。
3. 若决定等雨，更新原事件状态/日志，运行时设置雨后复查待办。没有专用“wait_for_rain”工具，不用创建假清洗任务表示等待。
4. 雨后用get_inverter_strings或get_device_realtime+query_history复查六串，辐照不足时继续等待可比数据。
5. 此分支小雨不移除积灰，仍低时重新提出清洗与审批，沿用原incident。

用户排除了实测天气current/history接口，因此agent无法通过一个公开降雨量工具精确证明“已下2mm”。讲稿可由演示画面/操作员交代雨情；agent重点以雨后可比发电表现确认是否改善，不虚构已查询的实测雨量。

雨天巡检若queued，应保留原任务或由创建者/human经REST取消，再改计划。当前没有取消任务的MCP工具；不要再建一张相同任务，让两张在雨后一起起飞。

## 6. 备用 shading：巡检改变判断

1. PE从局部低比值提出假设，Ops巡检。
2. result.finding=shading时，更新hypotheses/root_cause；查询历史遮挡案例。
3. 不批准缺少积灰证据的清洗，或明确拒绝对应待审批任务。
4. handoff给Manager/human，记录广告牌遮挡及后续现场处理需要。
5. 此分支下午影子移开会使功率回升，不能把它记成清洗收益或永久移除遮挡。跨日/同一时段再验证。

当前没有“移走广告牌/修剪树木”的执行工具；此分支结局是正确诊断、避免无效清洗并升级，不伪造现场整改完成。

## 7. 备用 comm：NULL不是零发电

1. 接到通讯告警或发现INV-03缺数据，PE调用list_alarms、get_device_realtime(INV-03)、query_history确认NULL窗口。
2. 比较get_device_realtime(METER-01)、get_plant_status、其他逆变器，检查全站能量是否支持真实停机判断。
3. 记录“通讯/采集异常，发电状态未知”，不要将NULL补成0，不派积灰清洗。
4. 恢复后重新读取状态、data_age_s及可比时段数据，再更新事件。

当前没有重启采集器/修通讯的执行工具。演示中的通讯恢复是预生成窗口结束，不能记成agent执行重启的功劳。

## 8. 18:00日报

routine.daily唤醒Manager。Manager用get_plant_status、get_energy_report、get_incident、get_task、get_vendor_ticket、get_isolation及list_anomalies收集当前结果，再submit_report。

报告必须区分已解决、部分恢复、等待审批、等待可比数据、未执行的备用计划。调用示例：

```json
{"plant_id":"plant-a","date":"2026-12-05","content":"# 当日运维报告\n\n积灰事件已完成巡检与清洗，恢复证据见关联事件。剩余问题按实际分支记录。","incident_ids":["INC-积灰事件","INC-组件事件"],"idempotency_key":"demoA:report:2026-12-05"}
```

报告日期不得晚于模拟当前日期。前端通过list_reports或GET /api/v1/reports展示；report.submitted给human，避免再次唤醒Manager循环写报告。

## 9. 事件运行时协议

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

## 10. 3分钟演示的时钟安排

10:25告警至11:15恢复有50模拟分钟，4倍速仍需12.5真实分钟。操作员应暂停讲解/决策，在动作已经提交后快进等待段，到关键时刻再暂停。

建议节点：09:45开场→10:25触发→巡检完成→清洗审批→清洗完成→六点验证结束。不能跨过尚未处理的审批/交接，不能让高速时钟令审批或隔离先过期。模型不能操作/admin/clock；由human或演示程序控制。

## 11. 各场景通过条件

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
