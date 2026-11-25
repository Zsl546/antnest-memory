# Codex CLI 挂载 · Windows 原生实现记录（编码工程师 P2）

> 任务：用户实际运行环境为 **Windows 本机**（Docker Desktop + Windows Python），需要一套 Windows 原生、可直接运行的 codex 挂载交付物。
> 日期：2026-11-23 · 目标环境：Windows 10/11 / Python 3.11 / codex CLI（Windows 原生）
> 边界：**未修改** `orchestrator/` 下任何 `.py`，未触碰 `data/` 与 `obsidian-vault/`，未改 Linux 版 `demo/mount_to_codex.sh` 与 `config/codex-config*.toml`（Windows 版为纯新增）。

---

## 1. Windows 版与 Linux 版的差异

| 维度 | Linux 版（既有） | Windows 版（本次新增） |
|---|---|---|
| 解释器 | `<根>/.venv/bin/python`（无扩展名） | `<根>\.venv\Scripts\python.exe` |
| venv 目录 | `bin/` | `Scripts/` |
| 配置/指令路径 | `~/.codex/config.toml`、`~/.codex/AGENTS.md` | `%USERPROFILE%\.codex\config.toml`、`%USERPROFILE%\.codex\AGENTS.md` |
| 路径分隔符 | 正斜杠 `/` | 反斜杠 `\`（一个盘符根如 `C:\neuro-brain`） |
| TOML 字符串 | 双引号即可 | **必须单引号字面量**，否则 `\U` `\N` 等被当转义符报解析错 |
| 挂载脚本 | Bash（`.sh`） | PowerShell（`.ps1`），默认走 codex 原生命令 |

**不变的核心**（两类环境一致）：入口必须是模块方式 + PYTHONPATH：
```
command = <venv python>   args = ["-m", "orchestrator.mcp_server_guardian"]
```
禁止直接用 `python ...\orchestrator\mcp_server.py`——相对导入（`from . import mcp_server`）在无父包时会报 `ImportError: attempted relative import with no known parent package`。codex MCP stdio 在 Windows 同样支持 `command + args + env`，但 command 必须是 Windows 可执行的 `python.exe`，env 里的 PYTHONPATH 必须是 Windows 路径。

## 2. 前置条件（用户需在 Windows 上自行准备）

1. **Python 3.11**：在项目根建 venv 并装 MCP SDK：
   ```
   py -3.11 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install mcp
   ```
2. **Docker Desktop** 运行，且 6 个容器已起（`memory` / `hindsight` / `lore` / `mos` 等，见 `docker/`）。
3. **codex CLI**（Windows 原生，二选一）：
   ```
   powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
   npm install -g @openai/codex
   ```
4. 把项目放到任意目录（文档示例用 `C:\neuro-brain`，**脚本不写死**，自动取脚本上级目录，也可用 `-ProjectRoot` 覆盖）。

## 3. 交付物清单

| # | 路径 | 说明 |
|---|---|---|
| 1 | `config/codex-config.windows.toml` | Windows 配置模板：`<NEURO_BRAIN_ROOT>` 占位符、单引号字面路径、`python.exe` + 模块入口、三引擎开关默认 `'0'`、基础 7 工具作注释备选、中文注释解释反斜杠坑 |
| 2 | `demo/mount_to_codex.ps1` | 一键挂载脚本：参数化项目根、PowerShell 原生探测、默认 codex 原生命令挂载（幂等）、`-UseTomlEdit` 行级合并备选、备份 + AGENTS.md 安全处理、全程中文、末尾验证指引 |
| 3 | `04-test/codex挂载-Windows实现记录.md` | 本文档 |

## 4. 挂载命令

```powershell
# 默认（推荐）：codex 原生命令，项目根自动探测
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1

# 非标准目录：显式指定项目根
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1 -ProjectRoot 'D:\work\neuro-brain'

# 备选：不依赖 codex mcp add，直接改 %USERPROFILE%\.codex\config.toml
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1 -UseTomlEdit
```

默认分支实际执行的 codex 命令（数组 splatting 传参，`--` 之后不被 PowerShell 吞掉）：
```
codex mcp add neuro-brain --env PYTHONPATH="<root>" --env NEURO_DB_PATH="<root>\data\memory.db" --env NEURO_VAULT_PATH="<root>\obsidian-vault" --env NEURO_ENABLE_HINDSIGHT=0 --env NEURO_ENABLE_LORE=0 --env NEURO_ENABLE_MOS=0 -- "<root>\.venv\Scripts\python.exe" -m orchestrator.mcp_server_guardian
```
挂载前先 `codex mcp remove neuro-brain`（不存在报错则忽略）保证幂等。
`-UseTomlEdit` 分支用 PowerShell 原生字符串处理：读模板 → `.Replace()` 替换占位符 → 行级定位并替换 `[mcp_servers.neuro-brain]` 及其 env 子段 → 保留其它 server → 变更前后备份 `.bak.<时间戳>` → UTF-8 无 BOM 写入。**该分支不依赖 python**，适合 venv 尚未建好的场景。

## 5. 验证步骤（Windows）

```powershell
codex mcp list                      # A. neuro-brain 应显示 enabled
# B. 启动 codex，输入 /mcp，确认 11 个工具：
#    7 基础 neuro_remember/recall/correct/status/submit_output/get_guidance/ingest
#    4 守护 neuro_guard_status/incidents/action/config
codex exec "先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？"   # C. 端到端
# D. 握手烟测（脱离 codex）
cd '<root>'; $env:PYTHONPATH='<root>'; & '<root>\.venv\Scripts\python.exe' -m orchestrator.mcp_server_guardian
```

## 6. 可推翻点

- **入口**：默认守护入口（11 工具）。若只要基础 7 工具，把 `args` 改为 `['-m', 'orchestrator.mcp_server']`；两入口二选一，勿同名并存。
- **路径占位符**：`<NEURO_BRAIN_ROOT>` 换机要改成实际根（或传 `-ProjectRoot`）；模板里的盘符 `C:\` 只是示例。
- **引擎开关**：`NEURO_ENABLE_HINDSIGHT/LORE/MOS` 默认 `'0'`；有 Key 后改 `'1'` 并补 URL。
- **AGENTS.md**：脚本对已存在且不同的全局指令只备份+警告，不自动覆盖，需人工合并。

## 7. 如实标注（重要）

> **这些交付物在 Linux 沙箱中生成，无法在真实 Windows 实机上 executes/运行验证。**
> 依据 codex 官方 Windows 配置规范（`command`/`args`/`env` 的 stdio 约定）、TOML 1.0 字面字符串语义、以及 PowerShell 5.1+ 原生命令参数传递（数组 splatting）语义编写。
> 关键未实机验证点：`codex mcp add` 在目标 codex 版本对 `--env KEY=VALUE` 重复参数与 `--` 后接 `-m` 的解析；`-ExecutionPolicy ByPass` 的执行策略限制；Docker Desktop 6 容器实际可达。
> **用户需在 Windows 上首跑确认**；若首跑发现 codex 版本对原生命令参数格式有差异，优先改用 `-UseTomlEdit` 分支（直接写 TOML，绕开 CLI 参数解析差异）。
