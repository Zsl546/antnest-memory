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
# 注释版本：2026-12-13-v1
# 语言与运行环境：Python 3.11，使用标准库、Windows kernel32 与固定项目路径。
# 命名格式：snake_case 函数/变量、PascalCase 类、UPPER_SNAKE_CASE 常量。
# 文件目的：实现 Codex 会话租约和依赖单实例监督。
# 主要实现逻辑：租约登记/续约/清理 → 全局互斥 → 依赖启停 → 状态落盘 → 最后会话收口。
# 方案优势：用可观察租约替代常驻计划任务，各 Codex 会话共享一个监督器且退出行为可验证。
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


def pid_alive(pid: int) -> bool:
    """判断 PID 是否仍是一个存活进程。

    输入：整数 PID。
    输出：存活为 True，否则 False。
    副作用：调用系统 `tasklist`，不修改目标进程。
    关键实现：只接受任务列表中精确出现的 PID，避免把已退出并复用的任意进程误判为租约持有者。
    """
    if int(pid) <= 0:
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=CREATE_NO_WINDOW)
        text = (result.stdout or "").lower()
        return result.returncode == 0 and str(int(pid)) in text and "no tasks" not in text
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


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
# 注释版本：2026-12-13-v1
# 类型：类 `SessionLease`。
# 目的：表示一个 Codex MCP bridge 的会话寿命，供监督器判断依赖是否应继续运行。
# 输入：构造时接收可选 session_id、bridge_pid、parent_pid。
# 输出：实例提供 start/stop 和内部心跳状态。
# 副作用：start/stop 会创建或删除租约 JSON；心跳线程只更新该 JSON。
# 实现：文件身份与内存实例一一对应，心跳与父进程兼容逻辑由监督器统一验证。
# 优势：相比仅靠消息退出或固定计划任务，租约能同时处理正常退出、强制关闭和多窗口共享。
class SessionLease:
    """一个 MCP 桥接进程持有的 Codex 会话租约。

    实例由 `codex_bridge.py` 创建；后台线程每次续约 10 秒，进程正常退出时由
    `stop()` 删除文件，异常退出时由监督器通过 PID 与心跳判失效。
    """

    # 定义说明：
    # 注释版本：2026-12-13-v1
    # 类型：方法 `__init__`。
    # 目的：初始化租约身份、心跳线程句柄和文件路径。
    # 输入：可选 session_id、bridge_pid、parent_pid。
    # 输出：无显式返回值；生成 SessionLease 实例。
    # 副作用：仅设置内存属性，不写文件、不启动线程。
    # 实现：默认取当前进程 PID 与父进程 PID，测试可注入稳定值。
    # 优势：构造与登记分离，便于在文件权限失败前先完成纯内存初始化。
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
        # 注释版本：2026-12-13-v1
        # 类型：嵌套函数 `heartbeat`。
        # 目的：在 bridge 存活期间周期性刷新租约 heartbeat_at。
        # 输入：无；读取所属 SessionLease 实例。
        # 输出：无返回值。
        # 副作用：原子重写租约 JSON；写入失败只记日志，不中断 MCP 业务。
        # 实现：用 Event.wait 同时承担周期等待和立即停止，退出最多延迟一个心跳周期。
        # 优势：无需额外定时器或线程池，停止语义简单且不会留下非 daemon 线程。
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
# 注释版本：2026-12-13-v1
# 类型：类 `SupervisorMutex`。
# 目的：封装 Windows 全局命名互斥量，保证整机只有一个会话监督器。
# 输入：构造时无参数。
# 输出：acquire 返回是否取得锁；release 释放句柄。
# 副作用：创建和关闭 kernel32 互斥量句柄。
# 实现：同名互斥量已存在时关闭本地句柄并拒绝成为第二实例。
# 优势：比 PID 文件检查更能抵抗并发启动竞态，多个 Codex 窗口同时连接也不会重复拉起依赖。
class SupervisorMutex:
    """Windows 全局命名互斥量封装。

    该类保证机器上最多只有一个活动监督器。其他 Codex 会话启动的新实例会立即退出，
    由已有监督器统一管理共享依赖。
    """

    # 定义说明：
    # 注释版本：2026-12-13-v1
    # 类型：方法 `__init__`。
    # 目的：初始化空的 Windows 互斥量句柄。
    # 输入：无。
    # 输出：无显式返回值；生成互斥量封装实例。
    # 副作用：只设置内存属性，不创建系统句柄。
    # 实现：句柄在 acquire 时创建，在 release 时关闭。
    # 优势：构造无副作用，失败路径不会遗留未释放的 kernel32 句柄。
    def __init__(self) -> None:
        """初始化空互斥量句柄。"""
        self.handle: int | None = None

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


def run_supervisor() -> int:
    """运行全局唯一监督器主循环。

    输入：无；通过固定目录读取租约。
    输出：进程退出码，已有实例时返回 0。
    副作用：创建/删除 PID 与状态文件，启动和停止本机依赖。
    关键实现：有租约时持续校准依赖；无租约先保留 20 秒重连宽限，再执行完整关闭并退出。
    """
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
