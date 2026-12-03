# Virtual Solar Farm — 预生成数据包

> **当前版本 v3：** 全量扫描修正后的SQLite位于 `out-v3/`。修正项目、扫描范围和使用方式见 [AUDIT-V3.md](AUDIT-V3.md)。旧out/out-v2及复现副本已按用户要求清理，以下旧路径仅作历史交接；新演示选择out-v3并使用新的平台业务数据库。数据下载及现行命令见[根目录README](../README.md)。

> **v2 更新：** 新包位于 `out-v2/`，旧 `out/` 保留。现行基线为全站有效同伴→日中位数（至少24个五分钟有效点）→前14个完整自然日nearest-rank P90，至少3个有效日。触发/恢复必须连续六个相邻区间，缺点或不可比即中断。SOC限制12%–98%，功率在区间内截断，时间标签表示已完成区间。最新生成器验收见 `validation-v2.txt`；平台接入和完整复演见 `../virtual-solar-farm/backend/DUMMY-V2.md`。底部旧版PASS仅为历史记录。

按《Dummy Data 生成规格 v1》（rev 28）生成，覆盖 2026-09-01 00:00 至 2026-12-07 23:55（MYT，+08:00），5 分钟粒度，随机种子 `20261205`。

```
out/vsf_data.db     平台 + 北向 mock 可读（只读 v_* 视图）
out/vsf_truth.db    只给回放服务 / 操作员控制台。平台、agent、MCP 都不能读
gen/generate.py     生成器（python3 gen/generate.py out/，约 35 秒）
gen/validate.py     验收检查（规格 §12），结果见 validation.txt
gen/overlay.py      覆盖层参考实现（规格 §10 / §10A），给回放服务用
```

## 快速开始

```python
import sqlite3
c = sqlite3.connect('out/vsf_data.db')
c.execute("SELECT * FROM clock").fetchall()          # sim_now = 2026-12-05T09:45:00+08:00
c.execute("SELECT ts, active_power, pv7_i FROM v_inverter_5min WHERE dev='INV-09' ORDER BY ts DESC LIMIT 5").fetchall()
```

- **只读 `v_*` 视图。** 每个视图都已经套上 `ts <= clock.sim_now`，并按 `clock.variant` 选分支行。
- **回放服务推进时钟：** 每秒更新 `clock.sim_now`，同时更新 `vsf_truth.db.clock`。每跨过一个 5 分钟边界，发一次 SSE `data.tick`。
- **切换分支时两边一起改：** `vsf_truth.db.active_branch.branch` 和 `vsf_data.db.clock.variant` 要写成同一个值。

## 表与行数

| 表 | 行数 | 说明 |
|---|---|---|
| inverter_5min | 34 万 | 12 台 × 28,224 个时间点，pv1..pv18 的 _u/_i |
| optimizer_5min | 247 万 | 只有 INV-12 的 396 个；11/20 前 15 分钟一笔，之后 5 分钟；夜间（POA ≤ 5）不出数 |
| emi / meter / ess / acd / weather_obs | 各 2.8 万 | |
| weather_forecast | 5.6 万 | 每小时发布未来 24 小时 |
| alarms | 7 | |
| assets | 5,000+ | 逆变器、组串、4,752 块组件、INV-12 的 396 个优化器、EMI、电表、储能 |
| vendors / field_assets | 5 / 3 | |
| hist_incidents / tasks / tickets / approvals | 7 / 8 / 1 / 5 | 9–11 月旧故障，`source='historical'` |
| device_baseline | 0 | 由平台运行时计算，不预生成 |

分支变体：`branch` 列默认 `main`，另外只有 12/5 有变体行。视图用 `clock.variant` 选取：变体行存在就用变体行，否则用 main。

| 分支 | 12/5 变体内容 |
|---|---|
| rain | 11:20–12:30 小雨约 2 mm；08:00 起发布预报：11:00–13:00 降雨概率 80% |
| shading | INV-09 PV07–12 在 14:30–15:30 回升到约 98%（广告牌影子移开） |
| comm | INV-03 在 11:20–11:55 全部为 NULL |
| main / ess_bait / partial | 不需要观测变体，差别只在 truth 的分支配置 |

## 与规格不同或规格没写死的地方（请队友注意）

1. **组串参考值。** 规格写的是「参考约 850 V / 10 A」，这和 22 × 580 W 的组串对不上。改为 STC 下 Vmp 905 V、Imp 14.1 A，再乘 0.88 的系统损耗（线损、失配、IAM、老化）。12/5 的实际数值如下：

   | 时刻 | 健康串 | 目标串 | 电压 |
   |---|---|---|---|
   | 10:00 | 6.35 A | 5.1 A | 约 830 V |
   | 10:30 | 7.05 A | 5.65 A | 约 830 V |
   | 11:00 清洗后（覆盖层） | — | 约 8.0 A（健康串 7.9 A） | — |

   规格 §6「10 A → 8 A，6 串 40.8 → 51 kW」只是示意，不要写死在代码或讲稿里。
2. **辐照偏低。** 为了对上 §5 的日电量目标，晴天中午 POA 约 700–750 W/m²（马来西亚常见的雾霾天水平），全站从不触顶 185 kW。
3. **INV-11 过温降额。** 规格写 140 kW，但同侣中午只有约 130 kW，限到 140 看不出来，所以改成 100 kW。温度约 80 °C，同侣约 48 °C，温差约 +30 °C。
4. **逆变器夜间状态** 写 `inverter_state = 2`（待机、无辐照）；512 = 并网，513 = 电网限发。
5. **时钟放在两个库里。** `vsf_data.db` 也有一张 `clock` 表，因为视图要用到 `sim_now` 和 `variant`。MCP 工具不能返回 `clock.variant`。
6. **优化器每日体检的定义**（给日常体检用）：
   - 只算 POA ≥ 500 W/m² 的点；当天至少有 24 个这样的点，才算「可比日」。
   - 当天模块功率比的中位数 < 0.8，并且温差中位数 > 10 °C，算命中。
   - 连续 2 个可比日命中就报。
   - 12/1 是阴天，不算可比日。所以 11/30 + 12/2 才是第一次「连续 2 天」。
7. **partial 分支的 `cleaning_effect`** 表示「积灰损失被清掉的比例」：PV08、PV11 为 0，其余为 1。

## 验收（validate.py）

11 项全部 PASS（详见 validation.txt）：
- 能量平衡误差最大 0.006%。
- day_cap 和 5 分钟加总一致。
- 7 天上网量和目标的偏差都在 ±0.7% 以内。
- 组串规则第一次对 INV-09 触发正好是 12/5 10:25。
- 9/1–12/4 只对旧故障触发：INV-05、INV-03、INV-11。INV-11 过温降额也会触发，这是旧故障本身的表现。
- 12/4 的 baseline_ratio 最低 0.858，不会提前触发；12/5 中位数 0.800。
- 优化器体检第一次发现 PV03-14 是 12/2。
- 两段 NULL 窗口正确。
- rain 分支正确。
- 下雨时辐照都偏低。
- 同一种子重跑两次，所有表的哈希相同。

## 覆盖层（overlay.py）

`interventions` 表写在 truth 库里，读取时再套上，不改观测表。`python3 gen/overlay.py out` 会跑一遍示例，结果是：

- **清洗：** INV-09 PV07 的电流从 6.43 A 回到 8.04 A，健康串是 7.93 A。
- **跑偏动作：** 给没有积灰的 PV03 安排清洗，返回 `off_script = 1`，数据不变。
- **14:30 隔离：** PV03 电流为 0。
- **15:00 换板之后：** 第 14 块板的功率和温度回到同串中位数（270 W，49.6 °C）。换板前（13:00）是 216 W，73 °C。

**重置演示：** 清空 interventions，再把两个库的 `clock` 都拨回 12/5 09:45。
