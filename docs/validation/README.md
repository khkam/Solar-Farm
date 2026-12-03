# 验证资料与数据清理

2026-12-03 GitHub交接前重新验证：

- 后端：108 passed，3条上游SDK弃用警告，48.25秒。见[JUnit结果](backend-tests.xml)。HTTP/MCP集成测试需要正常本机回环网络；受限沙箱内首次执行停滞，切换正常本机执行后全量通过，未修改业务实现。
- 正式out-v3：生成器验收通过，61项[结构/数据检查](dataset-v3-audit.json)与14项[物理检查](dataset-v3-physics.json)全部通过。
- 架构HTML：50 HTTP接口、35工具及pe27/ops24/mgr27与源代码、导出契约一致。
- Release压缩包：约106.8MiB，ZIP完整性通过；[校验清单](dataset-v3-manifest.json)记录数据库及压缩包SHA-256。
- 已发布[dataset-v3 Release](https://github.com/khkam/Solar-Farm/releases/tag/dataset-v3)；两个附件的GitHub服务端SHA-256均与本机匹配，见[发布验证元数据](github-release.json)。
- 待上传文件检查排除了角色凭证、运行库、环境与缓存；已检查当前本机凭证值和常见密钥格式是否泄漏。

根据用户要求，旧out/out-v2及复现副本、重复验证运行数据库已清理，释放20.72GiB；正式源包仅保留out-v3。[清理记录](cleanup-summary.json)列明相对路径和大小。

原验证业务报告保存在以下目录，报告中的旧database路径只作当时运行来源记录，不表示数据库仍存在：

- [v2 main](verification-v2/main-report.json)、[v2 partial](verification-v2/partial-report.json)、[状态证据](verification-v2/state-evidence.json)。
- [v3 main](verification-v3/main-report.json)、[v3 partial](verification-v3/partial-report.json)。
- [完整剧本 main](story-extension/main-report.json)、[完整剧本 partial](story-extension/partial-report.json)。

这些是确定性工具与数据验证记录，不代表外部付费AI模型已自主跑通全部剧本。
