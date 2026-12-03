# 仓库与数据交接

目标仓库：`khkam/Solar-Farm`，Public。正式数据通过 `dataset-v3` Release 的 `vsf-out-v3.zip` 分发，源码与文档保存在默认分支。

## 本机结构整理

保留运行目录及相对依赖，只将根目录原始资料归档：

| 原位置 | 新位置 |
|---|---|
| `Virtual Solar Farm — Dummy Data 生成规格 v1 (1).md` | `docs/specs/dummy-data-v1.md` |
| `Virtual Solar Farm — Platform REST API.md` | `docs/specs/platform-rest-api-v1.md` |
| `AI Agent 分工.jpeg` | `docs/assets/ai-agent-roles.jpeg` |

新增根目录 README、文档导航、Git忽略规则与文本换行规则。按用户要求仅保留正式out-v3数据包，清理旧版生成数据和重复验证运行库；小体积验收报告归入docs/validation。凭证、虚拟环境及仍使用的业务状态不做清理。

## 上传与排除范围

上传前端及资源、后端源码/测试/示例/工具schema、北向模拟器、生成器和验收脚本、规格、架构HTML、文档及验证资料。锁文件保留，依赖按说明重新安装。

以下不进Git：

- `.env`、`credentials.json`、密钥及机器配置；`.env.example`保留作模板。
- `.venv`、`node_modules`、Python缓存、构建输出及日志。
- 后端 `var/` 下的所有运行状态、验证数据库和检查点。
- 生成的 `.db` / `.sqlite`，及 `vsf-dummy-data/out*` 历史副本。
- 本机 `releases/` 打包产物；zip只通过Release分发。

正式Release仅打包当前 `out-v3` 的两个源数据库，不打包运行库或旧副本。zip保留 `vsf-dummy-data/out-v3/` 层级，解压到仓库根目录即可。SHA256SUMS列明压缩包校验值；zip中的DATASET-SHA256SUMS列明数据库校验值。

## 数据边界

源码与模拟数据可以公开。`vsf_truth.db`公开分发供研发复现，但在应用运行时仍属于受信任的私有情景输入：agent不能直接读取整个文件，前端与MCP也不能绕过平台访问未来观测或剧本真相。这里的“私有”指运行时信息边界，不是宣称该Release附件保密。

队友自行生成本机角色token、运行数据库和完整彩排检查点。不要复制他人的 `.env` 或把human凭证放入前端。
