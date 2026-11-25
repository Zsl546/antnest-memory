# 自检脚本 Windows 用法说明（`demo/selftest_windows.ps1`）

> **如实标注**：本脚本在 Linux 沙箱生成，`.ps1` 本体**未在 Windows 实机运行**。
> 生成方已做静态校验：两个内嵌 Python 探针语法编译通过；并发探针业务数字在 Linux
> 临时库冒烟通过（`stored=400 / errors=0 / integrity=ok / RLock=1+19`）。握手探针协议
> 格式与项目已验证的 `demo/verify_r2_fix.py`、`demo/verify_guardian_adversarial.py`
> 完全一致，但因沙箱无 `mcp` SDK 未做端到端握手实跑。**首次 Windows 运行的真实输出为准。**

## 为什么需要它

主理人在 Linux 沙箱无法实机验证 Windows（Docker Desktop + Windows Python 3.11 + codex CLI）。
本脚本让用户在**真实 Windows** 上一条命令跑完全部关键验证，把输出贴回给主理人做远程诊断。

## 前置条件

- Windows 10/11 + PowerShell **5.1**（系统自带 `powershell.exe` 即满足；无需装 PowerShell 7）。
- 项目已完整放在本机，例如 `C:\neuro-brain`，且 `.venv\Scripts\python.exe` 存在。
- 依赖已装：`.venv\Scripts\python.exe -m pip install mcp`。
- （可选）Docker Desktop：如需验证容器/端口项；未启动也会得到 `[跳过]`，不报错。
- （可选）codex CLI：如需验证挂载识别项；未装会得到 `[跳过]`。

## 一条命令运行

在项目根目录打开 PowerShell，执行：

```powershell
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1
```

**未装 codex / 未挂载也想先测核心**时，加 `-SkipMount` 跳过挂载识别项：

```powershell
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -SkipMount
```

**项目不在脚本上级目录**时，显式指定根：

```powershell
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -ProjectRoot 'C:\neuro-brain'
```

两个参数可组合：`-ProjectRoot 'C:\neuro-brain' -SkipMount`。

运行完把终端里 `========== 自检汇总 ==========` 前后的**完整输出**（含每项的 `[通过]/[失败]/[跳过]`
和关键数字）整段复制，贴回给主理人。末尾会给出退出码（有失败=1）。

## 6 个检查项含义

| # | 检查项 | 验证内容 | 通过标准 |
|---|--------|----------|----------|
| 1 | 环境 | codex CLI、`.venv\Scripts\python.exe`、`python --version`、`import mcp`、PowerShell 版本 | 全部就绪 |
| 2 | 容器/端口 | `docker ps` 解析 6 个 `neuro-*` 容器；`curl.exe` 探测 8888(hindsight)/8765(lore)/8001(mos) 的 `/health`（超时 5s）；lore-db/neo4j 用容器内 `pg_isready`/`cypher-shell`，qdrant 无宿主端口标注容器内跳过 | 容器在跑时三个端口均 200；容器未起=降级跳过 |
| 3 | MCP 握手 + 11 工具 | 起 stdio 客户端向 `-m orchestrator.mcp_server_guardian` 发 `initialize` + `tools/list`，统计工具数 | 工具=11（基础 7 + 守护 4：`neuro_guard_status/incidents/action/config`），`initialize` 无 `AttributeError` |
| 4 | codex 挂载识别 | `codex mcp list` 输出是否含 `neuro-brain` 且非 disabled | 含 `neuro-brain` 且未 disabled；`-SkipMount` 时跳过 |
| 5 | 并发零漏记（WAL Windows 关键项） | 临时库上 20 workers × 20 条 = 400 并发写 + 20 线程 `RLock` 去重竞态 + `integrity_check` | `stored=400`、`error=0`、`integrity=ok`、去重 `1 stored + 19 duplicate`。**全量在 Linux 是 100 workers 零冲突，此项专测 Windows** |
| 6 | 零污染 | 脚本前后各算一次 `data/` 目录组合哈希（排序后 SHA256 拼接） | 前后一致 |

**零污染保证**：脚本全程只读生产目录；握手探针与并发探针都把 `NEURO_DB_PATH` 指向
`$env:TEMP` 下的临时库，绝不写 `data/memory.db` 或 `obsidian-vault/`。所有临时文件在
`$env:TEMP\neuro-selftest-<guid>\`，结束时 `finally` 强制清理（含异常路径）。

**无 LLM Key 是正常降级**：容器未起、引擎未启用一律标 `[跳过]`，不计入失败、不影响退出码。

## 常见失败项含义与处理

| 失败项 | 常见原因 | 处理 |
|--------|----------|------|
| 环境 | 缺 codex / 缺 `.venv\Scripts\python.exe` / 缺 `mcp` | 按脚本打印的提示安装；`py -3.11 -m venv .venv` 后 `pip install mcp` |
| MCP 握手 | 工具数≠11、守护 4 工具缺失、出现 `AttributeError`、`initialize` 无 `protocolVersion` | 多为 MCP SDK 版本或 `orchestrator/` 入口被改动；贴回输出给主理人，勿自行改产品代码 |
| 容器/端口 | 容器在跑但 8888/8765/8001 `/health` 非 200 | Docker Desktop 未完全就绪或引擎启动中；稍后重跑。容器内检查失败会标注「容器内检查跳过」，不判 FAIL |
| 并发零漏记 | `stored<400` / `error>0` / `integrity≠ok` / RLock 竞态异常 | **Windows WAL 并发关键风险**。贴回完整数字给主理人；这是需要在 Windows 复测的项 |
| 零污染 | `data/` 前后哈希不一致 | 探针疑似写入生产库。立即停止使用，贴回输出排查；不要手动改 `data/` |
| codex 挂载 | `mcp list` 无 `neuro-brain` 或为 disabled | 先跑 `powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1` 再重跑自检；或加 `-SkipMount` 只测核心 |

## 参数速查

- `-SkipMount`：跳过第 4 项挂载识别，只测核心 5 项。未装/未挂载 codex 时用。
- `-ProjectRoot '<绝对路径>'`：指定项目根，默认取脚本上级目录（`$PSScriptRoot\..`）。换机或非标准目录时用。

## 输出解读

- 每项形如 `[通过] 环境        codex / venv / python / mcp / PowerShell 均就绪`。
- 末尾汇总：`通过 N / 失败 N / 跳过 N（共 6 项）`，并给出总体退出码。
- 有失败 → 退出码 1；无失败（跳过项视为正常降级）→ 退出码 0。
- 把整段输出贴回主理人即可完成远程诊断。
