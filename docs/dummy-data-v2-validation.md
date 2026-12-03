# Dummy Data v2 交付验证（2026-12-03 MYT）

## 生成器验收

运行 backend/.venv/Scripts/python.exe vsf-dummy-data/gen/validate.py vsf-dummy-data/out-v2/vsf_data.db：退出0，所有非INFO检查PASS。完整本次输出：virtual-solar-farm/backend/var/v2-generator.log。

- INV-09首次触发12/5 10:25；12/4最低比值0.858，没有提前触发。
- 优化器PV03-14首次两个可比日命中为12/2。
- main六串恢复、partial两串不恢复；结束标签、无回填、逆变器/电表累计电量均通过。
- SOC严格12%–98%；通信NULL窗口与天气检查通过。
- gen/test_v2.py：5项测试通过。

同一种子重新生成到out-v2-repro-check，两个数据库字节SHA256与out-v2完全相同：

| 文件 | SHA256 |
|---|---|
| vsf_data.db | 19AC859F33AC352215639AEE34ED2CA167E53998E6B82FB6990F1D36C13EA7BE |
| vsf_truth.db | B133660908B21A570F944271E30FF76F75EFE291A7795DFA0E31FD285AFE4390 |

## 后端实际数据联调

最终冻结代码全量回归：`backend/.venv/Scripts/python.exe -u -m pytest -q`，**77 passed，36.66秒**，退出0。3条警告均为SDK使用旧streamable HTTP客户端的弃用提示；HTTP/MCP真实本机回环调用已测试。

examples/verify_dummy_v2.py实际读取out-v2，main和partial两个分支退出0。首次完整发布保留全部98天数据，main约320秒、partial约324秒；每分支发布数据库约4.2GB。此后同一数据库直接续跑。

报告已归档至[docs/validation/verification-v2](validation/verification-v2/main-report.json)；对应大型验证数据库已在2026-12-03按用户要求清理。

- 两分支均在10:25触发六串积灰，巡检返回soiling。
- RM300清洗的30天预计收益RM382.05，预计23.56天回本，Manager可批准。依据为10:30之前已发布六点的当前损失比例与12/4已观测天气健康能量；没有未来观测。
- main在11:15六串通过连续六点恢复；11:20比值为0.99–1.01，事件可结案。
- partial在11:15确认四串恢复；PV08/PV11为0.79/0.80，记录remaining_targets两串，整体继续开放并拒绝结案。
- 后端日检证据首次发现时间为12/2 18:00，目标INV-12.PV03.M14。它是传感器规则证据，没有编造agent工单或推理。
- 清洗后逆变器、电表、储能及站内负荷功率平衡通过。

联调曾真实暴露昨日轻度损失估计不足RM300的情况。已改为可审计的当前损失/历史天气预测，保持费用与审批门槛不变。此前失败的验证数据库保留了这次审批记录，随后成功路径使用新任务；没有改写失败证据。

## 检查点与边界

检查点回归覆盖任务、审批、事件序号、幂等记录的整体还原，拒绝活跃服务、未知数据库、不同数据源和无效外部状态。操作方法见backend/DUMMY-V2.md。

外部agent程序、真实模型决策、微裂纹前史保修单及agent状态导入尚需团队彩排；本仓库没有外部agent运行时，不能宣称跨进程完整复演已验证。下午换板、其他备用分支未扩大实现范围。main/partial脚本是确定性工具联调。

长时间异常若耗尽14天窗口内至少3个有效日，会返回未知基线，不伪造恢复判断。以上为v2阶段记录；当前仅保留out-v3源包，旧out/out-v2及重复副本已清理，最新验证见[归档索引](validation/README.md)。
