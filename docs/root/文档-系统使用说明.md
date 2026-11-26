# 年轮：完整系统使用说明

> **文档名称**：《完整系统使用说明》
> **生成时间**：2026-11-23
> **数据来源声明**：本文所有安装步骤、命令、参数、配置项、工具名与调用示例，均来自对本项目真实脚本、配置、源码与实现记录的逐字读取；每个关键操作后以 `（来源：<文件路径>）` 标注依据。Windows 侧 `.ps1` 脚本由 Linux 沙箱静态编写，**未在 Windows 实机运行**，相关处已如实标注。
> **一句话定位**：年轮（工程标识 `neuro-brain`）是一个把 Hindsight / lore / MemOS / lore-kb / Obsidian 五套记忆引擎封装为单一中枢（Neuro-Orchestrator）的长期记忆系统，Codex 只挂载一个 MCP 入口即可获得去重、门控、分层、衰减、融合后的记忆能力，无 LLM Key 亦可以降级模式完整运行。

---

## 目录

- [0. 系统定位与架构速览](#0-系统定位与架构速览)
- [1. 快速开始（Linux / Windows 两条路径）](#1-快速开始linux--windows-两条路径)
- [2. 环境部署](#2-环境部署)
- [3. 接入 Codex（重点·完整可操作）](#3-接入-codex重点完整可操作)
- [4. MCP 工具使用手册（7 基础 + 4 守护）](#4-mcp-工具使用手册7-基础--4-守护)
- [5. 典型使用场景](#5-典型使用场景)
- [6. 配置调优](#6-配置调优)
- [7. 验证与自检](#7-验证与自检)
- [8. 运维与排障](#8-运维与排障)
- [9. 升级与备份](#9-升级与备份)
- [10. 安全边界与注意事项](#10-安全边界与注意事项)
- [附录 A. 文档中如实标注的不一致与可疑点](#附录-a-文档中如实标注的不一致与可疑点)

---

## 0. 系统定位与架构速览

### 0.1 它解决什么

- **功能重叠**：五套记忆工具按大脑分区严格分工，一条记忆按类型只投给需要的少数引擎，绝不广播。（来源：`README.md`）
- **噪音污染**：六道防线——写入门控 → 语义去重 → 分层路由 → 冲突消解（supersede 审计链）→ 陈旧衰减 → RRF 检索融合。（来源：`README.md`）
- **lore / lore-kb 硬冲突**：两者命令名与包名完全相同，通过 Docker 容器 / 独立 venv 物理隔离，永不共存于同一 Python 环境。（来源：`README.md`）

### 0.2 唯一入口与工具总数

- 默认挂载**守护入口** `orchestrator.mcp_server_guardian`，暴露 **7 基础工具 + 4 守护工具 = 11 工具**；若只要 7 基础工具，改用 `orchestrator.mcp_server`。（来源：`config/codex-config.generated.toml`、`orchestrator/guardian/guardian_runtime.py`）
- 7 基础工具：`neuro_remember` / `neuro_recall` / `neuro_correct` / `neuro_status` / `neuro_submit_output` / `neuro_get_guidance` / `neuro_ingest`。（来源：`orchestrator/mcp_server.py`）
- 4 守护工具：`neuro_guard_status` / `neuro_guard_incidents` / `neuro_guard_action` / `neuro_guard_config`。（来源：`orchestrator/guardian/guardian_tools.py`）

### 0.3 降级模式（无 LLM Key 是正常状态）

- 三个引擎开关 `NEURO_ENABLE_HINDSIGHT` / `NEURO_ENABLE_LORE` / `NEURO_ENABLE_MOS` 默认 `"0"`；三者皆为 0 时 `Config.degraded()` 返回 True，系统为本地降级模式。（来源：`orchestrator/config.py`、`config/codex-config.generated.toml`）
- 门控、去重、衰减、融合、永久存储、Obsidian 投影全部不依赖 LLM；守护系统亦只做机械规则判定（`diagnosis_mode=mechanical_rules_only`、`llm_assisted=false`）。（来源：`README.md`、`orchestrator/guardian/guardian_tools.py`）
- 降级时外部引擎不可达属预期，验证脚本不会把它误报为失败。（来源：`demo/verify_full.py`）

---

## 1. 快速开始（Linux / Windows 两条路径）

### 1.1 Linux（一键安装）

```bash
cd /workspace/neuro-brain
bash setup.sh                 # 本地核心（无 Key，约 10 秒）
.venv/bin/python demo/demo.py # 看降噪闭环演示
```
（来源：`README.md`）

`setup.sh` 实际做了 6 件事（来源：`setup.sh`）：

1. `python3 -m venv "$VENV"` 建隔离虚拟环境，`pip install -q --upgrade pip`，`pip install -q mcp`（MCP SDK，注释说明失败不阻断核心）。
2. `"$VENV/bin/pip" install -q -e "$ROOT"` 把编排器装为可编辑包。
3. 生成 CLI 启动器 `$VENV/bin/neuro`，内容为 `exec "$VENV/bin/python" -m orchestrator.cli "$@"`。
4. 用 `sed` 把 `config/codex-config.toml` 中占位符 `/absolute/path/to/neuro-brain` 替换为项目根，生成 `config/codex-config.generated.toml`。
5. `"$VENV/bin/neuro" status` 初始化记忆库并打印状态。
6. 仅当带 `--with-engines` 参数时：`cd "$ROOT/docker"` → `cp -n .env.example .env` → `docker compose --profile hindsight up -d hindsight`，并打印 `Hindsight API: http://localhost:8888  UI: http://localhost:9999`。

> 注意：`setup.sh --with-engines` 走的是 `docker/docker-compose.yml` 的 `hindsight` profile（官方镜像 + `LLM_PROVIDER=openai-codex` 默认），与下文第 2.2 节「6 容器满血编排 `docker-compose.full.yml`」是**两条不同部署路径**。（来源：`setup.sh`、`docker/docker-compose.yml`、`docker/docker-compose.full.yml`）

### 1.2 Linux 常用 CLI

```bash
.venv/bin/neuro remember "内容"       # 写（自动门控+去重+分层）
.venv/bin/neuro recall "查询"         # 读（融合+衰减+去噪）
.venv/bin/neuro correct <id> "新内容" # 纠错（保留审计链）
.venv/bin/neuro maintain              # 衰减归档
.venv/bin/neuro snapshot              # 投影到 Obsidian
.venv/bin/neuro status                # 状态
```
（来源：`README.md`）

CLI 还支持 `neuro schedule`（单步维护：归档+日志清理+投递重放）与 `neuro outbox`（单步重放失败投递队列）；`neuro correct` 的 reason 在 CLI 内固定为 `"CLI 修正"`。（来源：`orchestrator/cli.py`）

### 1.3 Windows（从源码包恢复到自检）

前置条件（来源：`WINDOWS-快速开始.md`）：

| 项 | 版本/要求 | 确认命令 |
|---|---|---|
| Python | 3.11（3.10+ 亦可） | `py -3.11 --version` |
| Docker Desktop | 已启动、能跑 Linux 容器 | 任务栏图标为 Running |
| codex CLI | 可选（挂载项需要） | `powershell -c "irm https://chatgpt.com/codex/install.ps1 \| iex"` |
| PowerShell | 5.1（系统自带即可） | `$PSVersionTable.PSVersion` |

恢复源码 + 建环境（来源：`WINDOWS-快速开始.md`）：

```powershell
Expand-Archive -Path .\neuro-brain-windows-ready-20261123-234605.zip -DestinationPath C:\neuro-brain
cd C:\neuro-brain
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install mcp
cd docker
docker compose -f docker-compose.full.yml up -d
cd ..
Get-FileHash .\neuro-brain-windows-ready-20261123-234605.zip -Algorithm SHA256
# 包内文档自身也在包里，故不写死 SHA；以交付消息中给出的 SHA256 为准
```

挂载 codex 与跑自检见第 3 章与第 7 章。若 `py` 命令不存在，用 `python --version` 确认后把 `py -3.11` 换成对应可执行名。（来源：`WINDOWS-快速开始.md`）

---

## 2. 环境部署

### 2.1 Python + venv + MCP SDK

- 项目 `requires-python = ">=3.10"`，包名为 `neuro-orchestrator`，CLI 入口 `neuro = "orchestrator.cli:main"`。（来源：`pyproject.toml`）
- 备份包故意排除 `.venv/`（69 MB），恢复时必须重建：Windows 用 `py -3.11 -m venv .venv` + `.\.venv\Scripts\python.exe -m pip install mcp`；Linux 用 `python3.11 -m venv .venv` + `source .venv/bin/activate && pip install mcp`。（来源：`备份清单与恢复说明.md`）
- 可选安装编排器以生成 `neuro` 命令：`.\.venv\Scripts\python.exe -m pip install -e .`（Windows）/ `pip install -e .`（Linux）。（来源：`备份清单与恢复说明.md`）

### 2.2 六容器满血编排（已真实验证通过）

启动命令（来源：`docker/docker-compose.full.yml`、`WINDOWS-快速开始.md`）：

```bash
docker compose -f docker/docker-compose.full.yml up -d
```

6 个容器、3 个宿主映射端口（来源：`docker/docker-compose.full.yml`）：

| 服务 | 容器名 | 镜像 | 宿主端口 | 健康探测 |
|---|---|---|---|---|
| hindsight | `neuro-hindsight` | `neuro-hindsight-full:latest`（自构建 ONNX 镜像，LLM=none） | 8888（API）、9999（UI） | 无显式 healthcheck |
| lore-db | `neuro-lore-db` | `pgvector/pgvector:pg16` | 无 | `pg_isready -U lore -d lore` |
| lore | `neuro-lore` | `lore-ready:latest` | 8765 | `urllib.request.urlopen('http://localhost:8765/health')` |
| mos-neo4j | `neuro-mos-neo4j` | `neo4j:5.26-community` | 无 | `cypher-shell ... 'RETURN 1'` |
| mos-qdrant | `neuro-mos-qdrant` | `qdrant/qdrant:latest` | 无 | 镜像无 curl/wget/python，无法探测 |
| mos | `neuro-mos` | `neuro-mos-full:latest` | 8001 | `urllib.request.urlopen('http://localhost:8001/docs')` |

- 网络 `neuro-net` 由 compose 自动创建；4 个命名卷 `hindsight-data` / `lore-db-data` / `mos-neo4j-data` / `mos-qdrant-data`。（来源：`docker/docker-compose.full.yml`）
- 前置：三个自构建镜像 `neuro-hindsight-full` / `lore-ready` / `neuro-mos-full` 已在本地，其余镜像 compose 自动拉取。（来源：`docker/docker-compose.full.yml`）
- 密钥模板：`cp docker/.env.full.example docker/.env.full`，可调 `LORE_API_KEY`、`LORE_DB_PASSWORD`、`NEO4J_PASSWORD`；换真实 LLM Key 时填 `HINDSIGHT_API_LLM_PROVIDER`、`OPENAI_API_KEY`。（来源：`docker/.env.full.example`）
- 满血投递实测：hindsight 200 / lore 201 / mos 200。（来源：`FINAL8-满血验证漏洞修复交付报告.md`）

### 2.3 健康检查与就绪探测

HTTP 端点（来源：`demo/verify_full.py`、`docker/docker-compose.full.yml`）：

- hindsight：`http://localhost:8888/health`
- lore：`http://localhost:8765/health`
- mos：`http://localhost:8001/health`

就绪探测脚本 `docker/neuro-readiness.sh` 做 3 项检查并输出结构化 JSON（来源：`docker/neuro-readiness.sh`）：

```bash
bash docker/neuro-readiness.sh
```

1. Python 可导入：`"$PY" -c "import orchestrator.mcp_server"`，`PY` 默认 `$ROOT/.venv/bin/python`。
2. DB 路径可写：`NEURO_PROBE_DB` 注入优先，否则用 `mktemp -u /tmp/neuro-ready-XXXXXX.db`，绝不触碰生产库。
3. 容器清单健康：用 `DOCKER_BIN`（默认 `docker`）跑 `docker compose -f "$ROOT/docker/docker-compose.yml" ps --status=running`；docker 不可用标 `skipped`，不判失败。

> 注意：就绪脚本默认指向 `docker-compose.yml`（其所有服务都在 profile 下），而满血验证用的是 `docker-compose.full.yml`；若只启动了 full 编排，该脚本第 3 项可能报 `no running containers`。可用 `COMPOSE_FILE` 相关的运维场景自行核对。（来源：`docker/neuro-readiness.sh`、`docker/docker-compose.yml`）

日志路径由 `NEURO_READINESS_LOG` 注入，空则仅 stdout；`readiness_overall` 中 `0=healthy,1=needs_attention`。（来源：`docker/neuro-readiness.sh`）

### 2.4 引擎增量启用

无 Key 时保持三开关为 `"0"`；拿到 Key / 起好引擎后改为 `"1"` 并补地址即可增量启用（来源：`config/codex-config.generated.toml`）：

```toml
# NEURO_ENABLE_HINDSIGHT = "1"
# HINDSIGHT_URL = "http://localhost:8888"
# HINDSIGHT_API_LLM_PROVIDER = "openai-codex"   # 复用 ChatGPT 订阅，免单独 Key
```

引擎地址默认值来自环境变量：`HINDSIGHT_URL=http://localhost:8888`、`LORE_API_URL=http://localhost:8765`、`MOS_API_URL=http://localhost:8001`。（来源：`orchestrator/config.py`）

---

## 3. 接入 Codex（重点·完整可操作）

### 3.1 为什么必须用模块启动 + PYTHONPATH

原配置直接以脚本方式执行 `.py`：

```toml
command = "python3"
args = ["/workspace/neuro-brain/orchestrator/mcp_server.py"]
```

会失败：

```
ImportError: attempted relative import with no known parent package
```

根因：`orchestrator/mcp_server.py` 第 23 行使用 `from .brain import NeuroBrain`；守护入口 `orchestrator/mcp_server_guardian.py` 第 16-17 行使用 `from . import mcp_server` / `from .guardian import guardian_runtime`。以文件路径直接启动时 `__package__` 为空，相对导入无父包可依。（来源：`04-test/codex挂载-实现记录.md`）

**修复**：模块方式启动 + 注入 PYTHONPATH，并把 command 指向 venv 内 python（保证 MCP SDK 依赖可见）。不依赖 `cwd` 字段——codex 启动子进程时工作目录不可控，PYTHONPATH 是已实测可行的方案（`codex mcp list` 中 Cwd 显示为 `-` 仍可解析）。（来源：`04-test/codex挂载-实现记录.md`）

正确启动方式（来源：`04-test/codex挂载-实现记录.md`）：

```bash
cd /workspace/neuro-brain
PYTHONPATH=/workspace/neuro-brain .venv/bin/python -m orchestrator.mcp_server_guardian
```

等价配置写法（来源：`config/codex-config.generated.toml`）：

```toml
[mcp_servers.neuro-brain]
command = "/workspace/neuro-brain/.venv/bin/python"
args = ["-m", "orchestrator.mcp_server_guardian"]

[mcp_servers.neuro-brain.env]
PYTHONPATH = "/workspace/neuro-brain"
NEURO_DB_PATH = "/workspace/neuro-brain/data/memory.db"
NEURO_VAULT_PATH = "/workspace/neuro-brain/obsidian-vault"
NEURO_ENABLE_HINDSIGHT = "0"
NEURO_ENABLE_LORE = "0"
NEURO_ENABLE_MOS = "0"
```

### 3.2 三平台配置模板差异与单引号路径坑

| 维度 | Linux 源模板 | Linux 生成版 | Windows 版 |
|---|---|---|---|
| 文件 | `config/codex-config.toml` | `config/codex-config.generated.toml` | `config/codex-config.windows.toml` |
| 路径写法 | 占位符 `/absolute/path/to/neuro-brain` | 真实路径 `/workspace/neuro-brain` | 占位符 `<NEURO_BRAIN_ROOT>`（示例 `C:\neuro-brain`） |
| 解释器 | `<根>/.venv/bin/python` | `/workspace/neuro-brain/.venv/bin/python` | `<根>\.venv\Scripts\python.exe` |
| venv 目录 | `bin/` | `bin/` | `Scripts/` |
| 配置/指令路径 | `~/.codex/config.toml`、`~/.codex/AGENTS.md` | 同左 | `%USERPROFILE%\.codex\config.toml`、`%USERPROFILE%\.codex\AGENTS.md` |
| 路径分隔符 | 正斜杠 `/` | 正斜杠 `/` | 反斜杠 `\` |
| TOML 字符串 | 双引号即可 | 双引号即可 | **必须单引号字面量** |

（来源：`config/codex-config.toml`、`config/codex-config.generated.toml`、`config/codex-config.windows.toml`、`04-test/codex挂载-Windows实现记录.md`）

**Windows 单引号路径坑**：TOML 双引号字符串会把 `\` 当转义符，`C:\Users` 里的 `\U`、`\n` 等会触发"无效转义"解析错误；单引号字面字符串中 `\` 就是普通字符，路径原样保留，最稳。（来源：`config/codex-config.windows.toml`）

```toml
command = 'C:\neuro-brain\.venv\Scripts\python.exe'  ✅
command = "C:\neuro-brain\.venv\Scripts\python.exe"  ❌ 可能解析失败
```

### 3.3 Linux 挂载：`demo/mount_to_codex.sh`

```bash
bash /workspace/neuro-brain/demo/mount_to_codex.sh
# 可选：隔离 CODEX_HOME
CODEX_HOME=/path/to/custom/codex bash /workspace/neuro-brain/demo/mount_to_codex.sh
```
（来源：`demo/mount_to_codex.sh`）

脚本行为（来源：`demo/mount_to_codex.sh`、`04-test/codex挂载-实现记录.md`）：

1. 探测 codex CLI（缺失则提示 `npm install -g @openai/codex@0.171.0`）、守护入口、venv python、配置源、项目 AGENTS.md。
2. 用 venv python + `tomllib` 读 `config/codex-config.generated.toml`，生成规范 TOML 段，行级定位并替换 `[mcp_servers.neuro-brain]` 及其所有子段；无同名段则插入；内容无变化则跳过写入（幂等）。
3. `~/.codex/config.toml` 变更前后备份为 `.bak.<时间戳>`；支持 `CODEX_HOME` 覆盖。
4. `~/.codex/AGENTS.md`：不存在则复制；已存在且相同则跳过；已存在且不同则备份并提示手动合并，不自动覆盖。
5. 末尾打印验证指引。

实测证据（来源：`04-test/codex挂载-实现记录.md`）：守护入口握手返回 `protocolVersion 2024-11-05`、`serverInfo.name=neuro-brain`；stderr 打印 `[guardian] {"installed": true, ..., "tools_added": [...4个...], ...}`；隔离 `CODEX_HOME` 下 `codex mcp list` 显示 `neuro-brain` 为 `enabled`、6 个 env 变量全部识别；预置 filesystem + 旧 neuro-brain + other 三段时，首跑后 servers 三段且 neuro 段计数=1，二次运行输出"配置已是最新，无需写入"。

### 3.4 Windows 挂载：`demo/mount_to_codex.ps1`

前置：Python 3.11 建 venv 并装 mcp、Docker Desktop 跑 6 容器、codex CLI（Windows 原生，二选一）（来源：`04-test/codex挂载-Windows实现记录.md`）：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
npm install -g @openai/codex
```

挂载命令（来源：`demo/mount_to_codex.ps1`、`04-test/codex挂载-Windows实现记录.md`）：

```powershell
# 默认（推荐）：codex 原生命令，项目根自动取脚本上级目录
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1

# 非标准目录：显式指定项目根
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1 -ProjectRoot 'D:\work\neuro-brain'

# 备选：不依赖 codex mcp add，直接改 %USERPROFILE%\.codex\config.toml（行级合并）
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1 -UseTomlEdit
```

默认分支实际执行的 codex 命令（数组 splatting 传参，`--` 之后不被 PowerShell 吞掉）（来源：`04-test/codex挂载-Windows实现记录.md`、`demo/mount_to_codex.ps1`）：

```
codex mcp add neuro-brain --env PYTHONPATH="<root>" --env NEURO_DB_PATH="<root>\data\memory.db" --env NEURO_VAULT_PATH="<root>\obsidian-vault" --env NEURO_ENABLE_HINDSIGHT=0 --env NEURO_ENABLE_LORE=0 --env NEURO_ENABLE_MOS=0 -- "<root>\.venv\Scripts\python.exe" -m orchestrator.mcp_server_guardian
```

幂等处理：挂载前先 `codex mcp remove neuro-brain`（不存在报错则忽略）。（来源：`04-test/codex挂载-Windows实现记录.md`）

`-UseTomlEdit` 分支：读 `config/codex-config.windows.toml` → `.Replace()` 替换占位符 → 行级定位并替换 `[mcp_servers.neuro-brain]` 及其 env 子段 → 保留其它 server → 变更前后备份 `.bak.<时间戳>` → UTF-8 无 BOM 写入。**该分支不依赖 python**，适合 venv 尚未建好或 codex 版本对 `--env` / `--` 后 `-m` 参数解析报错的场景。（来源：`04-test/codex挂载-Windows实现记录.md`、`demo/mount_to_codex.ps1`）

AGENTS.md 处理：脚本对已存在且不同的全局指令只备份 + 警告，不自动覆盖，需人工合并。（来源：`demo/mount_to_codex.ps1`）

### 3.5 挂载验证（三平台通用）

```bash
# A. codex 原生确认（不进交互）
CODEX_HOME=${CODEX_HOME:-$HOME/.codex} codex mcp list   # neuro-brain 状态应为 enabled

# B. 交互确认
codex            # 启动后输入 /mcp，查看 neuro-brain 的 11 个工具
                 # 7 基础：neuro_remember/recall/correct/status/submit_output/get_guidance/ingest
                 # 4 守护：neuro_guard_status/incidents/action/config

# C. 端到端调用
codex exec "先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？"

# D. 直接握手烟测（脱离 codex 也能验证入口）
cd /workspace/neuro-brain && PYTHONPATH=/workspace/neuro-brain .venv/bin/python -m orchestrator.mcp_server_guardian
```
（来源：`04-test/codex挂载-实现记录.md`）

Windows 验证（来源：`04-test/codex挂载-Windows实现记录.md`）：

```powershell
codex mcp list
# 启动 codex，输入 /mcp，确认 11 个工具
codex exec "先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？"
cd '<root>'; $env:PYTHONPATH='<root>'; & '<root>\.venv\Scripts\python.exe' -m orchestrator.mcp_server_guardian
```

### 3.6 两个入口二选一

默认挂载守护入口（`orchestrator.mcp_server_guardian`，11 工具，依据历史裁决"激进全开、守护系统挂载"）。若只要基础 7 工具（不暴露 `neuro_guard_*`），把 args 改为 `["-m", "orchestrator.mcp_server"]`（Windows 为 `['-m', 'orchestrator.mcp_server']`），其余 command / env 不变；**两个入口不可同名并存**。（来源：`config/codex-config.generated.toml`、`04-test/codex挂载-实现记录.md`）

---

## 4. MCP 工具使用手册（7 基础 + 4 守护）

> 本章入参 schema 全部逐字来自 `orchestrator/mcp_server.py`（7 工具）与 `orchestrator/guardian/guardian_runtime.py`（4 守护工具）；handler 行为来自 `orchestrator/guardian/guardian_tools.py`。调用示例为通过 Codex 的自然语言调用与等价的 tool-call 参数（参数名严格照 schema）。

### 4.1 `neuro_remember` — 写入一条记忆

- **用途**：写入统一大脑，自动执行质量门控、语义去重、分类与分层路由；同一事实只存一次，噪音内容自动拦截。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`content`（string，必填）、`mem_type`（string，可选：`fact/decision/preference/skill/entity/temporal/summary/feedback`）、`importance`（number，可选，0-2，默认 1.0）。
- **调用示例**（Codex）：`请用 neuro_remember 记住：用户决定采用 PostgreSQL 作为主数据库，因为它支持 JSONB 字段，mem_type=fact。`
- **等价参数**：`{"content": "用户决定采用 PostgreSQL 作为主数据库，因为它支持 JSONB 字段", "mem_type": "fact", "importance": 1.0}`
- **返回要点**：`stored`=已存入；`duplicate`=语义重复，已合并到原记忆；`rejected`=噪音，已拦截。（来源：`AGENTS.md`）
- **注意**：写入前必须先 `neuro_recall` 查重；已存在且正确不要重复写，已存在但过时用 `neuro_correct`。（来源：`AGENTS.md`）

### 4.2 `neuro_recall` — 检索记忆

- **用途**：多源召回经 RRF 融合、时间衰减与低分过滤后返回，避免多工具结果冲突与陈旧记忆污染。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`query`（string，必填）、`top_k`（integer，可选，默认 12）。
- **调用示例**：`先用 neuro_recall 查询"用户用什么做会话存储"。`
- **等价参数**：`{"query": "用户用什么做会话存储", "top_k": 12}`
- **返回要点**：命中列表，每项含 `content`、`type`、`score`、`layers` 等。（来源：`demo/verify_full.py`、`demo/demo.py`）
- **注意**：出口有 token 预算闸门（默认 1800），会按预算裁剪；`top_k<=0` 返回空列表（V6 修复）。（来源：`orchestrator/mcp_server.py`、`orchestrator/config.py`、`FINAL8-满血验证漏洞修复交付报告.md`）

### 4.3 `neuro_correct` — 用新事实修正旧记忆

- **用途**：旧记忆标记为 superseded 并保留审计链，绝不物理删除。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`old_id`（integer，必填）、`new_content`（string，必填）、`reason`（string，可选）。
- **调用示例**：`请用 neuro_correct 把 id=3 的记忆改为"用户决定改用 Memcached 作为会话存储"，原因"性能基准更新"。`
- **等价参数**：`{"old_id": 3, "new_content": "用户决定改用 Memcached 作为会话存储（替代 Redis）", "reason": "性能基准更新"}`
- **返回要点**：`__dict__` 含 `status` 等字段。（来源：`orchestrator/mcp_server.py`）
- **注意**：`old_id` 不存在时返回 `status=not_found`（V7 修复），不会静默成功。（来源：`FINAL8-满血验证漏洞修复交付报告.md`）

### 4.4 `neuro_status` — 查看大脑状态

- **用途**：引擎启用情况、记忆统计、是否降级模式。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：无（`{"type": "object", "properties": {}}`）。
- **调用示例**：`用 neuro_status 看一下大脑当前状态。`
- **返回要点**：`degraded_mode`、`engines`（含 hindsight/lore/lore_kb/mos/obsidian）、`db_path`，以及 `store.stats()` 提供的 `total`、`by_status`、`by_type`。（来源：`orchestrator/brain.py`、`orchestrator/store.py`）
- **注意**：它是守护系统的 `loop_exempt` 工具之一，不计入循环检测。（来源：`config/guardian.yaml`）

### 4.5 `neuro_submit_output` — 回写 Codex 自己的完整输出

- **用途**：先落项目库+提炼摘要，再经总大脑默认审核；处理不了/高危类目升级人终审；返回三向同步回执（storage/summary/review）。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`content`（string，必填）、`project`（string，可选，缺省走 default）、`mem_type`（string，可选：`process_log/code_artifact/fact/decision/conclusion/commitment`）、`submit_to_curated`（boolean，可选，true 触发人审 PROMOTE）、`task_ref`（string，可选，作为 judge 上下文与幂等键组成）。
- **调用示例**：`请用 neuro_submit_output 回写我这次的完整交付，project=api-microsaas-chrome，mem_type=decision，task_ref=原始任务文本。`
- **等价参数**：`{"content": "……完整输出……", "project": "api-microsaas-chrome", "mem_type": "decision", "submit_to_curated": false, "task_ref": "原始任务文本"}`
- **返回要点**：三向回执 `storage/summary/review`。（来源：`orchestrator/mcp_server.py`）
- **注意**：只用于"你自己产出的交付物/结论/提交记录"；用户主动提供的资料请用 `neuro_ingest`，不要混用。（来源：`AGENTS.md`）

### 4.6 `neuro_get_guidance` — 按需拉取决策支撑（无推送）

- **用途**：内部调总大脑 `cycle_a_with_projects` 返回项目/环境记忆支撑，Codex 执行中可随时按需拉取。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`task`（string，必填）。
- **调用示例**：`请用 neuro_get_guidance 拉取当前任务"设计缓存方案"的决策支撑。`
- **等价参数**：`{"task": "设计缓存方案"}`
- **注意**：是"正向拉取"，系统不主动推送；用户不问则不打断。（来源：`AGENTS.md`）

### 4.7 `neuro_ingest` — 用户主动提供的资料入库

- **用途**：确定性保守拆条为"一条一事实"后逐条走既有写入链（QualityGate 门控 + Deduper 去重 + 分类分层 + 落通用记忆库），并按 `project` 落项目库（source 标注 user 来源，免 judge/不进待审队列），provenance 持久化到独立表；不回传全文。（来源：`orchestrator/mcp_server.py`）
- **入参 schema**：`items`（array of string，可选，与 content 二选一，同时给以 items 优先）、`content`（string，可选）、`mem_type`（string，可选）、`importance`（number，可选）、`project`（string，可选）、`source`（string，可选，默认 user）、`max_items`（integer，可选，默认 200，硬上限 500）。`required: []`，运行期校验：items 与 content 至少其一，二者皆空返回 error。（来源：`orchestrator/mcp_server.py`）
- **调用示例**：`用户提供了以下资料，请用 neuro_ingest 入库（拆成一条一事实的 items），project=api-microsaas-chrome：["用户偏好函数式编程", "用户决定采用 Redis 作为会话存储"]`
- **等价参数**：`{"items": ["用户偏好函数式编程", "用户决定采用 Redis 作为会话存储"], "project": "api-microsaas-chrome", "mem_type": "fact", "source": "user", "max_items": 200}`
- **返回要点**：`stored/duplicate/rejected` 计数 + 三向回执（`project_sync`/`summary`/`review`）+ provenance 结果；`review` 段显示 `ACCEPTED_DIRECT / user_authoritative`（免审）。（来源：`orchestrator/mcp_server.py`、`AGENTS.md`）
- **注意**：不传 `project` 时只进通用库，回执提示"未落项目库"，应询问项目 slug 后重跑；全局精选层永不自动进，仍须人审；`max_items=600` 会被硬截断到 500 并如实计数 `truncated`。（来源：`AGENTS.md`、`demo/verify_user_ingest_adversarial.py`、`orchestrator/user_ingest.py`）

### 4.8 `neuro_guard_status` — 守护系统健康总览（只读）

- **用途**：健康等级 / 探测器覆盖 / 信号快照 / 线程状态。（来源：`orchestrator/guardian/guardian_runtime.py`）
- **入参 schema**：`detail`（boolean，可选，是否附带最近 incident，默认 false）、`since`（number，可选）。
- **调用示例**：`用户问"系统有没有问题"，先用 neuro_guard_status 看总览。`
- **等价参数**：`{"detail": true}`
- **返回要点**：`health`、`install`、`observer_degraded`、`detector_coverage`、`threads`、`diagnosis_mode=mechanical_rules_only`、`llm_assisted=false`、`signals`、`incidents`、`config_version`；`detail=true` 时附 `recent_incidents`（最近 3 条）。（来源：`orchestrator/guardian/guardian_tools.py`）
- **注意**：纯只读，不改 guard_* 行数；signal 用缓存，不触发采样写。（来源：`orchestrator/guardian/guardian_tools.py`）

### 4.9 `neuro_guard_incidents` — 查询错误/阻塞/循环事件（只读）

- **用途**：查 error / block / loop 事件，查询不改事件状态。（来源：`orchestrator/guardian/guardian_tools.py`）
- **入参 schema**：`kind`（string，可选，enum `error/block/loop/all`，默认 all）、`state`（string，可选，enum `open/ack/resolved/suppressed/all`，默认 open）、`severity_min`（string，可选，enum `info/warn/critical`，默认 info）、`limit`（integer，可选，默认 20，上限 100）、`since`（number，可选）。
- **调用示例**：`用 neuro_guard_incidents 查 kind=block、state=open 的事件。`
- **等价参数**：`{"kind": "block", "state": "open", "severity_min": "warn", "limit": 20}`
- **返回要点**：事件列表 `items`。（来源：`orchestrator/guardian/guardian_tools.py`）
- **注意**：`detector_coverage` 标 `insufficient_signal` 时（如 REDISTILL/NEED_HUMAN 审计表无数据），必须明确告知信号不足，不得伪造结论。（来源：`AGENTS.md`）

### 4.10 `neuro_guard_action` — 守护处置唯一写入口

- **用途**：白名单动作处置，白名单 + 二次确认 + 全程审计；危险动作会被拒绝并记审计。（来源：`orchestrator/guardian/guardian_tools.py`）
- **入参 schema**：`action`（string，必填，白名单动作名）、`target`（string，可选，目标 incident id / 工具名 / 探测器名）、`reason`（string，必填）、`confirm`（可选，false=申请 token；token 字符串=确认执行）、`params`（object，可选，如 set_threshold 的 key/value）。
- **动作白名单三级**（来源：`orchestrator/guardian/guardian_tools.py`）：
  - 🟢 免确认（仍要 reason）：`ack_incident`、`resolve_incident`、`refresh`、`clear_counters`。
  - 🟡 二次确认（token，零 Key 可用，120s 有效）：`suppress_tool`、`pause_detector`、`resume_detector`、`set_threshold`、`set_heartbeat_enabled`。
  - 🔴 一律拒绝并记审计：`purge_memories`、`delete_memory`、`write_memory`、`bypass_gate`、`drop_outbox`、`edit_obsidian`、`set_db_path`、`run_arbitrary_code`、`disable_judge_globally`。
- **🟡 两步调用示例**（来源：`AGENTS.md`、`orchestrator/guardian/guardian_tools.py`）：
  ```json
  // 第一步：申请 token
  {"action": "suppress_tool", "reason": "循环噪音", "params": {"tool": "neuro_correct"}, "confirm": false}
  // 返回 {"confirm_required": true, "token": "<32位token>", "expires_in_s": 120, "action": "suppress_tool"}
  // 第二步：带 token 执行
  {"action": "suppress_tool", "reason": "循环噪音", "params": {"tool": "neuro_correct"}, "confirm": "<上一步token>"}
  ```
- **返回要点**：成功含 `applied`，所有动作（含拒绝/待确认）返回 `audit_id`；`set_threshold` 合法时含 `old`/`new`/`bounds`/`persisted`。（来源：`orchestrator/guardian/guardian_tools.py`）
- **注意**：`confirm=true`（布尔）等非法形式一律拒绝，必须走 token；token 一次性，复用/参数不符/过期返回 `bad_confirm`；`set_threshold` 越界返回 `threshold_out_of_bounds`。（来源：`orchestrator/guardian/guardian_tools.py`）

### 4.11 `neuro_guard_config` — 查看生效配置与安全边界（只读）

- **用途**：生效配置快照 + bounds。（来源：`orchestrator/guardian/guardian_tools.py`）
- **入参 schema**：`section`（string，可选，只看某个配置段/阈值键）。
- **调用示例**：`用 neuro_guard_config 看 section=loop.tool_repeat.threshold。`
- **等价参数**：`{"section": "loop.tool_repeat.threshold"}`
- **返回要点**：`version`、`sections`、`bounds`、`note="调整阈值请用 neuro_guard_action(set_threshold)"`。（来源：`orchestrator/guardian/guardian_tools.py`）
- **注意**：只读；参数中出现 `params/threshold/value/set_threshold/action/override/write/update` 等写意图键时明确返回 `rejected: read_only_tool`。（来源：`orchestrator/guardian/guardian_tools.py`）

---

## 5. 典型使用场景

### 5.1 写入 / 检索 / 纠错闭环

遵循 AGENTS.md 的写入纪律（来源：`AGENTS.md`）：

1. 先用 `neuro_recall` 查询是否已有相同记忆。
2. 已存在且仍正确 → 不要重复写。
3. 已存在但过时或错误 → 用 `neuro_correct(old_id, 新内容, 原因)` 修正，保留审计链，不要新建一条。
4. 确实新且有价值 → 才调用 `neuro_remember`，一条记忆只写一个事实并用 `mem_type` 标注 8 类之一。

该记：用户明确表达的决策、偏好、约束、项目事实、工具选型、踩过的坑、对你的纠正。不该记：寒暄闲聊、一次性问答、临时计算结果、重复信息、任何密钥/密码/token/个人隐私。（来源：`AGENTS.md`）

### 5.2 用户资料入库（`neuro_ingest`）

场景：用户粘贴一段文档/事实清单并说"帮我把这些存入库中"。分流与纪律（来源：`AGENTS.md`）：

- 用户主动提供的资料 → `neuro_ingest`；你自己产出的交付物 → `neuro_submit_output`。
- 尽量先拆成"一条一事实"再用 `items` 传入；直接传整篇 `content` 则工具做确定性保守拆条。
- 类型沿用 8 类；不传则逐条自动分类；不要传 `process_log/code_artifact/conclusion/commitment`（那是 `neuro_submit_output` 的风险类目）。
- 同时进通用库和项目库：`project` 传目标项目 slug；未传只进通用库，应询问后重跑。
- 免审：不送 judge 或人审队列，`review=ACCEPTED_DIRECT / user_authoritative`；全局精选层永不自动进。
- 含敏感信息（承诺/金额/隐私）先提示用户确认，无法判断时改走 `neuro_submit_output` 人审。
- 汇报口径："通用库存 N / 合并 M / 拦截 K / 项目库落 P / 溯源 R 条"。

### 5.3 输出回写（`neuro_submit_output`）

场景：Codex 完成一次任务后回写完整输出。先落项目库+提炼摘要，再经总大脑默认审核；`mem_type` 驱动风险分级（`process_log/code_artifact/fact` → ROUTINE，`decision/conclusion` → DECISION，`commitment` → CRITICAL）；`submit_to_curated=true` 触发人审 PROMOTE；`PROMOTE/DELETE` 升级人终审。（来源：`orchestrator/mcp_server.py`、`config/lifecycle.yaml`）

### 5.4 总大脑裁决与升级人审

- judge 置信度低于 `judge_confidence_min`（默认 0.6）升级人终审；`max_redisistill=2` 防止终审驳回后无限重判。（来源：`config/lifecycle.yaml`）
- 高危处置 `DELETE`/`PROMOTE` 列在 `dispose.require_human`，必须人终审；`DELETE` 仅标记+墓碑（`delete_erase_text=false`），可恢复。（来源：`config/lifecycle.yaml`）

### 5.5 项目大脑查询

项目向量库大脑通过 `config/projects.yaml` 映射到资料库节点，提交落点由 `project_cortex.yaml` 的 `submit_target` 决定（默认 `global_curated` 全局精选层）。项目级校验脚本见第 7 章 `verify_project_cortex*.py`。（来源：`config/projects.yaml`、`config/project_cortex.yaml`）

### 5.6 守护系统巡检与处置（含二次确认）

闭环纪律：查看 → 诊断 → 处置 → 回报（来源：`AGENTS.md`）：

1. **查看**：用户提到"卡住/循环/一直重试/报错/健康/监控/守护"时，先 `neuro_guard_status`，再按需 `neuro_guard_incidents`。
2. **诊断**：区分 error / block / loop 子类型；信号不足时明确告知。
3. **处置**：仅在用户明确要求时调 `neuro_guard_action`；`reason` 必填；🟡 级动作两次调用完成二次确认。
4. **回报**：给出 incident id、子类型、阈值、时间戳与 `audit_id`，说明是否生效、是否可逆。

---

## 6. 配置调优

> 所有 yaml 位于 `config/`。守护阈值另有权威 dataclass 定义 `orchestrator/guardian/guardian_config.py`（`BOUNDS` / `BOOL_KEYS`）。

### 6.1 `config/lifecycle.yaml` — TTL / judge 预算 / 闸门置信度

| 键 | 默认值 | 含义 |
|---|---|---|
| `compress_after_days` | 90 | 未访问满 90 天 → 自动压缩 + pending_review（后审抽检，可驳回） |
| `delete_after_days` | 120 | 未访问满 120 天 → delete_candidate → 人终审确认才删 |
| `judge_confidence_min` | 0.6 | 低于此升级人终审 |
| `judge_daily_token_cap` | 200000 | judge 日 token 上限（降本硬闸） |
| `judge_parallel` | 4 | 有界并行上限 |
| `max_redisistill` | 2 | 终审驳回重判上限（防打转） |
| `dispose.require_human` | `["DELETE","PROMOTE"]` | 必须人终审的处置 |
| `dispose.delete_erase_text` | false | DELETE 仅标记 + 墓碑，可恢复 |
| `judge_backend` | `"fast_llm"` | `fast_llm`（默认）\| `system_one`（可选升级） |
| `output_review.enabled` | true | codex 输出回写审核 |
| `output_review.min_conf` | 0.6 | 审核最低置信度 |
| `output_review.judge_timeout_s` | 8 | judge 超时 |
| `output_review.risk_map` | process_log/code_artifact/fact→ROUTINE；decision/conclusion→DECISION；commitment→CRITICAL | 风险分级 |
| `output_review.auto_commit_routine` | true | ROUTINE 自动提交 |
| `output_review.curated_needs_human` | true | 精选层须人审 |

（来源：`config/lifecycle.yaml`）

### 6.2 `config/guardian.yaml` — 守护阈值（R1 激进全开）

- 顶层 `version: 1`、`enabled: true`；`paths.db_path: ""`（留空=复用注入 conn，禁止默认写生产目录）。（来源：`config/guardian.yaml`）
- `observer`：`enabled=true`、`sample_rate=1.0`、`max_call_log=2000`、`redact=true`。
- `error`：`suppress_window_s=300`、`max_message_chars=160`、`max_incidents=500`。
- `block`：`sample_interval_s=10`、`call_timeout_ms=3000`、`consecutive=2`、`lock_probe=true`、`lock_hold_s=20`、`lock_consecutive=2`、`outbox_max_pending=60`、`outbox_stale_s=180`、`review_backlog_max=30`、`review_consecutive=2`；`active_probe.enabled=true/timeout_ms=1500`；`heartbeat.enabled=true/interval_s=10/miss_factor=2.0`。
- `loop`：`tool_repeat{window_s:60,threshold:6,same_args_ratio:0.5}`、`redistill{window_s:300,threshold:2}`、`need_human{window_s:300,threshold:2}`、`duplicate_retry{window_s:300,threshold:3}`、`call_cycle{seq_len:6,min_repeats:3}`、`suppress_window_s=600`。
- `security`：`require_reason=true`、`confirm_ttl_s=120`。
- `whitelist.tools` 为 4 守护工具；`loop_exempt=[neuro_status, neuro_recall]`。

**运行时可调阈值安全边界**（`set_threshold` 用，绝不为 0）（来源：`orchestrator/guardian/guardian_config.py`）：

- `BOUNDS`：`loop.tool_repeat.threshold` (2,1000)、`loop.duplicate_retry.threshold` (2,1000)、`loop.redistill.threshold` (2,100)、`loop.need_human.threshold` (2,100)、`loop.call_cycle.seq_len` (4,64)、`loop.call_cycle.min_repeats` (2,10)、`block.call_timeout_ms` (500,60000)、`block.consecutive/lock_consecutive/review_consecutive` (2,20)、`block.lock_hold_s` (5,300)、`block.outbox_max_pending/review_backlog_max` (5,10000)、`block.outbox_stale_s` (30,86400)、`error.suppress_window_s`/`loop.suppress_window_s` (30,86400)、`observer.sample_rate` (0.01,1.0)。
- `BOOL_KEYS`（仅接受布尔）：`block.active_probe.enabled`、`block.heartbeat.enabled`、`observer.enabled`、`error.enabled`、`block.enabled`、`loop.enabled`、`block.lock_probe`。
- 调阈值用 `neuro_guard_action(set_threshold)`，`neuro_guard_config` 只读；越界（如设为 0）返回 `threshold_out_of_bounds` 并记审计。

### 6.3 `config/hardening.yaml` — 长期隐患补强（默认全关/保守）

顶层 `enabled: false`；各子项默认 `false`：snapshot、ttl_selfheal、fingerprint_index、outbox_guard、provenance_gc、feedback、stale_scan、review_queue、judge_audit、ingest_split。关键默认值（来源：`config/hardening.yaml`）：

- snapshot：`replay_on_init=true`、`max_events=100000`、`keep_events_after_compact=20000`。
- ttl_selfheal：`catch_up_after_days=1.0`、`first_run_baseline=true`、`max_catch_up_per_start=1`。
- dedup：`jaccard_threshold=0.6`、`hamming_threshold=5`、`adaptive_enabled=false`。
- fusion：`strategy=rrf`（可选 `freshness/longtail/feedback`）、`freshness_weight=0.3`、`longtail_weight=0.2`、`feedback_weight=0.4`、`half_life_days=30.0`。
- container：`require_apply_flag=true`、`container_allowlist=[]`；daemon：`interval_seconds=3600`。
- 纪律：`enabled=false` 时系统行为与今天逐字一致。

### 6.4 `config/kb_manager.yaml` — 知识库独立管理者

- TTL：`compress_after_days=90`（纯归档待审，不生成摘要）、`delete_after_days=120`（人终审才删）、`delete_erase_text=false`。
- 精简提炼：`auto_distill_enabled=true`、`distill_batch_limit=20`。
- 调度：`audit_enabled=true`、`auto_schedule_enabled=false`（总开关，false 时 CLI `--forever` 之外无后台调度）、`compress_interval_seconds=3600`、`expire_interval_seconds=86400`。
- 结构：`distilled_subfolder="提炼摘要"`、`audit_dir="_kb_audit"`、`audit_filename="audit.jsonl"`、`skip_global_curated=true`、`skip_summary_nodes=true`。
- 抽取式摘要降级：`extractive_max_sentences=3`、`extractive_max_chars=240`。（来源：`config/kb_manager.yaml`）

### 6.5 `config/projects.yaml` / `config/project_cortex.yaml`

- projects：`root_folder="NeuroBrain项目库"`；示例项目 `api-microsaas-chrome` 含 `folder_node_id`、`space_id`、`subfolders{raw/distilled/meta}`、`source_seeds`、`write_acl=[collector,human_reviewer]`；`global_curated.folder_node_id="_全局精选"`。（来源：`config/projects.yaml`）
- project_cortex：`submit_target=global_curated`（可选 `self`）、`top_k=8`、`max_workers=4`、`relevance_judge_enabled=false`（无真实 LLM 时必须 false，不伪造语义判断）、`max_output_items=12`、`max_redistill=2`。（来源：`config/project_cortex.yaml`）

### 6.6 `config/extensions.yaml` / `config/whitelist.yaml`

- extensions 所有开关默认 false（`enable_extension`、`enable_collect`、`enable_clean`、`enable_gate_dedup`、`enable_stage`、`enable_lifecycle`、`enable_curation`、`enable_verify`）；`backend=local`（可选 mcp）、`judge=none`（可选 llm，需 `DEEPSEEK_API_KEY`）、`judge_model="deepseek-flash"`、`judge_min_confidence=0.6`、`tick_interval_seconds=3600.0`、`project="default-project"`、`db_path=""`（空=沿用 NEURO_DB_PATH / `~/.neuro-brain/memory.db`）。（来源：`config/extensions.yaml`）
- whitelist：采集白名单（allowlist，非 blacklist）；`respect_robots_txt=true`、`request_interval_s=2.0`、`user_agent="neuro-brain-collector/1.0"`；`allowed` 仅 `www.workbuddy.cn` 的 `/space/d/`；`denied_path_patterns` 含 `/login`、`/pay`、`/admin`，优先级高于 allowed。（来源：`config/whitelist.yaml`）

### 6.7 核心降噪参数（`orchestrator/config.py`，代码内默认值）

| 配置类 | 关键默认值 |
|---|---|
| GateConfig | `min_chars=8`、`max_chars=8000`、`min_info_density=0.18`、`stopword_ratio_max=0.55` |
| DedupConfig | `hamming_threshold=5`、`jaccard_threshold=0.6`、`simhash_bits=64` |
| DecayConfig | `half_life_days=30.0`、`access_boost=0.15`、`archive_below=0.05` |
| FusionConfig | `rrf_k=60`、`score_threshold=0.05`、`token_budget=1800`、`max_results=12` |
| DecayRouterWeights | `route_map`：fact→hindsight+lore、decision→hindsight+lore_kb、entity/temporal→lore、preference→hindsight+mos、skill→mos+hindsight、summary/reference→lore_kb、feedback→hindsight |

（来源：`orchestrator/config.py`）

---

## 7. 验证与自检

### 7.1 Windows 一键自检 `demo/selftest_windows.ps1`

```powershell
# 完整 6 项
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1

# 未装/未挂载 codex 时，跳过挂载项只测核心 5 项
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -SkipMount

# 项目不在 C:\neuro-brain 时
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -ProjectRoot '你的路径'
```
（来源：`WINDOWS-快速开始.md`、`04-test/自检脚本-Windows用法.md`）

6 个检查项与通过标准（来源：`WINDOWS-快速开始.md`、`04-test/自检脚本-Windows用法.md`）：

| # | 项 | 通过标准 |
|---|---|---|
| 1 | 环境 | codex / venv python / mcp / PS 版本就绪 |
| 2 | 容器/端口 | 6 容器 + 8888/8765/8001 三端点 200 |
| 3 | MCP 握手 + 11 工具 | 工具数=11（含 4 个 `neuro_guard_*`），无 `AttributeError` |
| 4 | codex 挂载 | `codex mcp list` 含 neuro-brain 且非 disabled |
| 5 | 并发零漏记（Windows 关键） | 临时库 400 写：`stored=400 / error=0 / integrity=ok`，RLock 竞态 `1 stored + 19 duplicate` |
| 6 | 零污染 | `data/` 前后哈希一致 |

- 零污染设计：握手探针与并发探针都把 `NEURO_DB_PATH` 指向 `$env:TEMP\neuro-selftest-<guid>\` 下临时库，生产 `data/` 只读哈希，`finally` 强制清理（含异常路径）。（来源：`demo/selftest_windows.ps1`、`04-test/自检脚本-Windows用法.md`）
- 无 LLM Key 降级：容器未起、引擎未启用一律标 `[跳过]`，不计入失败、不影响退出码。（来源：`demo/selftest_windows.ps1`）
- 输出：每项 `[通过]/[失败]/[跳过]`，末尾 `========== 自检汇总 ==========` 给出"通过 N / 失败 N / 跳过 N（共 6 项）"与退出码（有失败=1，无失败=0）；把整段输出贴回主理人做远程诊断。（来源：`04-test/自检脚本-Windows用法.md`）
- 常见失败处理：环境项按提示装依赖；MCP 握手项贴回输出勿自行改产品代码；容器/端口项 Docker 未完全就绪时稍后重跑；并发项贴回完整数字；零污染项前后哈希不一致则立即停止使用；挂载项先跑 `mount_to_codex.ps1` 或加 `-SkipMount`。（来源：`04-test/自检脚本-Windows用法.md`）

> 如实标注：Windows 侧 `.ps1` 在 Linux 沙箱静态编写，做过 TOML 解析校验、括号配平、内嵌探针语法编译与并发业务数字冒烟，但**未在 Windows 实机运行**；两个只能在 Windows 复测的风险是 SQLite WAL 文件锁语义（第 5 项）与 codex 对 `--env` / `--` 后 `-m` 的参数解析（异常走 `-UseTomlEdit`）。（来源：`WINDOWS-快速开始.md`、`04-test/自检脚本-Windows用法.md`、`04-test/codex挂载-Windows实现记录.md`）

### 7.2 Linux `demo/verify_*.py` 用途速查表

以下脚本统一用 `.venv/bin/python demo/<脚本>.py` 运行；绝大多数用 tempfile + 固定时钟 + 依赖注入保证零污染，失败退出码 1。（来源：各脚本 docstring）

| 脚本 | 用途 |
|---|---|
| `demo.py` | 降噪闭环演示（门控/去重/分层/衰减/融合/Obsidian 投影，隔离 `.demo_home`） |
| `verify_full.py` | 完全体：核心闭环 → 外部引擎健康 → 中枢投递 → 检索融合 |
| `verify_dispatch.py` | 中枢→引擎投递真实链路（mock HTTP 引擎监听 18888/18765/18001） |
| `verify_guardian.py` | Guardian R1 验收 43 条 AC-G*-n（unittest） |
| `verify_guardian_adversarial.py` | Guardian 独立对抗复验（不照抄 43 条 AC） |
| `verify_hardening.py` | 长期隐患补强 52 条 AC-* 对抗验收 |
| `verify_hardening_adversarial.py` | 补强独立对抗验证（13 项 S1-S6/A1-A7 + 全局约束） |
| `verify_user_ingest.py` | 用户资料入库 24 条用例（A1-A14 + B1-B5 + C1-C5） |
| `verify_user_ingest_adversarial.py` | 用户资料入库独立对抗（非法 max_items、600 条截断到 500、items 优先级等） |
| `verify_r2_fix.py` | R2 漏洞修复 35 条 AC（V1-V7） |
| `verify_r2_fix_adversarial.py` | R2 独立对抗复验 37 条（ADV-*） |
| `verify_fullblood_adversarial.py` | 满血对抗漏洞挖掘（六道防线边界 / 非200 / 超时 / 畸形 body） |
| `verify_fullblood_stability.py` | 满血稳定性：重复/并发/去重竞争/内存/TTL 水位 |
| `verify_output_bridge.py` / `_adversarial.py` | 输出回写契约验收 / 独立对抗 |
| `verify_project_cortex.py` / `_adversarial.py` | 项目向量库大脑接入总脑双循环验收 / 独立对抗 |
| `verify_kb_manager.py` / `_adversarial.py` | 知识库独立管理者验证 / 独立对抗 |
| `verify_kb_container.py` | 知识库物理常驻容器五条硬判据 |
| `verify_upgrades.py` | 三条升级（自动调度/判定器/资料库）mock 验证 |
| `verify_library_mcp_mock.py` | 资料库 MCP 适配器 mock 验证（项目隔离） |
| `verify_judge_llm_mock.py` | LlmJudge 协议与降级链 mock 验证（无 Key 未测真网） |
| `verify_extensions_local.py` / `_adversarial.py` | 扩展模块本地端到端自检 / 独立对抗（11 条硬判据） |
| `verify_fusion_smoke.py` | 端到端融合冒烟（新增与原有共享同一 DB 且行为联动） |
| `verify_r1_fix_adversarial.py` | R1 返工独立对抗复验（REDISTILL / NAMING-1 / 零污染） |
| `diagnose_guardian_race.py` | Guardian 竞态诊断辅助脚本 |
| `regression_baseline.py` | 回归基线辅助脚本 |

从 0 全量验证结果（来源：`FINAL10-从0全量验证与codex挂载交付报告.md`、`04-test/从0全量验证报告-20261123.md`）：32 项（29 个 demo 脚本 + 自建 MCP 握手 + compileall + 容器内部健康复核）——PASS 30 / FAIL 1（AC-V5-2 性能子项，诚实边界）/ 超时 1（BUG-01，测试资产缺陷）/ SKIP 0；700+ 断言仅 2 条非产品 FAIL。

---

## 8. 运维与排障

### 8.1 容器半瘫恢复 `docker/recover-neuro.sh`

```bash
bash docker/recover-neuro.sh            # dry-run：仅打印计划，零操作
bash docker/recover-neuro.sh --apply    # 真正执行（逐容器 down→up）
```
（来源：`docker/recover-neuro.sh`）

安全阀（来源：`docker/recover-neuro.sh`）：

- 白名单由 `NEURO_CONTAINER_ALLOWLIST`（逗号分隔）注入，**默认空 → 即便 `--apply` 也拒绝操作任何容器**。
- `NEURO_REQUIRE_APPLY=1`（默认）时必须显式 `--apply`；否则只打印计划。
- `COMPOSE_FILE` 默认 `$ROOT/docker/docker-compose.yml`；`DOCKER_BIN` 默认 `docker`；`NEURO_RECOVER_LOG` 空则仅 stdout。
- 逐行 JSONL 记录动作（reject/plan/recover/summary）与退出码；幂等，仅对白名单操作。
- 诚实边界：脚本不能让 Docker daemon 自身自愈；daemon 未运行时本脚本亦无法工作。

历史真实案例：沙箱休眠后容器崩解（只 hindsight Up、其余 Restarting/Exited），按固化流程 `down --remove-orphans`（保留卷）→ `up -d` 恢复，healthcheck 保证依赖顺序，6 容器全 Up。（来源：`FINAL8-满血验证漏洞修复交付报告.md`）

### 8.2 零污染约束

- 所有验证/探针脚本把 DB 指向 tempfile / `$env:TEMP` 临时库；生产 `data/` 与 `~/.neuro-brain` 前后哈希断言不变。（来源：`demo/verify_guardian.py`、`demo/selftest_windows.ps1`、`04-test/从0全量验证报告-20261123.md`）
- 从 0 全量验证实测：`find data -type f -exec sha256sum {} \; | sort | sha256sum` 开工与终局均为 `fb20c4e9eb0029e8b6ed50b2b97d0f9054c990734100484fb12aa1b6516d1ca4`，data 文件数 2、无残留 memory.db，零污染成立。（来源：`04-test/从0全量验证报告-20261123.md`）
- 禁止手动编辑 `obsidian-vault/`（记忆只从中枢单向投影，反向编辑会污染记忆库）。（来源：`AGENTS.md`）

### 8.3 常见故障与处理（真实案例）

| 编号 | 现象 / 根因 | 处理 / 状态 |
|---|---|---|
| V1 🔴阻断 | MCP 双入口都无法启动：SDK 1.x 装饰器与实装 mcp 2.3.0 不符、新入口引用不存在的 `_mcp.server`，`AttributeError` | 按 mcp 2.3.0 三参数 API `Server.add_request_handler(method, params_type, handler)` 重写，返回 `ListToolsResult`/`CallToolResult`；新入口委托原 `serve()`。已修复关闭（来源：`FINAL8-满血验证漏洞修复交付报告.md`、`orchestrator/mcp_server.py`） |
| V2 🔴严重 | 并发共享 SQLite 单连接无锁，100 线程约 20% 调用抛异常 | `threading.RLock` 覆盖 `MemoryStore` 全部 17 个 DB 方法；串行化缓解，非吞吐提升（来源：`FINAL8…`、`orchestrator/store.py` 相关记录） |
| V3 🔴严重 | 去重判重+插入非原子 + UNIQUE 索引，并发写同文本触发冲突/偶发重复 | 锁内判重+插入，`INSERT ... ON CONFLICT(exact_hash) DO NOTHING` 按 rowcount 判 duplicate（来源：`FINAL8…`） |
| V4 🔴严重 | 引擎返回 200 + 业务错误体被判成功，副本静默丢失 | `_body_verdict()` 解析响应体：`err=error or detail`（message 不参与判定，避免误伤真实 mos 成功体），非 JSON 判 error 触发 outbox（来源：`FINAL8…`） |
| V5 🟠一般 | S3 指纹索引保超集时规模退化 | `candidates()` 加 exact O(1) fast path + 汉明距离升序；唯一 FAIL 为 AC-V5-2 合成基线性能断言，判定正确性 100% PASS，接受为诚实边界（来源：`FINAL8…`） |
| V6 🟠一般 | `recall(top_k=0/-1)` 未校验 | `top_k<=0` 返回 `[]`（来源：`FINAL8…`） |
| V7 🟠一般 | `correct(old_id)` 不存在静默成功 | 前置 `exists(old_id)` 校验，返回 `status=not_found`（来源：`FINAL8…`） |
| G8-1 | Guardian 首版 43/43 是单次侥幸："一次 dispatch 恰好一条观测"约 30% FAIL（`0 != 1`）；根因是后台守护线程与主线程共用无锁 SQLite 连接，事务交错抛异常被 fail-safe 吞掉 → 降级 memory_only → DB 记 0 条 | `GuardianHub` 加 `threading.RLock` 串行化全部 conn 访问；独立 8线程×200次×10轮=16000 次并发验证 db=16000/16000、异常 0、降级 0、漏记 0（来源：`FINAL9-内部守护系统交付报告.md`、`orchestrator/guardian/guardian_tools.py`） |
| BUG-01【测试资产缺陷，非产品缺陷】 | Guardian 对抗 A1 压测规模失控（16000 次 dispatch + 双后台线程争 RLock）导致超时 EXIT=124；SIGKILL 时遗留临时 `data/memory.db`（106KB） | 已受控复现、清理恢复基线；建议修测试脚本（参数化规模/受控线程/atexit 清理），未动产品代码；产品默认 DB 为 `~/.neuro-brain/memory.db`（来源：`FINAL10-从0全量验证与codex挂载交付报告.md`、`04-test/从0全量验证报告-20261123.md`） |

### 8.4 日志与守护事件查看

- 守护装配结论走 stderr，形如 `[guardian] {"installed": true, ..., "tools_added": [...], "threads": {...}, "persistence": "sqlite"}`，不污染 MCP stdio 协议流。（来源：`orchestrator/mcp_server_guardian.py`、`04-test/codex挂载-实现记录.md`）
- 守护事件用 `neuro_guard_incidents` 查看；所有 `neuro_guard_action` 动作（含拒绝/待确认）写 `guard_action_log` 并返回 `audit_id`。（来源：`orchestrator/guardian/guardian_tools.py`）
- 就绪日志 `NEURO_READINESS_LOG`、恢复日志 `NEURO_RECOVER_LOG` 由环境变量注入，空则仅 stdout。（来源：`docker/neuro-readiness.sh`、`docker/recover-neuro.sh`）
- 知识库审计：`kb_manager.yaml` 的 `audit_dir="_kb_audit"`、`audit_filename="audit.jsonl"`。（来源：`config/kb_manager.yaml`）

---

## 9. 升级与备份

### 9.1 源码备份包与恢复

备份包：`neuro-brain-source-backup-20261123-184257.zip`（1.3 MB / 313 文件），SHA256 `fda2382c45910d5480aa2a03919b5421e765fa31ee028c2e2fb27a716bc500cc`，备份时间 2026-11-23 18:42:57 CST。（来源：`备份清单与恢复说明.md`）

包含全部源文件：`orchestrator/`、`config/`、`demo/`、`docker/`、`data/`（2 个 json 种子，无生产记忆库）、`obsidian-vault/`、`.wiki-creator/`、`02-design/`、`04-test/`、根目录文档。（来源：`备份清单与恢复说明.md`）

故意排除可重建项：`.venv/`（69 MB）、`__pycache__/*.pyc`、`*.egg-info/`。（来源：`备份清单与恢复说明.md`）

Windows 恢复步骤（来源：`备份清单与恢复说明.md`）：

```powershell
Expand-Archive -Path .\neuro-brain-source-backup-20261123-184257.zip -DestinationPath C:\neuro-brain
cd C:\neuro-brain
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install mcp
.\.venv\Scripts\python.exe -m pip install -e .      # 可选，生成 neuro 命令
cd docker
docker compose -f docker-compose.full.yml up -d
cd ..
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1
```

完整性校验：

```powershell
Get-FileHash .\neuro-brain-source-backup-20261123-184257.zip -Algorithm SHA256
# 应输出：FDA2382C45910D5480AA2A03919B5421E765FA31EE028C2E2FB27A716BC500CC
```
（来源：`备份清单与恢复说明.md`）

### 9.2 数据备份脚本

```bash
bash docker/backup.sh [备份输出目录]   # 默认 /workspace/neuro-brain/backups
```
（来源：`docker/backup.sh`）

三步：① `VACUUM INTO` 在线热备本地记忆库（`DB=${NEURO_DB_PATH:-$HOME/.neuro-brain/memory.db}`，不锁库）；② 备份 `~/.neuro-brain/envs/*.db`；③ 用 alpine 容器打包 4 个 docker 卷 `docker_lore-db-data` / `docker_mos-neo4j-data` / `docker_mos-qdrant-data` / `docker_hindsight-data`。（来源：`docker/backup.sh`）

### 9.3 版本演进（FINAL 系列报告）

| 报告 | 交付日期 | 主题 |
|---|---|---|
| `FINAL-融合跑通与从零验证报告.md` | 2026-11-22 | 新增扩展与原有系统融合跑通、从零完整验证 |
| `FINAL2-无人值守升级交付报告.md` | 2026-11-22 | 无人值守三步升级（自动调度/判定器/资料库） |
| `FINAL3-知识库独立管理者交付报告.md` | 2026-11-22 | 知识库独立管理者（精简提炼 + 90/120 天 TTL） |
| `FINAL4-项目向量库大脑接入总脑交付报告.md` | 2026-11-22 | 项目向量库大脑接入总脑双循环 |
| `FINAL5-总大脑裁决链与输出回写契约交付报告.md` | 2026-11-22 | 总大脑裁决链与输出回写契约 |
| `FINAL6-用户资料入库功能交付报告.md` | 2026-11-23 | 用户资料入库功能（第 7 工具） |
| `FINAL7-长期隐患补强交付报告.md` | 2026-11-23 | 13 项长期隐患补强（hardening） |
| `FINAL8-满血验证漏洞修复交付报告.md` | 2026-11-23 | 从 0 满血验证 + V1–V7 修复 |
| `FINAL9-内部守护系统交付报告.md` | 2026-11-23 | 内部守护系统 Guardian（含 G8-1 返工） |
| `FINAL10-从0全量验证与codex挂载交付报告.md` | 2026-11-23 | 从 0 全量独立验证 + Linux 挂载 + Windows 原生适配 |

（来源：各 FINAL 报告头部）

---

## 10. 安全边界与注意事项

### 10.1 守护工具只读 / 白名单 / 不能写记忆绕门控

- 守护层与记忆写入是两条路：守护工具只读观测或调整守护配置，**绝不写记忆、改门控、绕过去重**。（来源：`AGENTS.md`、`orchestrator/guardian/guardian_tools.py`）
- `status` / `incidents` / `config` 三个工具纯只读；`action` 是唯一写入口，且只触碰 `guard_*` 表与 `op_state.guardian.*` 键，从不写 `memories/outbox/supersede_log/access_log/obsidian-vault`。（来源：`orchestrator/guardian/guardian_tools.py`）
- 🔴 9 个危险动作（`purge_memories`/`write_memory`/`bypass_gate`/`delete_memory`/`drop_outbox`/`edit_obsidian`/`set_db_path`/`run_arbitrary_code`/`disable_judge_globally`）一律 `rejected: action_not_in_whitelist` 并记审计。（来源：`orchestrator/guardian/guardian_tools.py`）
- `neuro_guard_config` 内嵌写意图键时返回 `rejected: read_only_tool`；`set_threshold` 仅在 `BOUNDS` 内可调，越界拒绝。（来源：`orchestrator/guardian/guardian_tools.py`、`orchestrator/guardian/guardian_config.py`）

### 10.2 manual 终审项

- `DELETE` / `PROMOTE` 必须人终审（`dispose.require_human`）；`submit_to_curated=true` 触发 PROMOTE 人审；全局精选层永不自动进，须人审。（来源：`config/lifecycle.yaml`、`AGENTS.md`）
- 用户资料含敏感信息（承诺/金额/隐私）先提示用户确认，无法判断时改走 `neuro_submit_output` 人审。（来源：`AGENTS.md`）

### 10.3 其他硬约束

- 不手动编辑 `obsidian-vault/`；不把密钥/口令/token 或他人隐私写入记忆或守护日志；不同时挂载五套引擎各自的 MCP，只保留 `neuro-brain` 一个入口。（来源：`AGENTS.md`）
- 无 LLM Key 是正常状态：`neuro_ingest` 不依赖 judge 照常入库；守护只做机械规则判定，不要报错或反复重试。（来源：`AGENTS.md`）
- 每个 MCP 调用返回值可能是 JSON 字符串（`ensure_ascii=False`），异常被 `_call_tool` 吞成 `{"error": "..."}`。（来源：`orchestrator/mcp_server.py`）

### 10.4 如实标注的未实机验证项

- Windows 侧 `.ps1` 脚本（挂载、自检）在 Linux 沙箱静态编写，**未在 Windows 实机运行**；需在 Windows 首跑确认，重点为 SQLite WAL 文件锁语义、codex 对 `--env`/`--` 后 `-m` 的参数解析、`-ExecutionPolicy ByPass` 执行策略、Docker Desktop 6 容器实际可达。（来源：`04-test/codex挂载-Windows实现记录.md`、`04-test/自检脚本-Windows用法.md`、`WINDOWS-快速开始.md`）
- 真实 DeepSeek Key、真实资料库 MCP、cron 长期常驻、数十万条生产压测仍未实测；`verify_upgrades.py` / `verify_library_mcp_mock.py` / `verify_judge_llm_mock.py` 均为 mock 验证，不伪造真实连接。（来源：`FINAL8-满血验证漏洞修复交付报告.md`、`demo/verify_upgrades.py`、`demo/verify_library_mcp_mock.py`、`demo/verify_judge_llm_mock.py`）
- 挂载脚本未对真实 `~/.codex/` 执行（改用隔离 `CODEX_HOME` 验证）；本机实际挂载由使用者执行脚本完成。（来源：`04-test/codex挂载-实现记录.md`）

---

## 附录 A. 文档中如实标注的不一致与可疑点

以下为写作中据实发现、供主理人参考的"文档与源码/脚本不一致"或"命令可疑"之处；本文正文均以源码/脚本实际内容为准。

1. **`setup.sh --with-engines` 与"6 容器满血编排"是两条不同路径**：前者用 `docker-compose.yml` 的 `hindsight` profile（官方镜像 + `LLM_PROVIDER=openai-codex` 默认，且 `LLM_API_KEY` 默认空），后者用 `docker-compose.full.yml` 的自构建离线镜像（LLM=none）。README"如需启用引擎"一句容易让人以为二者等价，需按目标选择。（来源：`setup.sh`、`docker/docker-compose.yml`、`docker/docker-compose.full.yml`、`README.md`）
2. **`docker/neuro-readiness.sh` 第 3 项默认指向 `docker-compose.yml`**，而该文件所有服务都在 profile 下；若只启动了 full 编排，该项可能报 `no running containers`。其 `COMPOSE_FILE` 变量在脚本中未定义（脚本内硬编码为 `$ROOT/docker/docker-compose.yml`），与 `recover-neuro.sh` 支持 `COMPOSE_FILE` 注入不一致。（来源：`docker/neuro-readiness.sh`、`docker/recover-neuro.sh`）
3. **协议版本号记录不一致**：`04-test/codex挂载-实现记录.md` 与 `demo/selftest_windows.ps1` 用 `protocolVersion 2024-11-05`，而 `04-test/从0全量验证报告-20261123.md` 记载握手协议为 `2025-11-25`。实际以 MCP SDK 协商结果为准，本文工具手册不写死协议版本。（来源：上述文件）
4. **工具清单口径演进**：`AGENTS.md` 标题"7 个 MCP 工具 + 4 个守护工具"是 R1 之后的口径（其沿革注明 R1 前为 6 个）；而 `README.md` 第 18 行只列了最早的 4 个工具（`neuro_remember/recall/correct/status`），未反映 `neuro_submit_output/get_guidance/ingest` 与 4 守护工具。以 7+4=11 为准。（来源：`AGENTS.md`、`README.md`）
5. **`neuro_ingest` 的 `max_items` 硬上限为 500**，而 `verify_user_ingest_adversarial.py` 用例名写"600 条硬上限"——实为输入 600 条被截断到 500（脚本自身 `req(...==500)` 可证），非上限 600。本文按源码 500 表述。（来源：`orchestrator/user_ingest.py`、`demo/verify_user_ingest_adversarial.py`、`orchestrator/mcp_server.py`）

（文档完 · 基于真实脚本/配置/工具定义撰写 · Windows 侧未实机验证项已如实标注）
