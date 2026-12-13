# 蚁巢会话生命周期

## 目标

蚁巢的依赖只在 Codex 使用 `neuro-brain` MCP 时运行。Windows 登录、电脑空闲和 Codex
完全退出后，不应留下 watchdog、scheduler、蚁巢容器或 Docker Desktop。

## 启动链路

```text
Codex 启动 MCP
  → codex_bridge.py 创建 leases/<session>.json
  → 启动或唤醒 session_supervisor.py
  → 全局互斥量确认唯一监督器
  → watchdog 拉起 Docker Desktop 与五个本地服务
  → 五个端口就绪后启动唯一 scheduler --forever
  → 进程内 MCP server 提供 11 个 neuro_* 工具
```

每个 bridge 每 10 秒更新一次心跳。多个 Codex 窗口会共享一个监督器、一个 watchdog 和
一个 scheduler，不会按会话重复启动整套依赖。

## 关闭链路

```text
最后一个 bridge 退出或心跳失效
  → 保留 20 秒重连宽限
  → 停止 scheduler
  → 停止 watchdog
  → docker compose stop 蚁巢服务
  → 检查是否还有其他用户容器
  → 无其他容器时执行 docker desktop stop
  → 监督器退出
```

watchdog 和 scheduler 自身也读取租约目录。即使监督器异常退出，它们也会在租约失效后
自行退出，避免形成没有 Codex 仍持续写库或保活服务的残留链路。

## 关键状态文件

| 路径 | 用途 |
|---|---|
| `leases/<session>.json` | 当前 bridge、Codex 父进程、创建时间和心跳 |
| `pids/session_supervisor.pid` | 唯一监督器实际 Python PID |
| `pids/session_scheduler.pid` | 当前共享 scheduler PID |
| `pids/watchdog.pid` | 当前共享 watchdog PID |
| `pids/session_supervisor_state.json` | 租约数量和依赖 PID 的状态快照 |
| `logs/session_supervisor.log` | 启动、续约、恢复和关闭审计 |

## 手工检查

```powershell
$py = '<PROJECT_ROOT>\.venv\Scripts\python.exe'
& $py '<NEURO_SERVICE_ROOT>\session_supervisor.py' --status
Get-ScheduledTask -TaskName 'NeuroBrain*' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -match 'session_supervisor|orchestrator\.scheduler|watchdog\.ps1' }
```

正常状态应满足：

- 监督器只有一个；
- scheduler 只有一个；
- watchdog 只有一个；
- `NeuroBrainMaintenance`、`NeuroBrainOutbox`、`NeuroBrainScheduler` 不存在；
- `NeuroBrainWatchdog` 如保留，必须为 `Disabled`；
- `active_lease_count` 至少为 1，且租约 PID 属于当前 Codex 进程树。

## 故障边界

- Codex 被强制关闭：bridge PID 消失，监督器无需等待心跳超时即可清理租约。
- 某个 Codex 窗口退出：其他活动租约仍存在，依赖继续服务。
- 监督器异常退出：watchdog 与 scheduler 在心跳失效后自行退出。
- Docker Desktop 启动失败：MCP 仍可启动，三引擎按现有降级策略报告不可用。
- 用户存在其他 Docker 容器：只停止蚁巢 Compose 项目，保留 Docker Desktop 供其他任务使用。
