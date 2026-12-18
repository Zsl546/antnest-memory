# 蚁巢：Codex 按需本地服务（独立于 WorkBuddy）

本目录是 **蚁巢的 Codex 会话编排层**，不依赖 WorkBuddy 会话或后台窗口。
服务只在 Codex 加载 `neuro-brain` MCP 时按需隐藏启动；最后一个 Codex 会话关闭后，
调度器、守护、蚁巢容器和必要的 Docker Desktop 会按顺序停止。

## 文件

| 文件 | 作用 |
|---|---|
| `config.ps1` | 唯一路径配置（项目根、JDK、Neo4j、Qdrant、任务名） |
| `session_supervisor.py` | 全局唯一会话监督器：租约、依赖启停、最后会话收口 |
| `start_session_supervisor_hidden.ps1` | 通过 Win32_Process.Create 隐藏启动唯一监督器，脱离调用方作业对象 |
| `watchdog.ps1` | 守护进程；`-Daemon` 常驻循环，每 5 分钟巡检并拉起异常服务 |
| `start_watchdog_hidden.ps1` | 会话监督器内部使用的无窗口 watchdog 启动器 |
| `install_service.ps1` | 清理旧自动任务，仅保留禁用的 watchdog 人工恢复定义 |
| `uninstall_service.ps1` | 卸载全部 `NeuroBrain*` 计划任务（不停止已运行服务） |
| `codex_bridge.py` | 登记会话租约 → 唤醒监督器 → 等待依赖 → 进程内启动 MCP server |
| `recall_audit.py` | 「先查后答」审计器：扫描 Codex 会话记录，检查每轮任务是否先检索记忆 |
| `logs/` | `watchdog.log`、`codex_bridge.log`、各服务 `*.out.log` / `*.err.log` |
| `pids/` | 各服务 PID 文件 |

## 会话租约与关闭边界

- `codex_bridge.py` 为每个 MCP 连接创建独立 `leases/<id>.json`，每 10 秒续约。
- 第一个租约触发 `session_supervisor.py`；Windows 全局互斥量保证整机只有一个监督器。
- 监督器由 WMI/CIM 以 `ShowWindow=0` 创建，不继承 MCP bridge 的 Windows 作业对象；
  短命 bridge 退出不会连带回收监督器，避免服务反复启停。
- 监督器只为全部 Codex 会话共享一个 watchdog 和一个 scheduler，不再由各会话重复拉起。
- 最后一个 bridge 退出或心跳失效后，监督器保留 20 秒重连宽限，再按
  `scheduler → watchdog → Compose 容器 → Docker Desktop` 的顺序关闭。
- 若检测到其他用户容器仍运行，则保留 Docker Desktop，避免影响外部工作负载。
- `NeuroBrainMaintenance`、`NeuroBrainOutbox`、`NeuroBrainScheduler` 不再注册。
- `NeuroBrainWatchdog` 可作为禁用的人工恢复定义保留，但登录和定时触发器不会执行。

## Codex 对接

`~/.codex/config.toml` 的 `[mcp_servers.neuro-brain]` 以项目 `.venv` 的 python 执行 `codex_bridge.py`。
启动器在**同一个进程**里完成自检后调用 `orchestrator.mcp_server_guardian.main()`，stdio 通道干净。

三引擎已开启并直连本地端口：hindsight `8888`、lore `8765`、mos `8001`（Neo4j `7687`、Qdrant `6333` 为底座）。
桥接只申请租约和唤醒共享监督器；监督器负责启动 watchdog 与 scheduler。watchdog 和
scheduler 还会独立检查租约，因此监督器异常退出时也不会永久遗留后台依赖。

Docker 模式下，看门狗会区分“容器未启动”和“Windows 保留固定端口”。后者会短暂暂停 WinNAT，仅重建缺失端口的容器，恢复网络服务并复查五个宿主端口；数据卷不重建。详见 [Windows Docker 端口自愈](../docs/operations/WINDOWS-DOCKER-RECOVERY.md)。

## 管理命令

```powershell
# 重建人工排障任务（保持禁用）
powershell -ExecutionPolicy Bypass -File <NEURO_SERVICE_ROOT>\install_service.ps1

# 状态
Get-ScheduledTask -TaskName NeuroBrainWatchdog

# 按需隐藏启动（通常由 Codex 自动调用）
powershell -ExecutionPolicy Bypass -File <NEURO_SERVICE_ROOT>\start_session_supervisor_hidden.ps1

# 查看会话租约与依赖 PID
<PROJECT_VENV>\Scripts\python.exe <NEURO_SERVICE_ROOT>\session_supervisor.py --status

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
4. 重跑 `install_service.ps1`，确认只剩禁用的 watchdog 恢复定义，再重启 Codex。

> 注意：项目本体（含 3 个 Python venv）仍位于 WorkBuddy 工作区，venv 内含硬编码路径，不可直接搬移。
> 若该工作区被清理，需先恢复项目本体，再改上面 3 处路径。编排层本身不受影响。
