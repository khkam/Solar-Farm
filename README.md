# Solar Farm

Virtual Solar Farm 黑客松项目：3D 电站演示、统一回放后端、REST / SSE / MCP 工具和可复现的模拟数据生成器。

首次阅读建议打开 [HTML 架构图](docs/architecture.html)，再查看 [前端与 AI Agent 接入手册](docs/前端与%20AI%20Agent%20API%20MCP%20接入手册.md) 和 [剧本调用流程](docs/剧本%20MCP%20调用流程.md)。GitHub 会显示 HTML 源码；下载或 clone 后在浏览器中打开 HTML。

## 目录

```text
Solar-Farm/
├── docs/                         # 团队文档、架构图、规格与验收资料
│   ├── README.md                 # 文档导航
│   ├── architecture.html         # 可交互架构图
│   ├── specs/                    # 原始规格归档，当前规则见接入手册
│   └── assets/                   # 文档图片
├── virtual-solar-farm/
│   ├── backend/                  # FastAPI：50 HTTP接口、35 MCP工具
│   ├── frontend-3d/              # 3D前端及展示场景
│   ├── mock-northbound/           # 北向模拟器；也是后端所需的本地依赖
│   ├── pitch-deck/               # 演示文稿HTML
│   └── docs/                     # 平台早期设计与验证记录
└── vsf-dummy-data/
    ├── gen/                      # 数据生成、审计、验收和物理检查
    ├── out-v3/                   # 本地解压/生成的正式数据，不提交Git
    └── AUDIT-V3.md                # 正式数据审计说明
```

保留 `backend` 与 `mock-northbound` 的相邻关系；后端会导入模拟器。不要单独复制后端目录后就启动。

## 获取数据

正式 out-v3 数据包通过 [dataset-v3 Release](https://github.com/khkam/Solar-Farm/releases/tag/dataset-v3) 的附件分发。下载 `vsf-out-v3.zip` 与 `SHA256SUMS.txt`，核对压缩包 SHA-256 后，在仓库根目录解压：

```powershell
Get-FileHash .\vsf-out-v3.zip -Algorithm SHA256
Expand-Archive -LiteralPath .\vsf-out-v3.zip -DestinationPath .
```

解压后应为 `vsf-dummy-data/out-v3/vsf_data.db` 和 `vsf_truth.db`。压缩包内另有单文件校验清单。`vsf_truth.db` 仅供受信任回放服务使用，不对前端或 agent 公开；公开接口必须遵守模拟时间及证据可见范围。

也可以在根目录自行生成（Python 3.12，所需 numpy/pandas 随后端依赖安装）：

```powershell
python vsf-dummy-data/gen/generate.py vsf-dummy-data/out-v3
python vsf-dummy-data/gen/validate.py vsf-dummy-data/out-v3/vsf_data.db
```

## 启动后端

需要 Python 3.12。下面命令从仓库根目录开始：

```powershell
cd virtual-solar-farm/backend
py -3.12 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -e '.[dev]'
Copy-Item .env.example .env
& .\.venv\Scripts\python.exe -m vsf_platform init

$env:VSF_DATA_DIR=(Resolve-Path '..\..\vsf-dummy-data\out-v3').Path
$env:VSF_DATABASE='var/team-main.sqlite'
$env:VSF_SCENARIO='main'
$env:VSF_CLOCK_START='2026-12-05T09:45:00+08:00'
$env:VSF_PAUSED='1'
& .\.venv\Scripts\python.exe -m vsf_platform serve
```

服务默认监听8001，`http://localhost:8001/health` 查看启动及回放状态，`/docs` 查看 REST 文档。首次加载可能需要数分钟。`init` 在本机生成独立角色凭证，不上传 `var/credentials.json` 或 `.env`。

Agent 连接 `/mcp/pe/`、`/mcp/ops/`、`/mcp/mgr/`，使用各自的 Bearer token。工具分别为27、24、27个，去重共35个。外部 agent runtime 负责消费 SSE、排队和跨角色执行，当前仓库中的连接示例不是完整多 agent 编排器。部署、局域网连接和检查点操作见 [后端说明](virtual-solar-farm/backend/README.md) 与 [回放及检查点](virtual-solar-farm/backend/DUMMY-V2.md)。

12/5 09:45 新业务库不会自动拥有已执行的维修前史；完整演示应恢复真实彩排生成的平台与 agent runtime 检查点。main / partial 使用各自的业务数据库。

## 构建前端与打开演示

```powershell
cd virtual-solar-farm/frontend-3d
npm ci
node build.mjs
```

打开生成的 `out/index.html`。额外展示场景的构建方法见 [子项目说明](virtual-solar-farm/README.md)。当前3D演示与平台实际接入状态、建议接线方式在架构图中分别标注，请勿将展示动画视为后端已执行的动作。

演示文稿：`virtual-solar-farm/pitch-deck/pitch-deck-en.html`。中文旧版保留作参考。

## 验证

```powershell
# 在 backend 目录
& .\.venv\Scripts\python.exe -m pytest -q

# 在仓库根目录
python vsf-dummy-data/gen/validate.py vsf-dummy-data/out-v3/vsf_data.db
python vsf-dummy-data/gen/audit_dataset.py vsf-dummy-data/out-v3
python vsf-dummy-data/gen/scan_physics.py vsf-dummy-data/out-v3
python docs/verify_architecture.py
```

旧数据副本与重复验证运行库已清理，正式源包仅保留out-v3；虚拟环境、缓存、凭证、当前运行状态和构建输出由 `.gitignore` 排除，不进入仓库。上传范围及本机归整说明见 [仓库交接说明](docs/REPOSITORY.md)。
