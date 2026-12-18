"""蚁巢 Codex 会话监督器。

语言与运行环境：Python 3.11，运行于 Windows PowerShell 启动的隐藏本地进程。
命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
文件目的：把 watchdog、scheduler、容器和 Docker Desktop 的生命周期严格绑定到活动 Codex 会话。
主要实现逻辑：各 codex_bridge.py 写入带心跳的会话租约；本进程用 Windows 命名互斥量保证全局
单实例；存在有效租约时启动并守护依赖，最后一个租约消失并经过短暂宽限后按相反顺序关闭依赖。
方案优势：相比系统计划任务和每个 MCP 进程各自拉起守护，租约模型可同时解决开机自启、重复
watchdog、最后会话无法收口和多窗口互相干扰；状态全部落盘，便于审计与故障恢复。
安全边界：只管理本项目固定 PID 文件、固定 Compose 项目和本机 Docker Desktop；发现其他
用户容器时保留 Docker 引擎，避免误伤外部工作负载。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢 Codex 会话监督器。 语言与运行环境：Python 3.11，运行于 Windows PowerShell 启动的隐藏本地进程。 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。 文件目的：把 watchdog、scheduler、容器和 Docker Desktop 的生命周期严格绑定到活动 Codex 会话。 主要实现逻辑：各 codex_bridge.py 写入带心跳的会话租约；本
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，定义 18 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import atexit
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SERVICE_ROOT = Path(__file__).resolve().parent


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `resolve_project_root`。
# 目的：解析蚁巢项目根目录，避免把本机用户名写进发布源码。 输入：无；依次读取环境变量、本地实例配置和包内相对目录。 输出：包含 `orchestrator` 的项目根路径。 副作用：只读环境变量、一个可选 JSON 和文件系统存在性。 关键实现：优先 `NEURO_PROJECT_ROOT`，其次由 `NEURO_DB_PATH`/`NEURO_VAULT_PAT
# 输入：无显式参数。
# 输出：返回类型声明为 `Path`。
# 副作用：函数体直接调用 `os.getenv('NEURO_PROJECT_ROOT', '').strip`、`os.getenv`、`candidates.append`、`Path`、`os.getenv('NEURO_DB_PATH', '').strip`、`Path(db_path).expanduser().resolve`、`Path(db_path).expanduser`、`os.getenv('NEURO_VAULT_PATH', '').strip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def resolve_project_root() -> Path:
    """解析蚁巢项目根目录，避免把本机用户名写进发布源码。

    输入：无；依次读取环境变量、本地实例配置和包内相对目录。
    输出：包含 `orchestrator` 的项目根路径。
    副作用：只读环境变量、一个可选 JSON 和文件系统存在性。
    关键实现：优先 `NEURO_PROJECT_ROOT`，其次由 `NEURO_DB_PATH`/`NEURO_VAULT_PATH`
    反推，再读取未入库的 `config.local.json`，最后兼容安装包的 `../app` 布局。
    优势：同一份源码可用于当前部署、GitHub 镜像和新安装目录，不泄漏个人绝对路径。
    """
    direct = os.getenv("NEURO_PROJECT_ROOT", "").strip()
    candidates: list[Path] = []
    if direct:
        candidates.append(Path(direct))
    db_path = os.getenv("NEURO_DB_PATH", "").strip()
    if db_path:
        candidates.append(Path(db_path).expanduser().resolve().parent.parent)
    vault_path = os.getenv("NEURO_VAULT_PATH", "").strip()
    if vault_path:
        candidates.append(Path(vault_path).expanduser().resolve().parent)
    local_config = SERVICE_ROOT / "config.local.json"
    if local_config.is_file():
        try:
            local = json.loads(local_config.read_text(encoding="utf-8"))
            if local.get("project_root"):
                candidates.append(Path(str(local["project_root"])))
        except (OSError, ValueError, TypeError):
            pass
    candidates.extend((SERVICE_ROOT.parent / "app", Path.cwd()))
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
            if (resolved / "orchestrator").is_dir():
                return resolved
        except OSError:
            continue
    raise RuntimeError(
        "无法解析蚁巢项目根目录；请设置 NEURO_PROJECT_ROOT 或创建 config.local.json")


PROJECT_ROOT = resolve_project_root()
PYTHON = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
LEASE_ROOT = SERVICE_ROOT / "leases"
PID_ROOT = SERVICE_ROOT / "pids"
LOG_ROOT = SERVICE_ROOT / "logs"
SUPERVISOR_PID = PID_ROOT / "session_supervisor.pid"
SCHEDULER_PID = PID_ROOT / "session_scheduler.pid"
WATCHDOG_PID = PID_ROOT / "watchdog.pid"
STATE_FILE = PID_ROOT / "session_supervisor_state.json"
SUPERVISOR_LOG = LOG_ROOT / "session_supervisor.log"
SUPERVISOR_STDOUT = LOG_ROOT / "session_supervisor.stdout.log"
SUPERVISOR_STDERR = LOG_ROOT / "session_supervisor.stderr.log"
SCHEDULER_STDOUT = LOG_ROOT / "session_scheduler.stdout.log"
SCHEDULER_STDERR = LOG_ROOT / "session_scheduler.stderr.log"
COMPOSE_FILE = PROJECT_ROOT / "docker" / "docker-compose.full.yml"
COMPOSE_PROJECT = "docker"
MUTEX_NAME = r"Global\AntNestMemorySessionSupervisor"
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
LEASE_HEARTBEAT_S = 10.0
LEASE_STALE_S = 45.0
SHUTDOWN_GRACE_S = 20.0
POLL_INTERVAL_S = 2.0
PORTS = (7687, 6333, 8888, 8765, 8001)
ERROR_ALREADY_EXISTS = 183


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `log`。
# 目的：追加一条统一格式监督日志。 输入：`message` 为不含换行的简短状态说明。 输出：无返回值。 副作用：写入 `logs/session_supervisor.log`。 关键实现：日志失败不阻断生命周期控制，权限或磁盘异常直接忽略并继续。
# 输入：`message`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `LOG_ROOT.mkdir`、`time.strftime`、`time.localtime`、`str`、`SUPERVISOR_LOG.open`、`handle.write`、`line.replace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def log(message: str) -> None:
    """追加一条统一格式监督日志。

    输入：`message` 为不含换行的简短状态说明。
    输出：无返回值。
    副作用：写入 `logs/session_supervisor.log`。
    关键实现：日志失败不阻断生命周期控制，权限或磁盘异常直接忽略并继续。
    """
    try:
        LOG_ROOT.mkdir(parents=True, exist_ok=True)
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ", time.localtime()) + str(message)
        with SUPERVISOR_LOG.open("a", encoding="utf-8") as handle:
            handle.write(line.replace("\n", " ")[:2000] + "\n")
    except OSError:
        pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_atomic_json`。
# 目的：以原子替换方式写入 JSON 状态文件。 输入：目标路径和可序列化字典。 输出：无返回值。 副作用：在目标目录创建临时文件并原子替换目标。 关键实现：进程在其他读者访问时不会看到半截 JSON；临时文件使用固定同目录，保证同卷替换。
# 输入：`path`（Path）、`data`（dict[str, Any]）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `path.parent.mkdir`、`path.with_name`、`uuid.uuid4`、`temp.write_text`、`json.dumps`、`os.replace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _atomic_json(path: Path, data: dict[str, Any]) -> None:
    """以原子替换方式写入 JSON 状态文件。

    输入：目标路径和可序列化字典。
    输出：无返回值。
    副作用：在目标目录创建临时文件并原子替换目标。
    关键实现：进程在其他读者访问时不会看到半截 JSON；临时文件使用固定同目录，保证同卷替换。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_read_json`。
# 目的：读取 JSON 对象，任何格式或 IO 错误均返回 None。 输入：`path` 目标文件。 输出：字典或 None。 副作用：只读文件系统。 关键实现：租约和监督状态可能被异常退出截断，读取侧必须容错而不能阻塞主循环。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `dict[str, Any] | None`。
# 副作用：函数体直接调用 `json.loads`、`path.read_text`、`isinstance`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _read_json(path: Path) -> dict[str, Any] | None:
    """读取 JSON 对象，任何格式或 IO 错误均返回 None。

    输入：`path` 目标文件。
    输出：字典或 None。
    副作用：只读文件系统。
    关键实现：租约和监督状态可能被异常退出截断，读取侧必须容错而不能阻塞主循环。
    """
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, TypeError):
        return None


# 定义说明：
# 注释版本：2026-12-16-v1
# 类型：函数 `pid_alive`。
# 目的：判断 PID 是否仍是一个存活进程。 输入：整数 PID。 输出：存活为 True，否则 False。 副作用：只查询目标进程只读句柄，不修改目标进程。 关键实现：Windows 使用 OpenProcess + GetExitCodeProcess，避免 tasklist 本地化/编码问题导致的误判。
# 输入：`pid`（int）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `int`、`subprocess.run`、`(result.stdout or '').lower`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def pid_alive(pid: int) -> bool:
    """判断 PID 是否仍是一个存活进程。

    输入：整数 PID。
    输出：存活为 True，否则 False。
    副作用：只打开并查询目标进程的只读句柄，不修改目标进程。
    关键实现：Windows 下使用 OpenProcess + GetExitCodeProcess，避免解析 tasklist 的本地化文本；
    非 Windows 平台退回 os.kill(pid, 0)。越界或不可访问的 PID 统一返回 False。
    """
    if int(pid) <= 0:
        return False
    if os.name == "nt":
        handle = None
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = [
                ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            # PROCESS_QUERY_LIMITED_INFORMATION 只申请查询退出码所需的最小权限。
            handle = kernel32.OpenProcess(0x1000, 0, int(pid))
            if not handle:
                return False
            exit_code = ctypes.c_ulong()
            kernel32.GetExitCodeProcess.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return int(exit_code.value) == 259  # STILL_ACTIVE
        except (OSError, ValueError, AttributeError):
            return False
        finally:
            if handle:
                try:
                    ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
                except (OSError, AttributeError):
                    pass
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


# 定义说明：
# 注释版本：2026-12-16-v1
# 类型：函数 `_redirect_runtime_streams`。
# 目的：把脱离桥接进程后启动的监督器标准输出和标准错误追加到固定日志文件。
# 输入：无显式参数。
# 输出：无返回值。
# 副作用：以追加方式打开两个日志文件并替换当前进程的 sys.stdout / sys.stderr。
# 关键实现：WMI/CIM 创建进程时不再有 PowerShell 的文件重定向，因此由 Python 进程自己打开日志；
# 打开失败时保持原有流不变，不因为日志不可写而阻断服务监督。
def _redirect_runtime_streams() -> None:
    """把独立监督器的 stdout/stderr 重定向到固定日志文件。"""
    try:
        LOG_ROOT.mkdir(parents=True, exist_ok=True)
        stdout_handle = SUPERVISOR_STDOUT.open(
            "a", encoding="utf-8", buffering=1)
        stderr_handle = SUPERVISOR_STDERR.open(
            "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    sys.stdout = stdout_handle
    sys.stderr = stderr_handle


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_lease_is_active`。
# 目的：验证一条租约是否代表仍在运行的 Codex 桥接会话。 输入：租约字典和当前 epoch 秒。 输出：有效为 True。 副作用：无。 关键实现：常规桥接要求 PID 存活且心跳新鲜；迁移租约允许 PID=0，以 Codex 父进程存活为准。
# 输入：`data`（dict[str, Any]）、`now`（float）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `int`、`data.get`、`float`、`pid_alive`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _lease_is_active(data: dict[str, Any], now: float) -> bool:
    """验证一条租约是否代表仍在运行的 Codex 桥接会话。

    输入：租约字典和当前 epoch 秒。
    输出：有效为 True。
    副作用：无。
    关键实现：常规桥接要求 PID 存活且心跳新鲜；迁移租约允许 PID=0，以 Codex 父进程存活为准。
    """
    try:
        bridge_pid = int(data.get("bridge_pid", 0))
        parent_pid = int(data.get("parent_pid", 0))
        heartbeat = float(data.get("heartbeat_at", 0.0))
        if bridge_pid > 0:
            return pid_alive(bridge_pid) and now - heartbeat <= LEASE_STALE_S
        if parent_pid > 0:
            return pid_alive(parent_pid)
    except (TypeError, ValueError):
        return False
    return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_active_leases`。
# 目的：枚举当前有效会话租约并清理失效文件。 输入：`clean_stale` 控制是否删除失效租约。 输出：有效租约列表，按开始时间排序。 副作用：可能删除 `leases/*.json` 中的失效文件。 关键实现：租约文件名与内部 `lease_id` 绑定；删除前再次验证，避免误删刚写入的并发租约。
# 输入：关键字参数 `clean_stale`（bool），默认 `True`。
# 输出：返回类型声明为 `list[dict[str, Any]]`。
# 副作用：函数体直接调用 `LEASE_ROOT.mkdir`、`time.time`、`sorted`、`LEASE_ROOT.glob`、`_read_json`、`_lease_is_active`、`str`、`active.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_active_leases(*, clean_stale: bool = True) -> list[dict[str, Any]]:
    """枚举当前有效会话租约并清理失效文件。

    输入：`clean_stale` 控制是否删除失效租约。
    输出：有效租约列表，按开始时间排序。
    副作用：可能删除 `leases/*.json` 中的失效文件。
    关键实现：租约文件名与内部 `lease_id` 绑定；删除前再次验证，避免误删刚写入的并发租约。
    """
    LEASE_ROOT.mkdir(parents=True, exist_ok=True)
    now = time.time()
    active: list[dict[str, Any]] = []
    for path in sorted(LEASE_ROOT.glob("*.json")):
        data = _read_json(path)
        if data is not None and _lease_is_active(data, now):
            data["_path"] = str(path)
            active.append(data)
        elif clean_stale:
            try:
                path.unlink(missing_ok=True)
                log(f"LEASE stale removed file={path.name}")
            except OSError:
                pass
    active.sort(key=lambda item: float(item.get("created_at", 0.0)))
    return active


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SessionLease`。
# 目的：一个 MCP 桥接进程持有的 Codex 会话租约。 实例由 `codex_bridge.py` 创建；后台线程每次续约 10 秒，进程正常退出时由 `stop()` 删除文件，异常退出时由监督器通过 PID 与心跳判失效。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `uuid.uuid4`、`int`、`os.getpid`、`os.getppid`、`threading.Event`、`time.time`、`getattr`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class SessionLease:
    """一个 MCP 桥接进程持有的 Codex 会话租约。

    实例由 `codex_bridge.py` 创建；后台线程每次续约 10 秒，进程正常退出时由
    `stop()` 删除文件，异常退出时由监督器通过 PID 与心跳判失效。
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化租约身份，不立即写文件。 输入：可选会话标识、桥接 PID、Codex 父进程 PID。 输出：构造实例。 副作用：仅创建内存事件和线程句柄。 关键实现：默认 PID 从当前进程和父进程读取，调用方可显式注入以支持测试。
    # 输入：实例自身、关键字参数 `session_id`（str | None），默认 `None`、关键字参数 `bridge_pid`（int | None），默认 `None`、关键字参数 `parent_pid`（int | None），默认 `None`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `uuid.uuid4`、`int`、`os.getpid`、`os.getppid`、`threading.Event`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, *, session_id: str | None = None,
                 bridge_pid: int | None = None,
                 parent_pid: int | None = None) -> None:
        """初始化租约身份，不立即写文件。

        输入：可选会话标识、桥接 PID、Codex 父进程 PID。
        输出：构造实例。
        副作用：仅创建内存事件和线程句柄。
        关键实现：默认 PID 从当前进程和父进程读取，调用方可显式注入以支持测试。
        """
        self.session_id = session_id or uuid.uuid4().hex
        self.bridge_pid = int(os.getpid() if bridge_pid is None else bridge_pid)
        self.parent_pid = int(os.getppid() if parent_pid is None else parent_pid)
        self.path = LEASE_ROOT / f"{self.session_id}.json"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._registered = False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_payload`。
    # 目的：构造当前租约快照。 输入：实例状态。 输出：可序列化字典。 副作用：无。 关键实现：每次续约都刷新 `heartbeat_at`，并保留创建时间供审计排序。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict[str, Any]`。
    # 副作用：函数体直接调用 `time.time`、`getattr`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _payload(self) -> dict[str, Any]:
        """构造当前租约快照。

        输入：实例状态。
        输出：可序列化字典。
        副作用：无。
        关键实现：每次续约都刷新 `heartbeat_at`，并保留创建时间供审计排序。
        """
        now = time.time()
        return {
            "lease_id": self.session_id,
            "bridge_pid": self.bridge_pid,
            "parent_pid": self.parent_pid,
            "created_at": getattr(self, "_created_at", now),
            "heartbeat_at": now,
            "service_root": str(SERVICE_ROOT),
            "schema": 1,
        }

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `start`。
    # 目的：登记租约并启动后台心跳线程。 输入：无。 输出：无返回值。 副作用：创建租约 JSON，启动 daemon 心跳线程，并注册退出清理。 关键实现：重复调用幂等；心跳线程异常只停止续约，不影响 MCP 主服务。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `time.time`、`_atomic_json`、`self._payload`、`atexit.register`、`threading.Thread`、`self._thread.start`、`log`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def start(self) -> None:
        """登记租约并启动后台心跳线程。

        输入：无。
        输出：无返回值。
        副作用：创建租约 JSON，启动 daemon 心跳线程，并注册退出清理。
        关键实现：重复调用幂等；心跳线程异常只停止续约，不影响 MCP 主服务。
        """
        if self._registered:
            return
        self._created_at = time.time()
        _atomic_json(self.path, self._payload())
        self._registered = True
        atexit.register(self.stop)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `heartbeat`。
        # 目的：周期性刷新租约心跳，直到 stop 事件被设置。
        # 输入：无显式参数。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `self._stop.wait`、`_atomic_json`、`self._payload`、`log`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def heartbeat() -> None:
            """周期性刷新租约心跳，直到 stop 事件被设置。"""
            while not self._stop.wait(LEASE_HEARTBEAT_S):
                try:
                    _atomic_json(self.path, self._payload())
                except OSError as exc:
                    log(f"LEASE heartbeat failed pid={self.bridge_pid}: {exc}")

        self._thread = threading.Thread(
            target=heartbeat, name="antnest-session-lease", daemon=True)
        self._thread.start()
        log(f"LEASE registered id={self.session_id} bridge={self.bridge_pid} "
            f"parent={self.parent_pid}")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stop`。
    # 目的：停止心跳并删除租约。 输入：无。 输出：无返回值。 副作用：停止线程并删除对应 JSON。 关键实现：幂等且吞掉退出阶段的文件异常；删除后监督器会在宽限期后关闭依赖。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self._stop.set`、`self._thread.is_alive`、`self._thread.join`、`self.path.unlink`、`log`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stop(self) -> None:
        """停止心跳并删除租约。

        输入：无。
        输出：无返回值。
        副作用：停止线程并删除对应 JSON。
        关键实现：幂等且吞掉退出阶段的文件异常；删除后监督器会在宽限期后关闭依赖。
        """
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._registered:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
            self._registered = False
            log(f"LEASE released id={self.session_id} bridge={self.bridge_pid}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SupervisorMutex`。
# 目的：Windows 全局命名互斥量封装。 该类保证机器上最多只有一个活动监督器。其他 Codex 会话启动的新实例会立即退出， 由已有监督器统一管理共享依赖。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `kernel32.CreateMutexW`、`kernel32.GetLastError`、`kernel32.CloseHandle`、`ctypes.windll.kernel32.CloseHandle`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class SupervisorMutex:
    """Windows 全局命名互斥量封装。

    该类保证机器上最多只有一个活动监督器。其他 Codex 会话启动的新实例会立即退出，
    由已有监督器统一管理共享依赖。
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化空互斥量句柄。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self) -> None:
        """初始化空互斥量句柄。"""
        self.handle: int | None = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `acquire`。
    # 目的：尝试取得全局单实例锁。 输入：无。 输出：取得锁为 True，已有实例为 False。 副作用：创建或打开 Windows 命名互斥量。 关键实现：GetLastError=183 表示同名互斥量已存在，必须在创建后立刻关闭本地句柄。
    # 输入：实例自身。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `kernel32.CreateMutexW`、`kernel32.GetLastError`、`kernel32.CloseHandle`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def acquire(self) -> bool:
        """尝试取得全局单实例锁。

        输入：无。
        输出：取得锁为 True，已有实例为 False。
        副作用：创建或打开 Windows 命名互斥量。
        关键实现：GetLastError=183 表示同名互斥量已存在，必须在创建后立刻关闭本地句柄。
        """
        if os.name != "nt":
            return True
        kernel32 = ctypes.windll.kernel32
        self.handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not self.handle:
            return False
        if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(self.handle)
            self.handle = None
            return False
        return True

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `release`。
    # 目的：释放互斥量句柄。 输入：无。 输出：无。 副作用：关闭 kernel32 句柄。 关键实现：仅释放本实例持有的句柄，重复调用安全。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `ctypes.windll.kernel32.CloseHandle`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def release(self) -> None:
        """释放互斥量句柄。

        输入：无。
        输出：无。
        副作用：关闭 kernel32 句柄。
        关键实现：仅释放本实例持有的句柄，重复调用安全。
        """
        if os.name == "nt" and self.handle:
            ctypes.windll.kernel32.CloseHandle(self.handle)
            self.handle = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_pid_from_file`。
# 目的：读取 PID 文件。 输入：PID 文件路径。 输出：有效整数 PID 或 0。 副作用：只读文件系统。 关键实现：统一处理空文件和历史遗留的非数字内容。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `int`、`path.read_text(encoding='ascii').strip`、`path.read_text`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _pid_from_file(path: Path) -> int:
    """读取 PID 文件。

    输入：PID 文件路径。
    输出：有效整数 PID 或 0。
    副作用：只读文件系统。
    关键实现：统一处理空文件和历史遗留的非数字内容。
    """
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_watchdog`。
# 目的：确保本项目 watchdog 正在运行。 输入：无。 输出：已有或成功启动返回 True。 副作用：可能通过隐藏 PowerShell 启动 `watchdog.ps1 -Daemon`。 关键实现：先检查固定 PID 文件，只有明确失效才启动；watchdog 自身仍保留互斥量二重保护。
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `_pid_from_file`、`pid_alive`、`launcher.exists`、`log`、`Path`、`dict`、`str`、`subprocess.run` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ensure_watchdog() -> bool:
    """确保本项目 watchdog 正在运行。

    输入：无。
    输出：已有或成功启动返回 True。
    副作用：可能通过隐藏 PowerShell 启动 `watchdog.ps1 -Daemon`。
    关键实现：先检查固定 PID 文件，只有明确失效才启动；watchdog 自身仍保留互斥量二重保护。
    """
    pid = _pid_from_file(WATCHDOG_PID)
    if pid_alive(pid):
        return True
    launcher = SERVICE_ROOT / "start_watchdog_hidden.ps1"
    if not launcher.exists():
        log(f"WATCHDOG launcher missing: {launcher}")
        return False
    powershell = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    env = dict(os.environ)
    env["NEURO_REQUIRE_SESSION_LEASE"] = "1"
    env["NEURO_SESSION_LEASE_DIR"] = str(LEASE_ROOT)
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-File", str(launcher)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=20, env=env, cwd=str(SERVICE_ROOT),
            creationflags=CREATE_NO_WINDOW)
        deadline = time.time() + 10
        while time.time() < deadline:
            pid = _pid_from_file(WATCHDOG_PID)
            if pid_alive(pid):
                log(f"WATCHDOG started pid={pid}")
                return True
            time.sleep(0.5)
        log(f"WATCHDOG launch not confirmed rc={result.returncode}")
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"WATCHDOG launch failed: {exc}")
    return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_scheduler`。
# 目的：确保唯一 scheduler 常驻进程正在运行。 输入：无。 输出：已有或成功启动返回 True。 副作用：启动项目虚拟环境中的 `orchestrator.scheduler --forever` 并写 PID。 关键实现：环境注入租约要求，使 scheduler 即使脱离监督器也会在租约消失后自行退出。
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `_pid_from_file`、`pid_alive`、`PYTHON.exists`、`log`、`LOG_ROOT.mkdir`、`dict`、`env.update`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ensure_scheduler() -> bool:
    """确保唯一 scheduler 常驻进程正在运行。

    输入：无。
    输出：已有或成功启动返回 True。
    副作用：启动项目虚拟环境中的 `orchestrator.scheduler --forever` 并写 PID。
    关键实现：环境注入租约要求，使 scheduler 即使脱离监督器也会在租约消失后自行退出。
    """
    pid = _pid_from_file(SCHEDULER_PID)
    if pid_alive(pid):
        return True
    if not PYTHON.exists():
        log(f"SCHEDULER python missing: {PYTHON}")
        return False
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(PROJECT_ROOT),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NEURO_DB_PATH": str(PROJECT_ROOT / "data" / "memory.db"),
        "NEURO_VAULT_PATH": str(PROJECT_ROOT / "obsidian-vault"),
        "NEURO_LIBRARY_ROOT": str(PROJECT_ROOT / "data" / "knowledge-base"),
        "NEURO_ENABLE_HINDSIGHT": "1",
        "NEURO_ENABLE_LORE": "1",
        "NEURO_ENABLE_MOS": "1",
        "NEURO_CYCLE_B_ON_OUTPUT": "1",
        "NEURO_REQUIRE_SESSION_LEASE": "1",
        "NEURO_SESSION_LEASE_DIR": str(LEASE_ROOT),
        "NO_PROXY": "*",
    })
    try:
        with SCHEDULER_STDOUT.open("ab") as stdout, SCHEDULER_STDERR.open("ab") as stderr:
            process = subprocess.Popen(
                [str(PYTHON), "-m", "orchestrator.scheduler", "--forever"],
                cwd=str(PROJECT_ROOT), env=env, stdin=subprocess.DEVNULL,
                stdout=stdout, stderr=stderr,
                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        SCHEDULER_PID.write_text(str(process.pid), encoding="ascii")
        log(f"SCHEDULER started pid={process.pid}")
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log(f"SCHEDULER start failed: {exc}")
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ports_ready`。
# 目的：检查蚁巢五个固定本地端口是否全部可连接。 输入：单端口连接超时秒数。 输出：全部监听返回 True。 副作用：建立并立即关闭本机回环 TCP 连接。 关键实现：scheduler 延后到引擎可服务后启动，避免启动早期把可恢复投递误记为失败。 优势：仅探测端口，不调用引擎业务接口，不写数据库，也不会触发额外模型请求。
# 输入：`timeout_s`（float），默认 `0.35`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `socket.create_connection`、`int`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ports_ready(timeout_s: float = 0.35) -> bool:
    """检查蚁巢五个固定本地端口是否全部可连接。

    输入：单端口连接超时秒数。
    输出：全部监听返回 True。
    副作用：建立并立即关闭本机回环 TCP 连接。
    关键实现：scheduler 延后到引擎可服务后启动，避免启动早期把可恢复投递误记为失败。
    优势：仅探测端口，不调用引擎业务接口，不写数据库，也不会触发额外模型请求。
    """
    try:
        for port in PORTS:
            with socket.create_connection(("127.0.0.1", int(port)),
                                          timeout=float(timeout_s)):
                pass
        return True
    except OSError:
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_stop_owned_process`。
# 目的：停止监督器拥有的进程树并删除 PID 文件。 输入：PID 文件、标签和等待秒数。 输出：无返回值。 副作用：调用 `taskkill /T /F` 终止固定 PID 及其子进程。 关键实现：只终止监督器自己记录的 PID，先校验存活，再以树形结束 venv 包装器和实际解释器。
# 输入：`pid_file`（Path）、`label`（str）、关键字参数 `timeout_s`（float），默认 `15.0`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `_pid_from_file`、`pid_alive`、`subprocess.run`、`str`、`max`、`float`、`log`、`pid_file.unlink`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _stop_owned_process(pid_file: Path, label: str, *, timeout_s: float = 15.0) -> None:
    """停止监督器拥有的进程树并删除 PID 文件。

    输入：PID 文件、标签和等待秒数。
    输出：无返回值。
    副作用：调用 `taskkill /T /F` 终止固定 PID 及其子进程。
    关键实现：只终止监督器自己记录的 PID，先校验存活，再以树形结束 venv 包装器和实际解释器。
    """
    pid = _pid_from_file(pid_file)
    if pid_alive(pid):
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True, timeout=max(2.0, float(timeout_s)),
                creationflags=CREATE_NO_WINDOW)
            log(f"{label} stopped pid={pid}")
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"{label} stop failed pid={pid}: {exc}")
    try:
        pid_file.unlink(missing_ok=True)
    except OSError:
        pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_run_docker`。
# 目的：执行固定 Docker CLI 命令。 输入：参数列表和超时秒数。 输出：CompletedProcess。 副作用：调用本机 Docker Desktop CLI。 关键实现：所有命令禁用窗口并设硬超时；Docker 挂起时不会阻塞监督器无限等待。
# 输入：`args`（list[str]）、关键字参数 `timeout`（int），默认 `90`。
# 输出：返回类型声明为 `subprocess.CompletedProcess`。
# 副作用：函数体直接调用 `shutil.which`、`FileNotFoundError`、`subprocess.run`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _run_docker(args: list[str], *, timeout: int = 90) -> subprocess.CompletedProcess:
    """执行固定 Docker CLI 命令。

    输入：参数列表和超时秒数。
    输出：CompletedProcess。
    副作用：调用本机 Docker Desktop CLI。
    关键实现：所有命令禁用窗口并设硬超时；Docker 挂起时不会阻塞监督器无限等待。
    """
    docker = shutil.which("docker")
    if not docker:
        raise FileNotFoundError("docker.exe not found")
    return subprocess.run(
        [docker] + args, capture_output=True, text=True, timeout=timeout,
        creationflags=CREATE_NO_WINDOW)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stop_dependencies`。
# 目的：按安全顺序关闭 scheduler、watchdog、容器和必要的 Docker Desktop。 输入：无。 输出：无返回值。 副作用：终止本项目自有进程、停止 Compose 服务，并可能关闭 Docker Desktop。 关键实现：必须先停 watchdog，避免它重新拉起容器；最后仅在没有其他运行容器时关闭 Docker， 以保护用户明确存在的其他
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `_stop_owned_process`、`time.sleep`、`COMPOSE_FILE.exists`、`_run_docker`、`str`、`log`、`(result.stderr or '').strip`、`line.strip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stop_dependencies() -> None:
    """按安全顺序关闭 scheduler、watchdog、容器和必要的 Docker Desktop。

    输入：无。
    输出：无返回值。
    副作用：终止本项目自有进程、停止 Compose 服务，并可能关闭 Docker Desktop。
    关键实现：必须先停 watchdog，避免它重新拉起容器；最后仅在没有其他运行容器时关闭 Docker，
    以保护用户明确存在的其他工作负载。
    """
    _stop_owned_process(SCHEDULER_PID, "SCHEDULER")
    _stop_owned_process(WATCHDOG_PID, "WATCHDOG")
    time.sleep(1.0)
    if COMPOSE_FILE.exists():
        try:
            result = _run_docker(
                ["compose", "-p", COMPOSE_PROJECT, "-f", str(COMPOSE_FILE), "stop"],
                timeout=120)
            log(f"DOCKER compose stop rc={result.returncode} "
                f"stderr={(result.stderr or '').strip()[:300]}")
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"DOCKER compose stop failed: {exc}")

        try:
            running = _run_docker(["ps", "--format", "{{.Names}}"], timeout=30)
            names = [line.strip() for line in (running.stdout or "").splitlines()
                     if line.strip()]
            if names:
                log("DOCKER desktop stop skipped; other containers remain: "
                    + ",".join(names[:10]))
            else:
                stopped = _run_docker(["desktop", "stop"], timeout=90)
                log(f"DOCKER desktop stop rc={stopped.returncode} "
                    f"stderr={(stopped.stderr or '').strip()[:300]}")
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"DOCKER desktop stop failed: {exc}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_state_snapshot`。
# 目的：构造监督器可审计状态快照。 输入：有效租约列表。 输出：状态字典。 副作用：无。 关键实现：只记录 PID、租约 ID 与时间，不记录记忆内容、环境变量或密钥。
# 输入：`active`（list[dict[str, Any]]）。
# 输出：返回类型声明为 `dict[str, Any]`。
# 副作用：函数体直接调用 `time.time`、`os.getpid`、`len`、`item.get`、`_pid_from_file`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _state_snapshot(active: list[dict[str, Any]]) -> dict[str, Any]:
    """构造监督器可审计状态快照。

    输入：有效租约列表。
    输出：状态字典。
    副作用：无。
    关键实现：只记录 PID、租约 ID 与时间，不记录记忆内容、环境变量或密钥。
    """
    return {
        "schema": 1,
        "updated_at": time.time(),
        "supervisor_pid": os.getpid(),
        "active_lease_count": len(active),
        "leases": [
            {key: item.get(key) for key in
             ("lease_id", "bridge_pid", "parent_pid", "created_at", "heartbeat_at")}
            for item in active
        ],
        "scheduler_pid": _pid_from_file(SCHEDULER_PID),
        "watchdog_pid": _pid_from_file(WATCHDOG_PID),
        "require_session_lease": True,
        "shutdown_grace_s": SHUTDOWN_GRACE_S,
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_supervisor`。
# 目的：运行全局唯一监督器主循环。 输入：无；通过固定目录读取租约。 输出：进程退出码，已有实例时返回 0。 副作用：创建/删除 PID 与状态文件，启动和停止本机依赖。 关键实现：有租约时持续校准依赖；无租约先保留 20 秒重连宽限，再执行完整关闭并退出。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `SupervisorMutex`、`mutex.acquire`、`log`、`PID_ROOT.mkdir`、`SUPERVISOR_PID.write_text`、`str`、`os.getpid`、`_atomic_json` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run_supervisor() -> int:
    """运行全局唯一监督器主循环。

    输入：无；通过固定目录读取租约。
    输出：进程退出码，已有实例时返回 0。
    副作用：创建/删除 PID 与状态文件，启动和停止本机依赖。
    关键实现：有租约时持续校准依赖；无租约先保留 20 秒重连宽限，再执行完整关闭并退出。
    """
    # WMI/CIM 只负责创建脱离作业对象的进程，不会像 PowerShell 重定向那样挂接标准输出文件；
    # 因此在进入主循环前先由监督器自己接管 stdout/stderr，确保异常回溯仍能写入固定日志。
    _redirect_runtime_streams()
    mutex = SupervisorMutex()
    if not mutex.acquire():
        log("SUPERVISOR duplicate instance exited")
        return 0
    PID_ROOT.mkdir(parents=True, exist_ok=True)
    SUPERVISOR_PID.write_text(str(os.getpid()), encoding="ascii")
    _atomic_json(STATE_FILE, _state_snapshot(list_active_leases()))
    log(f"SUPERVISOR started pid={os.getpid()}")
    last_active_count = -1
    no_sessions_since: float | None = None
    dependency_wait_since: float | None = None
    try:
        while True:
            active = list_active_leases()
            if len(active) != last_active_count:
                log(f"SUPERVISOR active_leases={len(active)} "
                    f"ids={','.join(str(x.get('lease_id'))[:8] for x in active)}")
                last_active_count = len(active)
            if active:
                no_sessions_since = None
                ensure_watchdog()
                now = time.time()
                if ports_ready():
                    dependency_wait_since = None
                    ensure_scheduler()
                else:
                    if dependency_wait_since is None:
                        dependency_wait_since = now
                        log("SCHEDULER waiting for five service ports")
                    # 引擎异常时仍允许 60 秒后启动 scheduler，让本地维护继续工作；
                    # outbox 会按既有退避策略重试，不会因为短暂启动竞态丢失数据。
                    if now - dependency_wait_since >= 60.0:
                        ensure_scheduler()
            else:
                dependency_wait_since = None
                if no_sessions_since is None:
                    no_sessions_since = time.time()
                if time.time() - no_sessions_since >= SHUTDOWN_GRACE_S:
                    log("SUPERVISOR no active Codex lease; shutting down dependencies")
                    stop_dependencies()
                    break
            _atomic_json(STATE_FILE, _state_snapshot(active))
            time.sleep(POLL_INTERVAL_S)
    except KeyboardInterrupt:
        log("SUPERVISOR interrupted; dependencies will follow lease expiry")
    finally:
        try:
            SUPERVISOR_PID.unlink(missing_ok=True)
        except OSError:
            pass
        mutex.release()
        log("SUPERVISOR exited")
    return 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `status`。
# 目的：返回当前租约、PID 和最近状态快照。 输入：无。 输出：适合人工与脚本检查的 JSON 字典。 副作用：清理失效租约文件，不启停依赖。 关键实现：即使监督器未运行也可查询，便于安装和回归判断是否满足生命周期约束。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict[str, Any]`。
# 副作用：函数体直接调用 `list_active_leases`、`_pid_from_file`、`pid_alive`、`len`、`_read_json`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def status() -> dict[str, Any]:
    """返回当前租约、PID 和最近状态快照。

    输入：无。
    输出：适合人工与脚本检查的 JSON 字典。
    副作用：清理失效租约文件，不启停依赖。
    关键实现：即使监督器未运行也可查询，便于安装和回归判断是否满足生命周期约束。
    """
    active = list_active_leases()
    return {
        "supervisor_pid": _pid_from_file(SUPERVISOR_PID),
        "supervisor_alive": pid_alive(_pid_from_file(SUPERVISOR_PID)),
        "active_lease_count": len(active),
        "leases": active,
        "scheduler_pid": _pid_from_file(SCHEDULER_PID),
        "scheduler_alive": pid_alive(_pid_from_file(SCHEDULER_PID)),
        "watchdog_pid": _pid_from_file(WATCHDOG_PID),
        "watchdog_alive": pid_alive(_pid_from_file(WATCHDOG_PID)),
        "state": _read_json(STATE_FILE) or {},
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：解析命令行并执行监督、状态或迁移租约操作。 输入：命令行参数。 输出：退出码。 副作用：由 `status/run/register-legacy` 子命令决定。 关键实现：默认无参数等同于 run，兼容隐藏启动器；状态命令只读并做安全失效清理。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`、`print`、`json.dumps`、`status`、`int`、`os.getppid` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """解析命令行并执行监督、状态或迁移租约操作。

    输入：命令行参数。
    输出：退出码。
    副作用：由 `status/run/register-legacy` 子命令决定。
    关键实现：默认无参数等同于 run，兼容隐藏启动器；状态命令只读并做安全失效清理。
    """
    parser = argparse.ArgumentParser(prog="antnest-session-supervisor")
    parser.add_argument(
        "--status", action="store_true", help="输出当前监督器与会话租约状态")
    parser.add_argument("--run", action="store_true", help="运行单实例监督器")
    parser.add_argument(
        "--register-legacy", action="store_true",
        help="为当前 Codex 父进程登记 PID 型迁移租约")
    parser.add_argument("--parent-pid", type=int, default=0)
    args = parser.parse_args()
    if args.status:
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return 0
    if args.register_legacy:
        parent_pid = int(args.parent_pid or os.getppid())
        lease = SessionLease(
            session_id="legacy-" + uuid.uuid4().hex,
            bridge_pid=0, parent_pid=parent_pid)
        # 迁移租约由当前 Codex 父进程存活决定，不能在 CLI 退出时走 atexit 删除；
        # 因此这里只原子写入一份 PID 型租约，不启动心跳线程。
        lease._created_at = time.time()
        _atomic_json(lease.path, lease._payload())
        print(json.dumps({"lease": str(lease.path), "parent_pid": parent_pid},
                         ensure_ascii=False))
        return 0
    return run_supervisor()


if __name__ == "__main__":
    sys.exit(main())
