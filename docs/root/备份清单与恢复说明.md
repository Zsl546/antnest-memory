# neuro-brain 源文件备份 · 清单与恢复说明

> 备份时间：2026-11-23 18:42:57 (CST)
> 备份包：`neuro-brain-source-backup-20261123-184257.zip`（1.3 MB / 313 个文件）
> SHA256：`fda2382c45910d5480aa2a03919b5421e765fa31ee028c2e2fb27a716bc500cc`

---

## 一、包含内容（全部源文件）

| 目录/文件 | 内容 |
|---|---|
| `orchestrator/` | 核心源码：brain.py / store.py / router.py / brain_hub.py / output_bridge.py / user_ingest.py / lifecycle.py / guardian/ / hardening/ / mcp_server*.py 等 |
| `config/` | 全部配置：codex-config*.toml（含 windows 版）/ guardian.yaml / hardening.yaml / lifecycle.yaml / projects.yaml 等 |
| `demo/` | 全部验证与挂载脚本：mount_to_codex.sh / mount_to_codex.ps1 / selftest_windows.ps1 / verify_*.py（30+ 个）/ 一键演示 |
| `docker/` | 6 容器编排：docker-compose.full.yml / docker-compose.yml / hindsight-local 等 |
| `data/` | 知识库种子数据（2 个 json，无生产记忆库） |
| `obsidian-vault/` | Obsidian 投影目录结构 |
| `.wiki-creator/` | 知识底座：raw/ + wiki/（47 页 / 6 主题 / 347 反链） |
| `02-design/`、`04-test/` | 全部设计文档 + 验证/交付报告（含 FINAL10、从 0 全量验证报告、codex 挂载记录等） |
| 根目录文档 | AGENTS.md / ARCHITECTURE.md / PRINCIPLES.md / README.md / FINAL*.md / 各类详解文档 / setup.sh / pyproject.toml |

## 二、未包含内容（可重建，故意排除）

| 项 | 原因 | 恢复方式 |
|---|---|---|
| `.venv/`（69 MB） | Python 虚拟环境，含 mcp SDK，与本机环境绑定 | 解压后在项目根执行 `python3.11 -m venv .venv` 然后 `.venv\Scripts\python.exe -m pip install mcp`（Windows）/ `source .venv/bin/activate && pip install mcp`（Linux） |
| `__pycache__/`、`*.pyc` | Python 字节码缓存，运行时自动生成 | 无需恢复 |
| `*.egg-info/` | 包安装元数据 | `pip install -e .` 自动重建 |

> 备份包从 75 MB 压到 1.3 MB，就是靠排除以上可重建项。源码、配置、文档、数据、知识底座**一个不少**。

## 三、恢复步骤（Windows）

```powershell
# 1. 解压到目标目录（例如 C:\neuro-brain）
Expand-Archive -Path .\neuro-brain-source-backup-20261123-184257.zip -DestinationPath C:\neuro-brain

# 2. 建 venv 并装 MCP SDK
cd C:\neuro-brain
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install mcp

# 3. 安装编排器（可选，生成 neuro 命令）
.\.venv\Scripts\python.exe -m pip install -e .

# 4. 起 6 容器（需 Docker Desktop）
cd docker
docker compose -f docker-compose.full.yml up -d

# 5. 挂载 codex + 自检
cd ..
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1
```

## 四、完整性校验

在 Windows 上可用 PowerShell 校验：

```powershell
Get-FileHash .\neuro-brain-source-backup-20261123-184257.zip -Algorithm SHA256
# 应输出：FDA2382C45910D5480AA2A03919B5421E765FA31EE028C2E2FB27A716BC500CC
```

备份包内关键文件已在生成时逐一核验存在（mcp_server.py / guardian 入口 / 三份挂载脚本 / 全量验证报告 / FINAL10 / AGENTS.md）。
