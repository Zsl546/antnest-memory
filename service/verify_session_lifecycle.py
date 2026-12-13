"""验证蚁巢依赖严格跟随 Codex 会话生命周期。

语言与运行环境：Python 3.11 + Windows PowerShell 5.1。
命名格式：snake_case 函数和变量，UPPER_SNAKE_CASE 常量。
文件目的：检查唯一监督器、租约、scheduler/watchdog PID、旧自动计划任务是否已退出运行链。
主要实现逻辑：读取监督器状态 → 查询 Windows 计划任务 → 统计进程 → 输出 PASS/FAIL。
方案优势：从外部观察真实运行态，不依赖代码自报；能捕获“计划任务又恢复”或“多会话重复拉起”。
只读边界：不启停服务、不写数据库、不修改计划任务。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Python 3.11，Windows 本地服务验证脚本。
# 命名格式：snake_case 函数/变量、UPPER_SNAKE_CASE 常量。
# 文件目的：为会话租约监督架构提供可重复的外部只读验收。
# 主要实现逻辑：状态文件与 Windows 任务/进程事实交叉核对。
# 方案优势：避免仅凭单元测试通过而遗漏实际计划任务或残留进程。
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


def check(name: str, ok: bool, detail="") -> bool:
    """打印并返回单项验收结果。

    输入：检查名称、布尔结果和可审计细节。
    输出：原样返回 `ok`，便于累计总结果。
    副作用：仅写标准输出。
    关键实现：失败细节截断到 500 字符，避免异常输出污染发布日志。
    """
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(detail)[:500])
    return bool(ok)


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
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
