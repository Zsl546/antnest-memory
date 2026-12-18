"""验证蚁巢依赖严格跟随 Codex 会话生命周期。

语言与运行环境：Python 3.11 + Windows PowerShell 5.1。
命名格式：snake_case 函数和变量，UPPER_SNAKE_CASE 常量。
文件目的：检查唯一监督器、租约、scheduler/watchdog PID、旧自动计划任务是否已退出运行链。
主要实现逻辑：读取监督器状态 → 查询 Windows 计划任务 → 统计进程 → 输出 PASS/FAIL。
方案优势：从外部观察真实运行态，不依赖代码自报；能捕获“计划任务又恢复”或“多会话重复拉起”。
只读边界：不启停服务、不写数据库、不修改计划任务。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：验证蚁巢依赖严格跟随 Codex 会话生命周期。 语言与运行环境：Python 3.11 + Windows PowerShell 5.1。 命名格式：snake_case 函数和变量，UPPER_SNAKE_CASE 常量。 文件目的：检查唯一监督器、租约、scheduler/watchdog PID、旧自动计划任务是否已退出运行链。 主要实现逻辑：读取监督器状态 → 查询 Windows 计划任务 → 统计进程 → 输出 PASS/FAIL。 方案优势：从外部观察真实运行
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(SERVICE_ROOT))

import session_supervisor as supervisor  # noqa: E402

AUTO_TASKS = ("NeuroBrainMaintenance", "NeuroBrainOutbox", "NeuroBrainScheduler")
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：打印并返回单项验收结果。 输入：检查名称、布尔结果和可审计细节。 输出：原样返回 `ok`，便于累计总结果。 副作用：仅写标准输出。 关键实现：失败细节截断到 500 字符，避免异常输出污染发布日志。
# 输入：`name`（str）、`ok`（bool）、`detail`，默认 `''`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `print`、`str`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, ok: bool, detail="") -> bool:
    """打印并返回单项验收结果。

    输入：检查名称、布尔结果和可审计细节。
    输出：原样返回 `ok`，便于累计总结果。
    副作用：仅写标准输出。
    关键实现：失败细节截断到 500 字符，避免异常输出污染发布日志。
    """
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(detail)[:500])
    return bool(ok)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `query_tasks`。
# 目的：读取 `NeuroBrain*` 计划任务名称和状态。 输入：无。 输出：字典列表；无任务时为空列表。 副作用：调用本机 PowerShell，只读任务计划服务。 关键实现：使用 ConvertTo-Json 保证名称、状态可结构化解析，兼容空结果。
# 输入：无显式参数。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `subprocess.run`、`(result.stdout or '').strip`、`json.loads`、`isinstance`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def query_tasks() -> list[dict]:
    """读取 `NeuroBrain*` 计划任务名称和状态。

    输入：无。
    输出：字典列表；无任务时为空列表。
    副作用：调用本机 PowerShell，只读任务计划服务。
    关键实现：使用 ConvertTo-Json 保证名称、状态可结构化解析，兼容空结果。
    """
    script = (
        "$tasks = Get-ScheduledTask -TaskName 'NeuroBrain*' -ErrorAction SilentlyContinue | "
        "Select-Object TaskName,@{n='State';e={[string]$_.State}}; "
        "$tasks | ConvertTo-Json -Compress -Depth 3"
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=20)
    text = (result.stdout or "").strip()
    if not text:
        return []
    value = json.loads(text)
    if isinstance(value, dict):
        return [value]
    return [row for row in value if isinstance(row, dict)]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `count_processes`。
# 目的：统计命令行匹配给定 PowerShell 通配片段的进程数。 输入：PowerShell `-like` 通配片段。 输出：匹配进程数量。 副作用：只读调用 Win32_Process。 关键实现：用单引号转义固定模式，统计 `Count`，避免返回完整命令行和敏感环境信息。
# 输入：`like_pattern`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `str(like_pattern).replace`、`str`、`subprocess.run`、`int`、`(result.stdout or '0').strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def count_processes(like_pattern: str) -> int:
    """统计命令行匹配给定 PowerShell 通配片段的进程数。

    输入：PowerShell `-like` 通配片段。
    输出：匹配进程数量。
    副作用：只读调用 Win32_Process。
    关键实现：用单引号转义固定模式，统计 `Count`，避免返回完整命令行和敏感环境信息。
    """
    safe = str(like_pattern).replace("'", "''")
    script = (
        "$n = @(Get-CimInstance Win32_Process | "
        f"Where-Object {{ $_.Name -eq 'python.exe' -and $_.CommandLine -like '{safe}' }}).Count; $n"
    )
    result = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=20)
    try:
        return int((result.stdout or "0").strip())
    except ValueError:
        return -1


# 定义说明：
# 注释版本：2026-12-16-v1
# 类型：函数 `check_launcher_job_isolation`。
# 目的：防止会话监督器启动器退回普通子进程方式，导致监督器随 MCP bridge 的作业对象一起被回收。
# 输入：无显式参数。
# 输出：启动器使用 Win32_Process.Create + ProcessStartupInformation 时返回 True。
# 副作用：只读启动脚本源码，不启动或修改任何进程。
# 关键实现：同时检查 WMI 创建方法标记与旧启动方式的关键命令行；注释可以说明历史原因，
# 真实可执行代码中不得再出现 `Start-Process -FilePath $python`。
def check_launcher_job_isolation() -> bool:
    """检查监督器启动脚本已采用脱离调用方作业对象的 Win32_Process.Create。"""
    launcher = SERVICE_ROOT / "start_session_supervisor_hidden.ps1"
    try:
        text = launcher.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    required = (
        "ClassName Win32_Process",
        "MethodName Create",
        "ProcessStartupInformation",
    )
    return all(marker in text for marker in required) and (
        "Start-Process -FilePath $python" not in text)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：执行完整只读生命周期验收。 输入：无。 输出：全部通过返回 0，否则返回 1。 副作用：读状态文件、计划任务和进程表，不修改系统状态。 关键实现：既检查“应有且唯一”的组件，也检查“不应存在”的旧自动任务。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `supervisor.status`、`checks.append`、`check`、`query_tasks`、`str(row.get('TaskName', '')).lower`、`str`、`row.get`、`name.lower` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """执行完整只读生命周期验收。

    输入：无。
    输出：全部通过返回 0，否则返回 1。
    副作用：读状态文件、计划任务和进程表，不修改系统状态。
    关键实现：既检查“应有且唯一”的组件，也检查“不应存在”的旧自动任务。
    """
    state = supervisor.status()
    checks = []
    checks.append(check(
        "唯一会话监督器在线", state["supervisor_alive"],
        f"pid={state['supervisor_pid']}"))
    checks.append(check(
        "存在活动 Codex 会话租约", state["active_lease_count"] >= 1,
        f"leases={state['active_lease_count']}"))
    checks.append(check(
        "共享 scheduler 在线", state["scheduler_alive"],
        f"pid={state['scheduler_pid']}"))
    checks.append(check(
        "共享 watchdog 在线", state["watchdog_alive"],
        f"pid={state['watchdog_pid']}"))

    tasks = query_tasks()
    by_name = {str(row.get("TaskName", "")).lower(): row for row in tasks}
    legacy_present = [name for name in AUTO_TASKS
                      if name.lower() in by_name]
    checks.append(check(
        "旧 Maintenance/Outbox/Scheduler 自动任务不存在",
        not legacy_present, f"present={legacy_present}"))
    watchdog_task = by_name.get("neurobrainwatchdog")
    checks.append(check(
        "人工恢复 watchdog 任务保持禁用或不存在",
        watchdog_task is None or str(watchdog_task.get("State", "")).lower() == "disabled",
        f"task={watchdog_task}"))

    # venv wrapper 与实际 Python 解释器会形成一对 Windows 进程，因此唯一逻辑实例
    # 正常表现为 1 或 2 个匹配进程；出现 3 个以上才说明监督器发生了重复。
    supervisor_count = count_processes("*session_supervisor.py*--run*")
    checks.append(check(
        "会话监督器进程唯一", 1 <= supervisor_count <= 2,
        f"count={supervisor_count}"))
    checks.append(check(
        "监督器启动器脱离调用方作业对象", check_launcher_job_isolation(),
        "Win32_Process.Create + ProcessStartupInformation"))
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
