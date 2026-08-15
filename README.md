# RepoPilot-Harness

> 面向代码仓库维护的软件工程 Agent 平台

RepoPilot-Harness 基于 OpenHands Harness 构建，通过可插拔的 Repository
Intelligence Layer 增强 Agent 对大型代码仓库结构、符号和依赖关系的理解，形成
“代码定位、修改、测试、影响分析”的软件工程闭环。

## 项目架构

```text
OpenHands Canvas（RepoPilot-App）
              │
       Agent Server / Harness
              │
     ┌────────┴─────────┐
     │                  │
Agent Runtime    Repository Intelligence
     │                  │
Basic / RepoPilot   Local Index
     │              Sourcebot Adapter
Tool Layer         Potpie Adapter
     │                  │
Workspace        Search / Code Graph
```

各层职责如下：

- **OpenHands Canvas**：提供会话、Agent Profile、仓库智能面板、文件、终端和
  Git Diff 交互。
- **Agent Server / Harness**：管理 Agent 生命周期、会话状态、工具调度、执行流程
  和持久化设置。
- **Agent Runtime**：支持标准 `CodeActAgent`、简化的 `MinimalAgent` 和增强的
  `RepoPilotAgent`，每个新会话固定使用创建时选定的实现。
- **Repository Intelligence**：独立完成索引、检索、依赖扩展和 Diff 影响分析，
  不直接修改代码。
- **Tool Layer**：Agent 只通过统一 Tool 使用仓库智能，不直接依赖 Sourcebot 或
  Potpie 的内部接口。
- **Evaluation Harness**：在同一任务集上对比 Agent 的成功率、测试通过率、
  Token、工具调用次数、耗时和成本。

## 核心能力

### 可替换 Agent

| Agent implementation | 用途 |
| --- | --- |
| `CodeActAgent` | OpenHands 标准 Coding Agent，适合作为基线 |
| `MinimalAgent` | 更短的单轮决策循环，用于验证自定义 Agent 接入链路 |
| `RepoPilotAgent` | 在复杂维护任务中优先获取仓库上下文，并在结束前分析 Diff 影响 |

Agent implementation 由持久化 Agent Profile 决定。切换 Profile 后只影响新建
会话，已存在会话继续使用创建时保存的 Agent。

### Repository Intelligence

索引必须由用户在前端主动开启和构建，不属于 Agent Tool。服务只保存文件路径、
符号和关系等理解数据，不复制源码正文。

默认索引目录：

```text
storage/project_index/<repository-hash>/
├── index.json       # 文件、Symbol 与依赖元数据
└── state.json       # Repository Intelligence 开关状态
```

支持三路数据源：

- **Local Index**：内置 AST/符号/导入关系索引，未安装外部服务也可运行。
- **Sourcebot Adapter**：负责全文代码搜索和精确代码定位，回答“代码在哪里”。
- **Potpie Adapter**：通过 CLI 获取任务相关 Context Graph，回答“代码之间有什么
  关系”。

Agent 可调用的 Intelligence Tools：

- `get_repository_context(task)`：组合文件、符号、依赖和测试上下文。
- `search_code(query)`：搜索代码文件和符号。
- `analyze_dependency(symbol_or_path)`：扩展依赖关系和潜在影响文件。
- `analyze_diff(diff)`：分析 Git Diff 的变更文件和影响范围。

## 源码目录

建议将相关仓库放在同一父目录：

```text
dev/
├── RepoPilot-Agent/       # 本仓库：SDK、Tools、Agent Server、Evaluation
├── RepoPilot-App/         # OpenHands Canvas 前端
├── sourcebot/             # 可选：代码搜索服务源码
└── potpie/                # 可选：代码图谱 CLI 源码
```

`software-agent-sdk` 如果是指向 `RepoPilot-Agent` 的 Junction，则两个路径对应同一
工作区，不是两份代码。开发和提交时建议统一使用 `RepoPilot-Agent` 路径。

## 环境要求

- WSL2（推荐 Ubuntu）
- WSL 内安装 Python 3.13、uv、Git
- Windows 安装 Node.js 20+、npm、Git
- 可选 Docker Desktop，用于 Sourcebot 或隔离工作区
- 一个 OpenAI 兼容或 OpenHands 支持的 LLM 凭据

统一开发模式为：**WSL 启动 Agent Server，Windows 启动 RepoPilot-App**。
Python 环境固定使用 `.venv-wsl`，不要让 Windows 和 WSL 共用 `.venv`。

## 首次配置

### 1. 后端依赖

在 WSL 中进入后端：

```bash
cd /mnt/d/dev/RepoPilot-Agent
export UV_PROJECT_ENVIRONMENT=.venv-wsl
uv sync --dev
```

也可以直接运行启动脚本；首次启动时脚本会自动创建环境并安装依赖。

### 2. 前端依赖

在 Windows PowerShell 中进入前端：

```powershell
cd D:\dev\RepoPilot-App
npm install
```

新建 `RepoPilot-App/.env`：

```dotenv
VITE_BACKEND_BASE_URL=http://127.0.0.1:8000
VITE_WORKING_DIR=/mnt/d/dev/your-project
VITE_DO_NOT_TRACK=1
```

`VITE_WORKING_DIR` 必须是 Agent Server 所在 WSL 能访问的路径。

## 统一启动

### 终端一：启动 Agent Server

```bash
cd /mnt/d/dev/RepoPilot-Agent
bash scripts/start-agent-server-wsl.sh
```

服务地址为 `http://127.0.0.1:8000`。脚本固定：

- 使用 `.venv-wsl`；
- 持久化 settings、LLM Profile 和会话；
- 首次生成并复用 `OH_SECRET_KEY`；
- 以 `--reload` 模式启动 Agent Server。

如 8000 已被占用，可在不影响已有服务的情况下指定端口：

```bash
OH_AGENT_SERVER_PORT=18000 bash scripts/start-agent-server-wsl.sh
```

可选 Repository Intelligence 环境变量：

```bash
export OH_REPOSITORY_INTELLIGENCE_DIR=/mnt/d/dev/repopilot-data/project_index
export OH_SOURCEBOT_URL=http://127.0.0.1:3000
export OH_SOURCEBOT_API_KEY=
export OH_POTPIE_COMMAND=potpie

bash scripts/start-agent-server-wsl.sh
```

### 终端二：启动前端

```powershell
cd D:\dev\RepoPilot-App
npm run dev:frontend
```

访问 `http://127.0.0.1:3001`。前后端分开启动后，LLM 设置仍保存在后端持久化目录，
正常情况下无需每次重新填写 API Key。

## 配置 Agent 与仓库智能

### 配置 LLM 和 Agent Profile

1. 打开前端 Settings。
2. 创建或编辑 LLM Profile，填写 Model、Base URL（如需要）和 API Key。
3. 编辑 Agent Profile，在 **Agent implementation** 中选择 `CodeActAgent`、
   `MinimalAgent` 或 `RepoPilotAgent`。
4. 保存 Profile 后新建会话。

### 构建仓库索引

1. 进入一个本地会话。
2. 打开右侧 **Repository Intelligence** 标签页。
3. 将开关切换为 ON。
4. 点击 **Build Index**；代码变化后点击 **Refresh Index**。
5. 输入维护任务并点击 **Retrieve Context**，检查相关文件和依赖关系。

开关关闭或索引未构建时，RepoPilot Tool 会明确返回不可用，不会由 Agent 隐式
构建索引。

## 可选外部服务

### Sourcebot

Sourcebot 从自己的 `config.json` 读取需要索引的 Git 仓库。进入 Sourcebot 源码目录：

```bash
cd /mnt/d/dev/sourcebot
docker compose up -d
```

确认 `http://127.0.0.1:3000/api/health` 可访问，然后为 Agent Server 设置：

```bash
export OH_SOURCEBOT_URL=http://127.0.0.1:3000
export OH_SOURCEBOT_API_KEY=<仅在 Sourcebot 开启鉴权时填写>
export OH_SOURCEBOT_WORKER_URL=http://127.0.0.1:3060
export OH_SOURCEBOT_CONFIG_PATH=/var/lib/repopilot/sourcebot/config.json
export OH_SOURCEBOT_REPOSITORY_MOUNT_ROOT=/repositories
```

本地仓库使用 RepoPilot 管理的只读索引快照。Sourcebot 容器需要将相同目录挂载为：

```yaml
ports:
  - "3000:3000"
  - "127.0.0.1:3060:3060"
volumes:
  - /var/lib/repopilot/sourcebot/repositories:/repositories:ro
  - /var/lib/repopilot/sourcebot:/repopilot-sourcebot:ro
environment:
  - CONFIG_PATH=/repopilot-sourcebot/config.json
```

`OH_REPOSITORY_INTELLIGENCE_DIR` 应设置为 `/var/lib/repopilot` 下用于持久化
Repository Intelligence 状态的目录。公开 GitHub 仓库由 Worker 注册；本地仓库由
RepoPilot 更新受控快照和独立配置，不会修改原仓库的 `origin`，也不会覆盖用户维护的
Sourcebot 配置。

Sourcebot Docker 的 Worker API 默认不暴露给宿主机。要启用公开 GitHub 仓库的一键
注册与主动 Refresh，需要在 Sourcebot Compose 中将 Worker 的 `3060` 端口绑定到
`127.0.0.1:3060`；若不暴露 Worker，已写入受控配置的本地快照仍会由 Sourcebot 的
文件监听自动同步。

### Potpie

在 WSL 中安装并初始化 CLI：

```bash
cd /mnt/d/dev/potpie
uv tool install --editable .
potpie setup
potpie status
```

RepoPilot 通过 `potpie --json resolve` 读取图谱上下文。若命令不在 PATH，可设置：

```bash
export OH_POTPIE_COMMAND=/path/to/potpie
export OH_POTPIE_URL=http://127.0.0.1:<potpie-daemon-port>
```

增强服务未配置时不会阻止基础仓库理解工作；前端只展示统一的能力档位和环境提示，
不会暴露或嵌入底层引擎页面。

## 验证当前 Agent

会话 ID 可从浏览器地址 `/conversations/<conversation-id>` 获取。不要用
`search?limit=1` 猜测当前会话；应直接查询对应 ID：

```powershell
$id = "<conversation-id>"
$conversation = Invoke-RestMethod "http://127.0.0.1:8000/api/conversations/$id"
$conversation.agent_implementation
```

选择 RepoPilot Profile 新建会话时，应返回：

```text
RepoPilotAgent
```

前端会话标题区域也会显示当前会话的 Agent implementation。

## Evaluation Harness

任务集使用 JSONL，每行包含仓库、任务和验证命令：

```json
{"task_id":"issue-1","repository":"../fixtures/project","prompt":"修复库存恢复问题","test_command":["pytest","-q"]}
```

在 WSL 中运行 Basic/RepoPilot 对比：

```bash
cd /mnt/d/dev/RepoPilot-Agent
export UV_PROJECT_ENVIRONMENT=.venv-wsl
export LLM_MODEL=gpt-5.5
export LLM_API_KEY=<your-key>

uv run python -m evaluation.main evaluation/tasks.example.jsonl \
  --agents CodeActAgent RepoPilotAgent \
  --providers local sourcebot potpie \
  --output evaluation/results/report.json
```

Harness 为每个 Agent 创建独立临时工作区，运行任务和测试，并同时生成 JSON 与
Markdown 报告。报告包含：

- 任务成功率与测试通过率；
- Prompt/Completion Token；
- 工具调用次数；
- 执行耗时与模型成本。

## 开发检查

后端（WSL）：

```bash
export UV_PROJECT_ENVIRONMENT=.venv-wsl
uv run pytest tests/agent_server/test_repository_intelligence.py
uv run pytest tests/tools/repository_intelligence
uv run pytest tests/evaluation
uv run pre-commit run --all-files
```

前端（Windows PowerShell）：

```powershell
npm run lint
npm test
npm run build
```

## 常见问题

### Windows 报 `.venv/lib64` 拒绝访问

这是 Windows `uv` 处理 WSL 创建的符号链接时产生的环境冲突。停止相关 Python
进程后移除旧的 `.venv`，以后只通过 `scripts/start-agent-server-wsl.sh` 使用
`.venv-wsl`。不要在 Windows 与 WSL 之间复用虚拟环境。

### 前端提示 Agent Server 超时

先访问 `http://127.0.0.1:8000/server_info`。如果不可用，检查 WSL 后端日志、端口
占用和 `.env` 中的 `VITE_BACKEND_BASE_URL`。

### 启动后 LLM API Key 消失

确认每次都使用同一启动脚本和 `OH_PERSISTENCE_DIR`。不要交替使用前端一体化启动器
临时后端与手动 WSL 后端，它们可能指向不同持久化目录。

## License

本项目基于 OpenHands Software Agent SDK，遵循仓库中的 [LICENSE](LICENSE)。
