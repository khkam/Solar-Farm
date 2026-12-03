# 剧本接口补齐验证

## 交付结果

原23个工具扩展为35个，新增12个。PE27个、Ops24个、Manager27个；导出的tools.json、roles.json和35个实际成功调用示例已同步。连接检查示例已更新角色工具数量。

历史搜索、主动建事件、优化器日检和排行、模拟厂商工单、隔离申请/审批、模块替换、日报保存查询均接入REST/MCP同一业务层。现场资源读取out-v3真实field_assets；预报格式和事件路由同步。新增业务表及Scene动作纳入检查点/reset。

明确未新增用户排除的实测天气current/history、RGB/thermal模式选择、组件保修及厂商目录查询。厂商及维修为虚拟模拟服务，没有发送真实消息、操作实体设备、判定免费保修或调用付费模型。

## 回归结果

最终全量命令：`.venv/Scripts/python.exe -u -m pytest -q`。

结果：**108 passed，48.49秒，退出0**。3条警告来自现有SDK的streamable HTTP客户端弃用提示。包括真实本机HTTP/MCP发现、角色权限、幂等、未来证据拒绝、雨风禁飞、检查点、计划停机、原目标恢复验证及错误换板不能误结案。

`examples/demo_loop.py`原核心23工具闭环通过。`examples/export_story_examples.py`合并实际out-v3流程，35个工具都有成功调用示例，并使用现行schema重新校验参数。

## 实际数据流程

`examples/verify_story_extension.py --branch main`及`--branch partial`均退出0。使用out-v3真实观测，从11/20回看窗口开始发布；完整98天容量及数据检查沿用数据集审阅。

- 12/2日检证据可查询并用于主动建立微裂纹调查事件。
- 现场资源正确分配D-02和R-09，起飞条件通过当前观测检查。
- 已完成巡检及已发布优化器证据用于模拟提单；12/4 15:00回复、12/5 14:00到场，不倒填过去。
- 积灰main六串恢复；partial保留PV08/PV11，不能整体结案。
- 微裂纹串隔离期间电流0、planned_outage，未误开新故障。
- 15:00记录替换后，15:35组件功率比1.0、同伴温差0°C，恢复接入。
- Agent提交结案前检查原目标新鲜、可比的维修后证据；通过后模拟厂商单关闭。
- 18:00不重复报告已更换组件为当前未解决问题；日报可保存查询。
- 处理后逆变器、电表、储能及站内负荷平衡通过。

实际调用报告已归档为[main](../../docs/validation/story-extension/main-report.json)和[partial](../../docs/validation/story-extension/partial-report.json)，对应临时运行数据库已按用户要求清理。这些是确定性工具联调；外部agent真实自主运行、前端接线和跨进程会话恢复仍由团队集成。

## 启用

重启后端，再重连agent以刷新MCP工具发现缓存。数据包继续使用out-v3，新增业务表会自动建立，不需要重新生成源数据。不同数据版本的旧业务库/检查点仍不可混用。详情见STORY-TOOLS.md。
