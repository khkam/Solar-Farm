# Dummy Data v2 运行与复演

> 2026-12-03数据审阅更新：当前仅保留 `vsf-dummy-data/out-v3/`，旧数据副本已清理，详细修正与验证见该目录上级的AUDIT-V3.md。下列v2启动示例使用时替换为out-v3及全新业务数据库；检查点不能跨数据版本复用。现行启动命令见[根目录README](../../README.md)，verify_dummy_v2.py文件名保留，但默认源包已改为out-v3。

现行规则见项目根目录 docs/superpowers/specs/2026-12-02-dummy-data-v2.md。原始 out/ 保留，正式新包使用 vsf-dummy-data/out-v2/。

## 启动

在 backend/ PowerShell 中，先沿用 README 的安装与 init 步骤，再设置：

```powershell
$env:VSF_DATA_DIR='C:\Hackathon Virtual Solar Farm\vsf-dummy-data\out-v2'
$env:VSF_DATABASE='var/demo-v2-main.sqlite'
$env:VSF_SCENARIO='main'
$env:VSF_CLOCK_START='2026-12-05T09:45:00+08:00'
$env:VSF_PAUSED='1'
& .\.venv\Scripts\python.exe -m vsf_platform serve
```

新数据库首次启动会发布从9/1到当前时刻的全部观测，可能需数分钟并使用数GB本地空间。等待服务 ready 后再连接 agent。正常重启会继续已有运行状态。partial 使用独立数据库及 VSF_SCENARIO=partial，不在运行中切换分支。

REST/MCP 统一经过平台有效数据层。SQLite bundle 是服务内部只读输入；不向 agent 提供源文件路径或任意 SQL。公开数据截至模拟时钟，预报依据发布时间筛选，未来有效时间可以保留。已有 CSV 数据包仍支持。

## 审批与时间

RM50/串。Manager仅可批准单次≤RM300且30天预计收益≥费用的任务，其余转 human。上一个完整自然日每目标至少24个五分钟点提供天气/健康能量参考；若当前有六个相邻有效点，则用当前基线损失比例预测未来损失，避免把昨日较轻积灰当作今日损失。没有当前六点时退回昨日损失。返回历史窗口、覆盖量、方法、回本天数和假设。这是基于已观测数据的估计，不是读取未来实际发电量。收益不足、为零或证据缺失均不能让Manager越权。

组串采用全站有效同伴、日中位数、过去14天nearest-rank P90，至少3个有效日，每日≥2小时。六个相邻五分钟区间异常/恢复；数据标签为区间结束时间。10:45刚完成的清洗不会回填10:40–10:45；第一段完整清洗后区间截至10:50，六段恢复截至11:15。实际完成10:44时，10:45点只包含最后一分钟清洗效果。

设备 `/realtime` 增加 `baseline` 和 `delta`；`GET /api/v1/devices/{id}/baseline` 返回相同比较结果。全站期望使用POA/1000与历史PR，比较光伏AC而非净上网；储能按上一点SOC预测本区间并截断边界；电表近零归一化下限50kW。EMI晴空参照为本地太阳模型，功率反推值在限发/已知低串时不使用。优化器日检在18:00生成 `optimizer.daily_review`，首次启动可补建截至当前的传感器证据，不生成agent任务。

`GET /api/v1/plants/plant-a/history-records` 返回按当前时钟过滤的旧故障历史记录，标记historical。未来处理结果隐藏；该接口不生成微裂纹保修单或agent前史。

## 完整检查点

先真实彩排产生前史工单，暂停在12/5 09:45，停止服务和外部agents，再保存：

```powershell
& .\.venv\Scripts\python.exe -m vsf_platform checkpoint --checkpoint-dir var/checkpoints/main-0945
& .\.venv\Scripts\python.exe -m vsf_platform restore --checkpoint-dir var/checkpoints/main-0945 --yes
```

保存包含平台所有表、事件序号、幂等结果、任务、审批、动作、已发布观测和时钟。恢复拒绝活跃服务、不同数据源、损坏快照或不认识的数据库。操作不会修改原始数据包及凭证。

外部agent运行时不在此仓库内。它需导出不含凭证的JSON：`{runtime_id,source_identity,sim_now,state}`，与平台数据源及时间匹配。保存时可加 `--runtime runtime.json --require-runtime`，恢复时可加 `--require-runtime`。恢复平台后，须由agent端导入快照中的runtime.json，包含队列、会话和SSE游标，再恢复播放。平台返回 external_runtime_restored=false，不会声称已恢复外部agent。

## 验证与3分钟演示

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
& .\.venv\Scripts\python.exe examples/verify_dummy_v2.py --branch main
& .\.venv\Scripts\python.exe examples/verify_dummy_v2.py --branch partial
```

联调脚本实际读取out-v2新包，覆盖触发、巡检、审批、清洗和恢复，报告在var/verification-v2；它使用确定的工具调用，不代表付费模型已经自主完成彩排。

Pitch建议：前30秒交代微裂纹前史及当前状态；随后展示10:25积灰告警与巡检证据；展示RM300/30天收益审批；快进清洗及六点验证；最后解释partial保留异常，不重复派单。无人机、清洗和换板是虚拟服务。下午换板、真实图片素材、外部agent前史工单及跨进程恢复须由团队联调，不能用预造agent推理冒充。
