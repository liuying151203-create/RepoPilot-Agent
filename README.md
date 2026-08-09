# RepoPilot-Harness

> 面向代码仓库维护的软件工程 Agent 平台

RepoPilot-Harness 面向复杂代码仓库中的分析、修改、测试和验证任务。项目基于 OpenHands Harness 构建，通过 Repository Intelligence 提升大模型 Coding Agent 对仓库结构、代码语义和依赖关系的理解能力，降低无效探索，并形成可验证的自动化修复闭环。

## 项目背景

大模型 Coding Agent 在大型仓库中通常面临三个问题：关键代码定位成本高、任务上下文不完整，以及自动修改后的验证不充分。RepoPilot-Harness 围绕这些问题，提供面向软件工程任务的 Agent 运行与评估基础设施。

项目将自然语言任务转换为仓库理解、任务规划、工具执行、代码变更和测试验证的连续流程，使 Agent 的执行过程可观测、可追踪、可复现。

## 核心能力

- **Agent Harness**：提供任务规划、工具调用、状态管理、上下文压缩和结果验证能力，支持代码检索、文件修改与测试执行。
- **Repository Intelligence**：通过代码索引、语义检索、符号检索和依赖关系分析，为任务生成相关上下文。
- **多路代码检索**：结合关键词、符号、向量检索和代码关系扩展，从自然语言任务定位关键模块。
- **变更影响分析**：基于 Git Diff 与依赖关系推断潜在影响范围，辅助选择验证策略和测试集合。
- **Agent Evaluation Harness**：基于真实代码任务评估成功率、Token 消耗、工具调用次数和验证结果等指标。

## 运行流程

```text
用户任务
  → 仓库理解与上下文检索
  → Agent 任务规划
  → 工具调用与代码修改
  → Git Diff 影响分析
  → 测试与结果验证
  → 结果输出
```

## 技术栈

- Python 3.13、uv
- LLM Agent、OpenHands Harness、FastAPI
- RAG、Code Knowledge Graph、Vector Database
- Git、Docker
- React 前端（RepoPilot-App）

## 目录结构

```text
RepoPilot-Harness/
├── openhands-sdk/            # Agent、LLM、会话与设置模型
├── openhands-tools/          # 终端、文件编辑、浏览器等工具
├── openhands-workspace/      # 本地和容器工作区
├── openhands-agent-server/   # Agent Server 服务端
├── scripts/                  # 开发与维护脚本
├── examples/                 # 使用示例
└── tests/                    # 测试代码
```

## 开发环境

推荐统一采用以下开发模式：**WSL 运行 Agent Server，Windows 运行 RepoPilot-App 前端**。该方式避免 Windows 原生 Python 依赖编译问题，并使前后端日志相互独立。

需要安装：

- WSL2（Ubuntu 或其他常用 Linux 发行版）
- Python 3.13 与 [uv](https://docs.astral.sh/uv/)（安装在 WSL 中）
- Node.js 20+ 与 npm（安装在 Windows 中）
- Git
- Docker Desktop（仅在使用容器工作区时需要）

## 统一启动教程

### 1. 启动 Agent Server

在 WSL 终端进入仓库目录并执行：

```bash
cd /mnt/<drive>/path/to/RepoPilot-Harness
bash scripts/start-agent-server-wsl.sh
```

脚本会自动完成以下工作：

- 使用 `.venv-wsl` 作为 WSL 专用虚拟环境，不与 Windows 环境混用。
- 将设置、LLM Profile 和会话数据持久化在当前 Windows 用户目录下的 `.openhands` 中。
- 首次运行时生成并保存开发用加密密钥；后续启动始终复用同一密钥。
- 启动本地服务：`http://127.0.0.1:8000`。

首次启动会安装依赖，耗时通常较长；完成后，后续启动只需重复同一条命令。

### 2. 启动前端

在 Windows PowerShell 中进入前端仓库：

```powershell
cd <RepoPilot-App 路径>
npm install
npm run dev:frontend
```

前端默认访问 `http://127.0.0.1:3001`。确认前端 `.env` 中的后端地址为：

```dotenv
VITE_BACKEND_HOST="127.0.0.1:8000"
VITE_BACKEND_BASE_URL="http://127.0.0.1:8000"
```

### 3. 配置 LLM 与 Agent

打开前端设置页面：

1. 创建或选择 LLM Profile，填写模型名称、API Base（如需要）和 API Key。
2. 在“Agent”设置中选择 OpenHands Agent 类型。
3. 在 Agent 实现下拉框中选择 `CodeActAgent` 或 `MinimalAgent`。
4. 保存配置后，新建会话进行测试。

LLM 配置会被持久化。只要通过同一个 WSL 启动脚本运行后端，无需重复配置 API Key。

## 验证服务状态

在 Windows PowerShell 中执行：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/server_info

$settings = Invoke-RestMethod http://127.0.0.1:8000/api/settings
$settings.llm_api_key_is_set
```

第二条命令返回 `True` 表示当前后端已读取已保存的 LLM 密钥。

验证自定义 Agent 是否实际生效：新建会话后执行：

```powershell
$conversation = (
    Invoke-RestMethod "http://127.0.0.1:8000/api/conversations/search?limit=1"
).items[0]

$conversation.agent.kind
```

选择 `MinimalAgent` 时，输出应为：

```text
MinimalAgent
```

## 测试与检查

在 WSL 中执行：

```bash
cd /mnt/<drive>/path/to/RepoPilot-Harness
export UV_PROJECT_ENVIRONMENT=.venv-wsl

uv run pytest tests/agent_server
uv run pytest tests/sdk
make lint
```

## License

本项目基于 OpenHands Software Agent SDK 进行二次开发，遵循仓库中的 [LICENSE](LICENSE)。
