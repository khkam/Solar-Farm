# 剧本 API 与 MCP 补齐

当前共35个MCP工具：PE27个、Ops24个、Manager27个。REST与MCP复用Platform.call的权限、校验、幂等和业务实现。源数据包继续使用out-v3。

## 新增工具及路由

以下REST路径以`/api/v1`开头，具体参数见agent-tools/tools.json或服务OpenAPI。

| MCP工具 | REST | 角色 |
|---|---|---|
| search_history | GET /history/search | 三角色 |
| get_optimizer_findings | GET /plants/{plant_id}/optimizers/findings | 三角色 |
| rank_optimizers | GET /plants/{plant_id}/optimizers/ranking | 三角色 |
| create_incident | POST /incidents | 三角色 |
| create_vendor_ticket | POST /vendor-tickets | Ops |
| get_vendor_ticket | GET /vendor-tickets/{ticket_id} | 三角色 |
| request_isolation | POST /isolations | Ops |
| decide_isolation | POST /isolations/{isolation_id}/decision | Manager |
| get_isolation | GET /isolations/{isolation_id} | 三角色 |
| complete_module_replacement | POST /isolations/{isolation_id}/replacement | Ops |
| submit_report | POST /reports | Manager |
| list_reports | GET /reports | 三角色 |

human作为操作员可调用，凭证不交给agent。GET /approvals/{approval_id}供事件接收方确认真实审批权限。已有get_optimizers、get_weather_forecast、list_assets读取权限补齐至三角色。创建记录的工具支持稳定idempotency_key；REST也支持Idempotency-Key。同key换参数返回冲突。

## 优化器证据

get_optimizers读取指定串内逐块组件的功率、电压电流、温度、peer_ratio、temp_delta_c及comparable，用于找出整串数据难以发现的单板异常。它不执行控制，也不能单独确诊裂纹。

rank_optimizers只返回当前高辐照可比数据。get_optimizer_findings读取已发布的日检，支持日期和分页；历史证据保留，已更换组件不再出现在当前未解决findings中。

## 现场资源及预报

SQLite包读取field_assets中的D-01、D-02、R-09；不再虚构R-01至R-12。电池、忙闲和位置为明确标记的持久化模拟状态。无人机实际启动时检查当前已观测的雨、风、阵风及新鲜度：雨天、风或阵风>8m/s、未知或失效数据会令任务保持queued并返回waiting_reason。后续时钟推进可重试。CSV若没有当前降雨观测，不能静默当作可飞；私有适配器可提供source.field_weather_at(at)。没有新增实测天气查询API。

预报字段统一为time、issued_at、rain_probability（0–1）、cloud_cover（0–1）、wind_speed_m_s、rain_mm、irradiance_forecast_w_m2。未知为null，只选当前已发布版本。

## 厂商与维修流程

1. PE从日检建立调查事件；Ops使用真实已完成巡检或已发布优化器记录开模拟服务工单。
2. 证据引用支持`task:T-0001`、直接任务ID、`anomaly:ANO-0001`、`optimizer:INV-12.PV03.M14@2026-12-02`。未完成、未来、无关证据被拒绝。
3. 普通回复至少提单4小时后。提前提交的微裂纹请求沿用12/4 15:00回复、12/5 14:00到场；晚提单不会倒填过去。证据不足进入needs_evidence，获得更强证据后可发起新的服务请求。
4. 到场不会自动停机。Ops申请整串隔离，Manager/human决定；拒绝不产生动作。
5. 隔离期间电流归零并标planned_outage，不参加故障比较；逆变器、电表和累计电量共同变化。
6. 模块替换只能在有效隔离期间执行，并提供模块硬件证据。健康板被换不能消除另一块板的异常。
7. 恢复接入后必须出现新鲜、可比的原目标功率与温度恢复证据，agent才可结案，关联厂商工单随之关闭。低辐照或数据未知时等待；human保留明确人工处置权限。

这些是虚拟服务，不发送真实外部消息、不控制实体设备。warranty_decision及charge_rm保持未知，不自动宣称免费保修成立。

## 事件与报告

- optimizer.daily_review有发现时唤醒PE，空日检不额外唤醒。
- approval.requested按approver_role发给Manager/human；旧事件查询审批详情，未知权限交human。
- vendor_ticket.reply、vendor_ticket.visit、vendor_ticket.closed通知负责人及Ops/PE。
- isolation.requested发给Manager；决定、过期和维修完成通知负责人及Ops/PE。
- task.waiting通知Ops；report.submitted通知human，避免Manager因自己交日报被循环唤醒。
- 五分钟遥测事件继续叫telemetry.tick；不另发重复的data.tick。

submit_report保存agent撰写的Markdown、关联事件、日期和data_cutoff，拒绝未来日期。list_reports按当前时钟读取并支持日期范围及分页。定时器只唤醒agent，不编造日报。

## 验证与复演

vendor_tickets、isolations、reports及全部Scene动作纳入完整检查点/reset。外部agent会话和队列仍需运行时导出恢复。

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe -m vsf_platform export-contracts
& .\.venv\Scripts\python.exe examples/verify_story_extension.py --branch main
& .\.venv\Scripts\python.exe examples/verify_story_extension.py --branch partial
```

verify_story_extension使用out-v3真实观测及从11/20开始的明确回看窗口，验证日检→开单→预约→隔离换板→恢复验证→日报，同时覆盖积灰main/partial。它是确定性工具联调，不调用付费模型。完整98天容量与源数据验收沿用此前检查。

明确排除：实测天气current/history接口、RGB/thermal模式选择、组件保修及厂商目录查询。
