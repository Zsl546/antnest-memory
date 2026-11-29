"""蚁巢本地常驻服务的 Codex MCP 启动桥。

运行在 MCP 服务进程内：检查本地服务、必要时唤醒独立守护进程，再把控制权交给
进程内的 orchestrator.mcp_server_guardian。不得写入 stdout（MCP JSON-RPC 通道），
诊断信息只写入日志文件。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢本地常驻服务的 Codex MCP 启动桥。 运行在 MCP 服务进程内：检查本地服务、必要时唤醒独立守护进程，再把控制权交给 进程内的 orchestrator.mcp_server_guardian。不得写入 stdout（MCP JSON-RPC 通道）， 诊断信息只写入日志文件。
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

from paths import MAIN_DB, PROJECT_ROOT, SERVICE_ROOT, VAULT

PORTS = (7687, 6333, 8888, 8765, 8001)
LOG_FILE = SERVICE_ROOT / "logs" / "codex_bridge.log"
DEVNULL = subprocess.DEVNULL
WATCHDOG_PID = SERVICE_ROOT / "pids" / "watchdog.pid"
MAINTENANCE_FLAG = SERVICE_ROOT / "pids" / "maintenance.lock"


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
# 目的：检查守护进程是否仍存活。 Windows 的 tasklist 在极少数句柄异常时可能给出空输出。先归一为空字符串， 可避免成员判断触发 TypeError，并让调用方安全地进入“需要重新拉起”的分支。
# 输入：`pid`（int）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `subprocess.check_output`、`isinstance`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def pid_alive(pid: int) -> bool:
    """检查守护进程是否仍存活。

    Windows 的 tasklist 在极少数句柄异常时可能给出空输出。先归一为空字符串，
    可避免成员判断触发 TypeError，并让调用方安全地进入“需要重新拉起”的分支。
    """
    if pid <= 0:
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            stderr=DEVNULL,
            timeout=5,
            text=True,
        )
        text = out if isinstance(out, str) else ""
        return str(pid) in text and "No tasks" not in text
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `daemon_running`。
# 目的：读取守护 PID 并验证进程，避免桥接重复拉起守护实例。
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `int`、`WATCHDOG_PID.read_text(encoding='ascii').strip`、`WATCHDOG_PID.read_text`、`pid_alive`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def daemon_running() -> bool:
    """读取守护 PID 并验证进程，避免桥接重复拉起守护实例。"""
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
def ensure_services() -> None:
    # 维护锁存在时由维护脚本独占服务生命周期，桥接层不得并发重启容器。
    if MAINTENANCE_FLAG.exists():
        log("maintenance.lock present; skipping service reconciliation")
        return
    if all_up():
        log("OK services already online")
        return

    # Wake the resident daemon immediately via a trigger file (no scheduler binary).
    log("DOWN detected, signalling local daemon")
    trigger = SERVICE_ROOT / "pids" / "check.now"
    try:
        trigger.parent.mkdir(parents=True, exist_ok=True)
        trigger.touch()
        log("trigger written")
    except OSError as exc:
        log("trigger failed: %s" % exc)

    # 守护已经存活时只发送唤醒触发，避免多实例竞争端口和 Docker 容器。
    if daemon_running():
        log("daemon already running; spawn skipped")
        return

    # Spawn a daemon only if none is running; single-instance guard handles duplicates.
    ps = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    try:
        subprocess.Popen(
            [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-File", str(SERVICE_ROOT / "watchdog.ps1"), "-Daemon"],
            stdout=DEVNULL, stderr=DEVNULL,
            creationflags=0x00000008 | 0x00000200,  # DETACHED | NEW_PROCESS_GROUP
            close_fds=True,
        )
        log("daemon spawn requested")
    except OSError as exc:
        log("daemon spawn failed: %s" % exc)

    deadline = time.time() + 75
    while time.time() < deadline:
        if all_up():
            log("OK services restored by local daemon")
            return
        time.sleep(2)

    log("WARN starting MCP anyway; unavailable engines degrade gracefully")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `ensure_services`、`log`、`os.environ.pop`、`os.environ.setdefault`、`str`、`os.environ.get`、`os.chdir`、`sys.path.insert` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级，然后循环处理，然后状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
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
    os.environ.setdefault("NEURO_DB_PATH", str(MAIN_DB))
    os.environ.setdefault("NEURO_VAULT_PATH", str(VAULT))
    os.environ.setdefault("NEURO_ENABLE_HINDSIGHT", "1")
    os.environ.setdefault("NEURO_ENABLE_LORE", "1")
    os.environ.setdefault("NEURO_ENABLE_MOS", "1")
    os.environ.setdefault("HINDSIGHT_URL", "http://127.0.0.1:8888")
    os.environ.setdefault("LORE_API_URL", "http://127.0.0.1:8765")
    if os.environ.get("LORE_API_KEY"):
        os.environ.setdefault("LORE_API_KEY", os.environ["LORE_API_KEY"])
    os.environ.setdefault("MOS_API_URL", "http://127.0.0.1:8001")

    os.chdir(str(PROJECT_ROOT))
    sys.path.insert(0, str(PROJECT_ROOT))

    from orchestrator.mcp_server_guardian import main as serve
    return serve()


if __name__ == "__main__":
    sys.exit(main())
