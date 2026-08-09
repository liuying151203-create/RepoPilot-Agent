# RepoPilot-Harness

面向代码仓库维护的软件工程 Agent 平台。

RepoPilot-Harness 基于 OpenHands Harness 构建，面向真实代码仓库中的分析、修改、测试与验证任务。项目重点解决 Coding Agent 在复杂仓库中常见的代码定位困难、上下文理解不足和自动修复可靠性低等问题，并通过 Repository Intelligence 增强 Agent 对仓库结构、代码语义和依赖关系的理解能力。

## 项目目标

RepoPilot-Harness 希望形成一条可观测、可验证的软件工程 Agent 闭环：

```text
用户任务
  → 仓库理解与上下文检索
  → Agent 任务规划
  → 工具调用与代码修改
  → Git Diff 影响分析
  → 测试与结果验证
  → 结果输出
```

主要建设内容：

- Agent Harness：负责任务规划、工具调用、状态管理、上下文压缩和结果验证。
- Repository Intelligence：对代码仓库进行索引、语义检索、符号检索和依赖关系分析。
- 多路代码检索：结合关键词、符号、向量和代码关系扩展定位关键模块。
- 变更影响分析：基于 Git Diff 和依赖关系推断潜在影响范围，辅助选择测试集合。
- 自动验证：支持文件修改、命令执行、测试运行和修复结果检查。
- Agent Evaluation Harness：评估真实代码任务的成功率、Token 消耗和工具调用次数等指标。

## 技术栈

- Python 3.13
- LLM Agent / OpenHands Harness
- RAG / Code Knowledge Graph / Vector Database
- Git / Docker
- FastAPI Agent Server
- uv

## 仓库结构

```text
RepoPilot-Harness/
├── openhands-sdk/            # Agent、LLM、会话、设置和工具抽象
├── openhands-tools/          # 终端、文件编辑、浏览器等内置工具
├── openhands-workspace/      # 本地及容器工作区实现
├── openhands-agent-server/   # Agent Server REST/WebSocket 服务
├── examples/                 # SDK 与远程服务使用示例
└── tests/                    # SDK、工具、工作区和服务端测试
```

当前 Agent Server 支持通过持久化设置选择已注册的 Agent 实现：

- `CodeActAgent`：完整的 OpenHands 软件工程 Agent。
- `MinimalAgent`：用于学习、调试和二次开发的简化 Agent。

前端保存 Agent 选项后，Agent Server 会从注册表解析并创建对应的 Agent 类。切换设置对新建会话生效，已经运行的会话不会在中途替换 Agent。

## 环境准备

### 必需环境

- Git
- Python 3.13
- [uv](https://docs.astral.sh/uv/)，版本不低于 `0.8.13`
- GNU Make（推荐；Windows 可以使用 Git Bash、WSL 或直接执行对应的 uv 命令）
- Node.js 20+（仅在联调 RepoPilot-App 前端时需要）
- Docker（仅在使用容器工作区时需要）

检查环境：

```powershell
git --version
python --version
uv --version
docker --version
```

### 安装依赖

推荐在仓库根目录执行：

```bash
make build
```

如果 Windows 环境没有 `make`，使用：

```powershell
uv sync --dev
uv run pre-commit install
```

依赖会安装到仓库根目录的 `.venv` 中。

## 配置本地运行环境

Agent Server 会把设置、LLM Profile、密钥和会话信息持久化到本地目录。开发时建议固定持久化目录和加密密钥，避免服务重启后重复配置 LLM。

PowerShell：

```powershell
$env:OH_PERSISTENCE_DIR="$env:USERPROFILE\.openhands"
$env:OH_SECRET_KEY="repo-pilot-local-dev-secret-change-me"
```

Bash：

```bash
export OH_PERSISTENCE_DIR="$HOME/.openhands"
export OH_SECRET_KEY="repo-pilot-local-dev-secret-change-me"
```

> `OH_SECRET_KEY` 用于加密持久化密钥。首次配置后请保持不变，否则之前保存的 LLM API Key 将无法解密。生产环境必须改用安全生成并妥善保管的密钥，不要使用上面的开发示例值。

如果此前通过 RepoPilot-App 的集成启动脚本保存过配置，可以在 PowerShell 中复用原密钥：

```powershell
$secretKeyPath = "$env:USERPROFILE\.openhands\agent-canvas\secret-key.txt"
if (Test-Path $secretKeyPath) {
    $env:OH_SECRET_KEY = (Get-Content $secretKeyPath -Raw).Trim()
}
```

## 启动 Agent Server

Linux、macOS 或 WSL 完成依赖安装后，可以在仓库根目录执行：

```bash
uv run agent-server --host 127.0.0.1 --port 8000 --reload
```

Windows 原生环境建议在仓库目录之外通过隔离的 `uvx` 环境启动。当前锁定的 `litellm 1.93.0` 没有 Windows wheel，在仓库内执行 `uv run` 会尝试使用 Rust 和 MSVC 从源码构建：

```powershell
cd D:\dev

uvx --reinstall `
  --from D:\dev\RepoPilot-Agent\openhands-agent-server `
  --with-editable D:\dev\RepoPilot-Agent\openhands-sdk `
  --with-editable D:\dev\RepoPilot-Agent\openhands-tools `
  --with-editable D:\dev\RepoPilot-Agent\openhands-workspace `
  agent-server --host 127.0.0.1 --port 8000 --reload
```

如果仓库不在 `D:\dev\RepoPilot-Agent`，请替换为实际绝对路径。首次运行需要创建隔离环境，后续启动会复用 uv 缓存。

服务启动后可访问：

- 服务信息：<http://127.0.0.1:8000/server_info>
- OpenAPI 文档：<http://127.0.0.1:8000/docs>

快速检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/server_info
```

## 配置 LLM

推荐通过 RepoPilot-App 前端配置 LLM：

1. 启动 Agent Server 和前端。
2. 打开前端的设置页面。
3. 创建或选择 LLM Profile。
4. 填写模型名称、API Base（如果需要）和 API Key。
5. 保存后新建会话进行测试。

配置会保存到 `OH_PERSISTENCE_DIR` 指定的目录中。只要继续使用相同的持久化目录和 `OH_SECRET_KEY`，后续单独重启 Agent Server 不需要重新配置。

运行独立 SDK 示例时，可以直接设置：

```powershell
$env:LLM_API_KEY="your-api-key"
uv run python examples/01_standalone_sdk/01_hello_world.py
```

## 前后端分离调试

本仓库是 Agent Harness 和 Agent Server。前端项目为同级目录下的 `RepoPilot-App`，建议分别启动，便于查看日志和调试。

终端一：启动后端。Windows 原生环境使用前述 `uvx` 命令；Linux、macOS 或 WSL 可以使用：

```bash
cd RepoPilot-Harness
export OH_PERSISTENCE_DIR="$HOME/.openhands"
export OH_SECRET_KEY="<与首次保存配置时相同的密钥>"
uv run agent-server --host 127.0.0.1 --port 8000 --reload
```

终端二：启动前端。

```powershell
cd ..\RepoPilot-App
npm install
npm run dev:frontend
```

确认前端 `.env` 指向本地 Agent Server：

```dotenv
VITE_BACKEND_HOST="127.0.0.1:8000"
VITE_BACKEND_BASE_URL="http://127.0.0.1:8000"
```

浏览器访问 <http://127.0.0.1:3001>。在“设置 → Agent”中选择 `OpenHands`，然后可以在 Agent 实现下拉框中切换 `CodeActAgent` 或 `MinimalAgent`。保存后请新建会话验证。

## 调试建议

- 使用 `--reload` 启动 Agent Server，Python 文件变更后服务会自动重载。
- 后端无法启动时，先访问 `/server_info`，再检查启动终端中的异常信息。
- 前端没有显示自定义 Agent 时，确认前端连接的是当前本地服务，而不是已发布的 Agent Server。
- Agent 切换没有生效时，确认设置已经保存，并使用新会话测试。
- LLM 配置丢失或无法解密时，检查 `OH_PERSISTENCE_DIR` 和 `OH_SECRET_KEY` 是否与首次保存时一致。
- 使用容器工作区前，确认 Docker Desktop 或 Docker Engine 已启动。

## 测试与代码检查

运行全部非压力测试：

```powershell
uv run pytest
```

只运行 SDK 或 Agent Server 测试：

```powershell
uv run pytest tests/sdk
uv run pytest tests/agent_server
```

运行代码检查：

```bash
make lint
```

检查单个改动文件：

```powershell
uv run pre-commit run --files path/to/changed_file.py
```

## 二次开发入口

- Agent 基类与执行逻辑：`openhands-sdk/openhands/sdk/agent/`
- Agent 注册表：`openhands-sdk/openhands/sdk/agent/registry.py`
- 简化 Agent：`openhands-sdk/openhands/sdk/agent/minimal_agent.py`
- Agent 设置与实例创建：`openhands-sdk/openhands/sdk/settings/`
- Agent Server 会话服务：`openhands-agent-server/openhands/agent_server/`
- 工具注册与实现：`openhands-sdk/openhands/sdk/tool/`、`openhands-tools/openhands/tools/`

新增 Agent 时，应继承 Agent 抽象、完成注册，并确保设置 schema 能导出对应选项。前端通过 schema 动态渲染选择器，不需要为每个 Agent 增加硬编码判断。

## License

本项目基于 OpenHands Software Agent SDK 进行二次开发，遵循仓库中的 [LICENSE](LICENSE)。
