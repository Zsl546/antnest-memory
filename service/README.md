# 蚁巢：本地常驻服务（独立于 WorkBuddy）

本目录是 **蚁巢的 OS 级本地编排层**，不依赖 WorkBuddy 会话、后台任务或任何聊天窗口。
服务由 Windows 计划任务常驻托管，Codex 通过 MCP 启动器直接对接。

## 文件

| 文件 | 作用 |
|---|---|
| `config.ps1` | 唯一路径配置（项目根、JDK、Neo4j、Qdrant、任务名） |
| `watchdog.ps1` | 守护进程；`-Daemon` 常驻循环，每 5 分钟巡检并拉起异常服务 |
| `install_service.ps1` | 注册计划任务并立即启动 |
| `uninstall_service.ps1` | 卸载计划任务（不停止已运行服务） |
| `codex_bridge.py` | Codex MCP 启动器：自检服务 → 唤醒本地守护 → 进程内启动 MCP server |
| `recall_audit.py` | 「先查后答」审计器：扫描 Codex 会话记录，检查每轮任务是否先检索记忆 |
| `logs/` | `watchdog.log`、`codex_bridge.log`、各服务 `*.out.log` / `*.err.log` |
| `pids/` | 各服务 PID 文件 |

## 计划任务

- 名称：`NeuroBrainWatchdog`（最高权限）
- 触发：用户登录时 + 每 5 分钟（后者用于守护进程意外退出后自动重启，靠 `IgnoreNew` 避免重复实例）
- 无执行时间限制、失败自动重启（3 次 / 1 分钟间隔）
- 守护进程常驻不退，服务作为其子进程存活

## Codex 对接

`~/.codex/config.toml` 的 `[mcp_servers.neuro-brain]` 以项目 `.venv` 的 python 执行 `codex_bridge.py`。
启动器在**同一个进程**里完成自检后调用 `orchestrator.mcp_server_guardian.main()`，stdio 通道干净。

三引擎已开启并直连本地端口：hindsight `8888`、lore `8765`、mos `8001`（Neo4j `7687`、Qdrant `6333` 为底座）。
Codex 自己就能拉起服务：端口缺失时写 `pids\check.now` 唤醒存量守护立即巡检；若没有守护，则以分离进程补一个 `watchdog.ps1 -Daemon`。守护带单实例锁，不会堆叠；桥接不依赖任何外部调度命令。

Docker 模式下，看门狗会区分“容器未启动”和“Windows 保留固定端口”。后者会短暂暂停 WinNAT，仅重建缺失端口的容器，恢复网络服务并复查五个宿主端口；数据卷不重建。详见 [Windows Docker 端口自愈](../docs/operations/WINDOWS-DOCKER-RECOVERY.md)。

## 管理命令

```powershell
# 重装 / 启动
powershell -ExecutionPolicy Bypass -File <NEURO_SERVICE_ROOT>\install_service.ps1

# 状态
Get-ScheduledTask -TaskName NeuroBrainWatchdog

# 停止（守护退出会一并回收服务）
Stop-ScheduledTask -TaskName NeuroBrainWatchdog

# 单次巡检（排障，不常驻）
powershell -ExecutionPolicy Bypass -File <NEURO_SERVICE_ROOT>\watchdog.ps1

# 卸载
powershell -ExecutionPolicy Bypass -File <NEURO_SERVICE_ROOT>\uninstall_service.ps1
```

## 先查后答（全局规则 + 审计）

规则原文在 `~/.codex/AGENTS.md` 第 2.2 节：**每个任务的第一动作是 `neuro_recall`，没有例外**；MCP 不可用时改查项目文档，不允许跳过检索环节。

规则是 prompt 层约束，靠模型自觉执行。要验证有没有真的执行，用审计器（只读会话记录，不改任何数据）：

```powershell
python <NEURO_SERVICE_ROOT>\recall_audit.py            # 最近 3 天
python <NEURO_SERVICE_ROOT>\recall_audit.py --days 7
python <NEURO_SERVICE_ROOT>\recall_audit.py --verbose  # 打印违规轮次
```

输出每会话的「待查轮次 / 违规数 + 合规率」，有违规时退出码为 1，便于挂到任何定时任务或 CI 里做兜底。

判定口径：该轮出现过 `neuro_recall` / `neuro_get_guidance` 即合规；纯寒暄（短句）与系统注入的伪用户消息（`# AGENTS.md`、`<INSTRUCTIONS>` 等）不计入。

## 换机 / 迁移

1. 改 `config.ps1` 的路径常量。
2. 改 `codex_bridge.py` 顶部的 `PROJECT_ROOT`。
3. 改 `~/.codex/config.toml` 里 `[mcp_servers.neuro-brain]` 的 `command` 与 `NEURO_*` 路径。
4. 重跑 `install_service.ps1`，重启 Codex。

> 注意：项目本体（含 3 个 Python venv）仍位于 WorkBuddy 工作区，venv 内含硬编码路径，不可直接搬移。
> 若该工作区被清理，需先恢复项目本体，再改上面 3 处路径。编排层本身不受影响。
