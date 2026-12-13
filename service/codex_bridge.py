"""Codex MCP bootstrap for the local Neuro-Brain resident service.

Runs INSIDE the MCP server process: verify local services, wake the standalone
daemon if needed, then hand over to orchestrator.mcp_server_guardian in-process.
Never writes to stdout (MCP JSON-RPC channel); diagnostics go to a log file.
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：在 MCP 进程内登记会话租约、启动共享监督器并交接给守护版 MCP server。
# 主要实现逻辑：先加载依赖与符号，定义 7 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from session_supervisor import PROJECT_ROOT, SessionLease

SERVICE_ROOT = Path(__file__).resolve().parent
PORTS = (7687, 6333, 8888, 8765, 8001)
LOG_FILE = SERVICE_ROOT / "logs" / "codex_bridge.log"
PID_ROOT = SERVICE_ROOT / "pids"
MAINTENANCE_FLAG = PID_ROOT / "maintenance.lock"
WATCHDOG_PID = PID_ROOT / "watchdog.pid"
SUPERVISOR_PID = PID_ROOT / "session_supervisor.pid"
DEVNULL = subprocess.DEVNULL


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `log`。
# 目的：实现 `log` 对应的单一职责，供模块内或外部调用
# 输入：`msg`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `LOG_FILE.parent.mkdir`、`LOG_FILE.open`、`fh.write`、`time.strftime`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def log(msg: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `port_up`。
# 目的：实现 `port_up` 对应的单一职责，供模块内或外部调用
# 输入：`port`（int）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `socket.create_connection`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def port_up(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `all_up`。
# 目的：实现 `all_up` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `all`、`port_up`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def all_up() -> bool:
    return all(port_up(p) for p in PORTS)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `pid_alive`。
# 目的：实现 `pid_alive` 对应的单一职责，供模块内或外部调用
# 输入：`pid`（int）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `subprocess.check_output`、`isinstance`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            text=True,
            stderr=DEVNULL,
            timeout=5,
        )
        # Windows 子进程在极少数句柄异常时可能返回 None；先显式归一到字符串，
        # 否则成员判断会抛出“NoneType is not iterable”，阻断整个服务自愈流程。
        text = out if isinstance(out, str) else ""
        return str(pid) in text and "No tasks" not in text
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `daemon_running`。
# 目的：实现 `daemon_running` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `int`、`WATCHDOG_PID.read_text(encoding='ascii').strip`、`WATCHDOG_PID.read_text`、`pid_alive`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def daemon_running() -> bool:
    try:
        pid = int(WATCHDOG_PID.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return False
    return pid_alive(pid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_services`。
# 目的：实现 `ensure_services` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `MAINTENANCE_FLAG.exists`、`log`、`all_up`、`trigger.parent.mkdir`、`trigger.touch`、`daemon_running`、`subprocess.Popen`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后调用或断言，然后状态准备，然后异常处理或降级，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def supervisor_running() -> bool:
    """判断唯一会话监督器 PID 是否仍存活。

    输入：无。
    输出：存活为 True。
    副作用：只读 PID 文件并调用 tasklist。
    关键实现：PID 文件不存在或内容损坏都视为未运行，由启动器负责重新拉起。
    """
    try:
        return pid_alive(int(SUPERVISOR_PID.read_text(encoding="ascii").strip()))
    except (OSError, ValueError):
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_supervisor`。
# 目的：确保本机唯一的 Codex 会话监督器已经启动。 输入：无。 输出：监督器在等待窗口内存活则返回 True。 副作用：可能隐藏启动 `session_supervisor.py`。 关键实现：所有 MCP 桥接只申请租约并唤醒监督器，不再各自启动 watchdog/scheduler； 监督器内部再用命名互斥量消除并发 Codex 窗口的竞态。
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `supervisor_running`、`subprocess.run`、`str`、`log`、`time.time`、`time.sleep`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ensure_supervisor() -> bool:
    """确保本机唯一的 Codex 会话监督器已经启动。

    输入：无。
    输出：监督器在等待窗口内存活则返回 True。
    副作用：可能隐藏启动 `session_supervisor.py`。
    关键实现：所有 MCP 桥接只申请租约并唤醒监督器，不再各自启动 watchdog/scheduler；
    监督器内部再用命名互斥量消除并发 Codex 窗口的竞态。
    """
    if supervisor_running():
        return True
    powershell = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    launcher = SERVICE_ROOT / "start_session_supervisor_hidden.ps1"
    try:
        subprocess.run(
            [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-File", str(launcher)],
            stdout=DEVNULL, stderr=DEVNULL, timeout=20,
            creationflags=0x08000000, close_fds=True)
    except (OSError, subprocess.SubprocessError) as exc:
        log("supervisor launch failed: %s" % exc)
        return False
    deadline = time.time() + 15
    while time.time() < deadline:
        if supervisor_running():
            log("session supervisor is running")
            return True
        time.sleep(0.5)
    log("session supervisor start was not confirmed")
    return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_services`。
# 目的：等待会话监督器把本机依赖启动到可服务状态。 输入：无；调用前当前 bridge 必须已经登记租约。 输出：无返回值。 副作用：可能启动共享监督器并轮询五个本地端口。 关键实现：启动失败也继续进入 MCP 降级模式，不能让宿主的 Codex 因记忆服务故障无法启动。
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `MAINTENANCE_FLAG.exists`、`log`、`all_up`、`ensure_supervisor`、`time.time`、`time.sleep`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ensure_services() -> None:
    """等待会话监督器把本机依赖启动到可服务状态。

    输入：无；调用前当前 bridge 必须已经登记租约。
    输出：无返回值。
    副作用：可能启动共享监督器并轮询五个本地端口。
    关键实现：启动失败也继续进入 MCP 降级模式，不能让宿主的 Codex 因记忆服务故障无法启动。
    """
    if MAINTENANCE_FLAG.exists():
        log("maintenance.lock present; dependency reconciliation deferred to supervisor")
    if all_up():
        log("OK services already online")
        ensure_supervisor()
        return

    log("DOWN detected; requesting shared session supervisor")
    ensure_supervisor()
    deadline = time.time() + 90
    while time.time() < deadline:
        if all_up():
            log("OK services restored by Codex session supervisor")
            return
        time.sleep(2)
    log("WARN starting MCP anyway; unavailable engines degrade gracefully")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `ensure_services`、`log`、`os.environ.pop`、`os.environ.setdefault`、`str`、`os.chdir`、`sys.path.insert`、`start_background` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级，然后循环处理，然后状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    # 会话监督器由当前进程启动时会继承这个显式根路径，避免依赖发布源码中的个人绝对路径。
    os.environ["NEURO_PROJECT_ROOT"] = str(PROJECT_ROOT)
    # 先登记 Codex 会话租约：即使服务启动失败或 MCP 只短暂连接，监督器也能看到会话生命周期。
    # 正常退出由 atexit 删除租约；进程被强制结束时监督器用 bridge PID 失效立即识别。
    lease = SessionLease()
    try:
        lease.start()
    except Exception as exc:  # never block Codex startup on lease-file permission
        log("session lease registration failed: %r" % exc)
    try:
        ensure_services()
    except Exception as exc:  # never block Codex startup on a watchdog hiccup
        log("ensure_services exception: %r" % exc)

    # Local calls must bypass any system proxy.
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
        os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"
    os.environ["PYTHONUTF8"] = "1"

    os.environ.setdefault("PYTHONPATH", str(PROJECT_ROOT))
    os.environ.setdefault("NEURO_DB_PATH", str(PROJECT_ROOT / "data" / "memory.db"))
    os.environ.setdefault("NEURO_VAULT_PATH", str(PROJECT_ROOT / "obsidian-vault"))
    os.environ.setdefault("NEURO_LIBRARY_ROOT",
                          str(PROJECT_ROOT / "data" / "knowledge-base"))
    os.environ.setdefault("NEURO_ENABLE_HINDSIGHT", "1")
    os.environ.setdefault("NEURO_ENABLE_LORE", "1")
    os.environ.setdefault("NEURO_ENABLE_MOS", "1")
    os.environ.setdefault("HINDSIGHT_URL", "http://127.0.0.1:8888")
    os.environ.setdefault("LORE_API_URL", "http://127.0.0.1:8765")
    os.environ.setdefault("LORE_API_KEY", "")
    os.environ.setdefault("MOS_API_URL", "http://127.0.0.1:8001")
    os.environ.setdefault("NEURO_CYCLE_B_ON_OUTPUT", "1")
    os.environ.setdefault("NEURO_DISABLE_INPROCESS_MAINTENANCE", "1")

    os.chdir(str(PROJECT_ROOT))
    sys.path.insert(0, str(PROJECT_ROOT))

    # 本地自动维护：由配置开关决定是否启动；进程内单实例锁避免多 MCP 重复执行。
    try:
        from orchestrator.maintenance_worker import start_background
        start_background()
    except Exception as exc:
        log("maintenance worker startup failed: %r" % exc)

    from orchestrator.mcp_server_guardian import main as serve
    return serve()


if __name__ == "__main__":
    sys.exit(main())
