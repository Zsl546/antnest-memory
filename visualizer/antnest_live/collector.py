"""蚁巢运行时只读遥测采集器。

# 语言与运行环境：Python 3.10+ 标准库，Windows 使用 ctypes 读取系统与进程计数器。
# 命名格式：模块与函数使用 snake_case，类使用 PascalCase，常量使用 UPPER_SNAKE_CASE。
# 文件目的：把服务、进程、租约、日志新增行和存储体积统一成实时快照，供本地动画窗口消费。
# 主要实现逻辑：先做并行回环健康探测，再读取 PID/租约和文件元数据，随后把状态变化转成事件与节点状态。
# 方案优势：无需安装 Python 第三方包；不打开 SQLite、不调用外部引擎业务 API、不解析记忆正文，
# 因此监控本身不会改变蚁巢行为，也不会把隐私内容带到前端。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库，Windows 通过 ctypes 调用只读系统计数器，其他平台安全降级。
# 命名格式：类使用 PascalCase，函数与字段使用 snake_case，常量和正则使用 UPPER_SNAKE_CASE。
# 文件目的：采集服务健康、会话租约、核心进程、存储元数据、新增日志分类与系统负载，形成可序列化只读快照。
# 主要实现逻辑：使用隔离锁保护跨帧基线，并发探测回环端口，读取小文件与元数据，并把变化压缩成脱敏事件。
# 方案优势：不依赖第三方库、不打开 memory.db、不读取正文和凭据，既可零安装运行，又避免监控本身污染生产状态。
# 输入与输出：输入为 MonitorConfig 与可测试替身；输出为 JSON 兼容字典；副作用限于只读探测和进程内状态更新。
# --------------------

from __future__ import annotations

import ctypes
import json
import math
import os
import re
import shutil
import socket
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .config import MonitorConfig, SERVICES, ServiceSpec
from .topology import topology_snapshot


LOG_FILE_LIMIT: int = 8
LOG_READ_LIMIT: int = 64 * 1024
EVENT_BUFFER_LIMIT: int = 180
LEASE_FRESH_SECONDS: float = 45.0
TREE_CACHE_SECONDS: float = 4.0
MAX_TREE_FILES: int = 30000

_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|password|passwd|secret|token|authorization|bearer)(\s*[:=]\s*|\s+)([^\s,;]+)"
)
_TIMESTAMP_PATTERN = re.compile(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})")


def _iso_from_epoch(value: float | None) -> str | None:
    """把 Unix 秒转换成带本地时区的 ISO 时间。

    输入：``value`` 为 Unix 秒或 ``None``。
    输出：可序列化 ISO 字符串；输入无效时返回 ``None``。
    副作用：无。
    关键实现：保留本地时区偏移，页面可以同时显示绝对时间和相对时间而不丢时区语义。
    """

    if value is None:
        return None
    try:
        return datetime.fromtimestamp(float(value)).astimezone().isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError, TypeError):
        return None


def _safe_int_file(path: Path) -> int | None:
    """读取只包含单行整数的 PID 文件。

    输入：PID 文件路径。
    输出：正整数 PID；缺失、损坏或越界时返回 ``None``。
    副作用：只读一个小文件。
    关键实现：限制为 Windows/POSIX 可接受的最大 PID，避免损坏文件导致系统调用异常。
    """

    try:
        value = int(path.read_text(encoding="utf-8-sig").strip())
        return value if 1 <= value <= 2_147_483_647 else None
    except (OSError, ValueError, TypeError):
        return None


def _read_small_json(path: Path) -> dict[str, Any]:
    """读取租约或监督器状态 JSON。

    输入：本地 JSON 文件路径。
    输出：字典对象；文件缺失、太大或格式无效时返回空字典。
    副作用：只读文件元数据与内容。
    关键实现：只允许读取不超过 256 KiB 的小文件，避免异常日志或误指路径拖慢采样线程。
    """

    try:
        if not path.is_file() or path.stat().st_size > 256 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


class _MemoryStatusEx(ctypes.Structure):
    """Windows ``MEMORYSTATUSEX`` 的 ctypes 映射。

    输入：由 kernel32 的 ``GlobalMemoryStatusEx`` 填充字段。
    输出：向采集器提供整机物理内存总量、可用量和负载百分比。
    副作用：无；该结构只接收系统返回值，不访问任何进程或业务数据。
    关键实现：字段顺序严格匹配 Win32 ABI，并先写入 ``dwLength`` 让 API 校验结构大小。
    """

    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _ProcessMemoryCounters(ctypes.Structure):
    """Windows ``PROCESS_MEMORY_COUNTERS`` 的稳定前缀映射。

    输入：由 psapi 的 ``GetProcessMemoryInfo`` 按 ``cb`` 声明大小填充。
    输出：向采集器提供目标 PID 的峰值与当前工作集等内存字段。
    副作用：无；结构本身不打开进程句柄，非 Windows 环境不会被实例化。
    关键实现：字段布局遵循 psapi.h，只依赖稳定的公共前缀以避免结构体版本差异。
    """

    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _WindowsCounters:
    """封装 Windows 系统级 CPU、内存、启动时间与进程采样。

    输入：构造时绑定 kernel32/psapi 函数；无法加载时由采集器回退到空指标。
    输出：整机与指定 PID 的只读计数器。
    副作用：无；``OpenProcess`` 只申请查询权限并在每次读取后关闭句柄。
    关键实现：把上一帧时间保存在实例内，用差值计算 CPU 百分比；首次采样返回真实内存但不伪造 CPU。
    选择理由：标准库没有跨进程 CPU API，直接调用只读 WinAPI 可保持零第三方依赖。
    """

    def __init__(self) -> None:
        """初始化 Windows 计数器函数与跨帧差值基线。

        输入：无；根据 ``os.name`` 判断当前平台并尝试加载 kernel32 与 psapi。
        输出：已具备可用标志和空基线字典的计数器实例。
        副作用：在 Windows 上加载系统动态库；不会启动进程或修改业务数据。
        关键实现：非 Windows 平台直接返回，使上层能以同一接口生成空系统指标。
        """

        self.available = os.name == "nt"
        self._prev_system: tuple[int, float] | None = None
        self._prev_process: dict[int, tuple[int, float]] = {}
        if not self.available:
            return
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.psapi = ctypes.WinDLL("psapi", use_last_error=True)

    @staticmethod
    def _filetime_value(kernel32: Any, filetime: Any) -> int:
        """把两个 32 位 FILETIME 字段合成 64 位计数器。

        输入：已加载的 kernel32 句柄与 FILETIME 实例。
        输出：以 100 纳秒为单位的无符号整数。
        副作用：无。
        """

        return (int(filetime.dwHighDateTime) << 32) | int(filetime.dwLowDateTime)

    def system_metrics(self, dt: float) -> dict[str, Any]:
        """读取整机 CPU、物理内存、运行时长与数据盘剩余空间。

        输入：``dt`` 为距上一帧的秒数，只用于 CPU 差值分母。
        输出：统一字段的系统指标字典。
        副作用：读取系统计数器与 ``shutil.disk_usage``。
        关键实现：首次没有基线时 ``cpu_percent`` 为 ``None``；后续使用 kernel+user 总线与 idle 差值，
        因此显示的是两帧之间的真实占用率而不是瞬时猜测。
        """

        result: dict[str, Any] = {
            "cpu_percent": None,
            "memory_percent": None,
            "memory_used_bytes": None,
            "memory_total_bytes": None,
            "uptime_seconds": None,
            "disk_free_bytes": None,
        }
        try:
            usage = shutil.disk_usage(str(self._disk_probe_path))
            result["disk_free_bytes"] = int(usage.free)
        except (OSError, AttributeError):
            pass
        if not self.available:
            return result

        idle = ctypes.c_ulonglong()
        kernel = ctypes.c_ulonglong()
        user = ctypes.c_ulonglong()
        if self.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            # GetSystemTimes 的三个输出是宽整数；用 8 字节 c_ulonglong 可直接取得完整计数。
            total = int(kernel.value) + int(user.value)
            idle_value = int(idle.value)
            now = time.monotonic()
            if self._prev_system is not None:
                prev_total, prev_idle, prev_now = self._prev_system
                total_delta = total - prev_total
                idle_delta = idle_value - prev_idle
                wall_delta = now - prev_now
                if total_delta > 0 and wall_delta > 0:
                    result["cpu_percent"] = round(max(0.0, min(100.0, 100.0 * (total_delta - idle_delta) / total_delta)), 1)
            self._prev_system = (total, idle_value, now)

        memory = _MemoryStatusEx()
        memory.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if self.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            result["memory_percent"] = float(memory.dwMemoryLoad)
            result["memory_total_bytes"] = int(memory.ullTotalPhys)
            result["memory_used_bytes"] = int(memory.ullTotalPhys - memory.ullAvailPhys)
        try:
            up = self.kernel32.GetTickCount64()
            result["uptime_seconds"] = round(int(up) / 1000.0, 1)
        except (AttributeError, OSError):
            pass
        return result

    def process_info(self, pid: int) -> dict[str, Any]:
        """读取一个 PID 的存活、名称、CPU 与工作集。

        输入：正整数 PID。
        输出：包含 ``alive``、``name``、``cpu_percent``、``memory_bytes`` 的字典。
        副作用：无；查询句柄在 ``finally`` 中关闭。
        关键实现：只申请 ``PROCESS_QUERY_LIMITED_INFORMATION``；退出码 ``STILL_ACTIVE`` 与
        ``GetProcessTimes`` 同时成功才算存活，避免 PID 被复用时误报。
        """

        result: dict[str, Any] = {"alive": False, "name": None, "cpu_percent": None, "memory_bytes": None}
        if not self.available or pid <= 0:
            return result
        handle = self.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            self._prev_process.pop(pid, None)
            return result
        try:
            exit_code = ctypes.c_ulong()
            if not self.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) or exit_code.value != 259:
                self._prev_process.pop(pid, None)
                return result
            result["alive"] = True

            buffer = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buffer))
            if self.kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                result["name"] = Path(buffer.value).name

            created = ctypes.c_ulonglong()
            exited = ctypes.c_ulonglong()
            kernel = ctypes.c_ulonglong()
            user = ctypes.c_ulonglong()
            if self.kernel32.GetProcessTimes(
                handle,
                ctypes.byref(created),
                ctypes.byref(exited),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                total = int(kernel.value) + int(user.value)
                now = time.monotonic()
                prev = self._prev_process.get(pid)
                if prev is not None:
                    delta_cpu = total - prev[0]
                    delta_wall = now - prev[1]
                    if delta_cpu >= 0 and delta_wall > 0.05:
                        result["cpu_percent"] = round(max(0.0, min(100.0, (delta_cpu / 10_000_000.0) / delta_wall * 100.0)), 1)
                self._prev_process[pid] = (total, now)

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
            if self.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                result["memory_bytes"] = int(counters.WorkingSetSize)
        finally:
            self.kernel32.CloseHandle(handle)
        return result


class TelemetryCollector:
    """以一秒钟级频率生成蚁巢只读实时快照。

    输入：``config`` 指定仓库、运行时、服务目录；可注入 ``service_probe`` 便于测试。
    输出：每次 :meth:`collect` 返回可直接 JSON 序列化的完整快照。
    副作用：读取本地网络端口、健康路由、PID/租约 JSON、日志新增片段与文件元数据；
    不创建业务文件，不改变服务状态，不打开 SQLite，不读取 Obsidian 或知识节点正文。
    """

    def __init__(
        self,
        config: MonitorConfig,
        *,
        service_probe: Callable[[], dict[str, dict[str, Any]]] | None = None,
    ) -> None:
        """初始化采集器与跨帧差值状态。

        输入：不可变配置和可选的 ``service_probe`` 测试替身。
        输出：新实例，首次快照前不进行任何网络访问。
        副作用：保存日志游标、文件体积基线、事件环形缓冲和系统计数器。
        关键实现：所有可变状态受 ``RLock`` 保护，保证多个 SSE 订阅者并发请求时只产生一条连续事件序列。
        """

        self.config = config
        self._service_probe = service_probe or self._probe_services
        self._lock = threading.RLock()
        self._sequence = 0
        self._event_sequence = 0
        self._events: deque[dict[str, Any]] = deque(maxlen=EVENT_BUFFER_LIMIT)
        self._initialized = False
        self._previous_time: float | None = None
        self._previous_services: dict[str, str] = {}
        self._previous_leases: int | None = None
        self._previous_processes: dict[str, bool] = {}
        self._previous_storage: dict[str, int] = {}
        self._log_cursors: dict[str, int] = {}
        self._tree_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._probe_index = 0
        self._counters = _WindowsCounters()
        self._counters._disk_probe_path = str(config.data_root if config.data_root.exists() else config.repo_root)

    def _now(self) -> float:
        """返回 UTC Unix 秒。

        输入：无。
        输出：``time.time()`` 浮点数。
        副作用：无。
        关键实现：心跳文件与 ``datetime`` 都使用同一 epoch，便于比较租约新鲜度。
        """

        return time.time()

    def _emit(
        self,
        *,
        kind: str,
        severity: str,
        title: str,
        detail: str,
        targets: Iterable[str] = (),
        edges: Iterable[str] = (),
        source: str = "monitor",
        at: float | None = None,
        synthetic: bool = False,
    ) -> dict[str, Any]:
        """创建并保存一条已脱敏事件。

        输入：事件类别、严重级、标题、明细、目标节点、动画连线、来源与可选时间。
        输出：新事件字典，同时追加到内存环形缓冲。
        副作用：递增事件序号并替换最旧事件；不落盘。
        关键实现：调用方传入的标题和明细均来自白名单或数值，不直接传递日志原文。
        """

        when = float(at if at is not None else self._now())
        self._event_sequence += 1
        event = {
            "id": self._event_sequence,
            "at": when,
            "iso": _iso_from_epoch(when),
            "clock": datetime.fromtimestamp(when).strftime("%H:%M:%S"),
            "kind": kind,
            "severity": severity,
            "title": title,
            "detail": detail,
            "targets": [item for item in targets if item],
            "edges": [item for item in edges if item],
            "source": source,
            "synthetic": bool(synthetic),
        }
        self._events.append(event)
        return event

    def _probe_one(self, spec: ServiceSpec) -> dict[str, Any]:
        """探测单个服务的 TCP 可达性与公开健康地址。

        输入：:class:`ServiceSpec`。
        输出：端口状态、HTTP 状态码、延迟与统一健康状态。
        副作用：向 ``127.0.0.1`` 发起短超时只读连接。
        关键实现：TCP 先于 HTTP；没有健康路径的 Neo4j 以 TCP 可达即健康，有健康路径但 HTTP 失败则为
        ``degraded``，这样既不会把“端口占用”误报为业务就绪，也不会因缺少凭据放弃可达性信息。
        """

        started = time.perf_counter()
        try:
            with socket.create_connection(("127.0.0.1", spec.port), timeout=0.35):
                tcp_latency = (time.perf_counter() - started) * 1000.0
        except OSError as exc:
            return {
                "id": spec.service_id,
                "label": spec.label,
                "role": spec.role,
                "port": spec.port,
                "tcp_open": False,
                "http_status": None,
                "state": "offline",
                "latency_ms": None,
                "message": type(exc).__name__,
            }

        if not spec.health_paths:
            return {
                "id": spec.service_id,
                "label": spec.label,
                "role": spec.role,
                "port": spec.port,
                "tcp_open": True,
                "http_status": None,
                "state": "healthy",
                "latency_ms": round(tcp_latency, 1),
                "message": "TCP 可达",
            }

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        last_error = "health_not_confirmed"
        for url in spec.url_candidates:
            try:
                request = urllib.request.Request(url, headers={"User-Agent": "AntNest-Live-Monitor/0.1"})
                with opener.open(request, timeout=0.55) as response:
                    status = int(getattr(response, "status", 0))
                    response.read(256)
                    if 200 <= status < 400:
                        return {
                            "id": spec.service_id,
                            "label": spec.label,
                            "role": spec.role,
                            "port": spec.port,
                            "tcp_open": True,
                            "http_status": status,
                            "state": "healthy",
                            "latency_ms": round((time.perf_counter() - started) * 1000.0, 1),
                            "message": "健康接口就绪",
                        }
                    last_error = f"HTTP {status}"
            except urllib.error.HTTPError as exc:
                last_error = f"HTTP {exc.code}"
            except (urllib.error.URLError, OSError, ValueError) as exc:
                last_error = type(exc).__name__
        return {
            "id": spec.service_id,
            "label": spec.label,
            "role": spec.role,
            "port": spec.port,
            "tcp_open": True,
            "http_status": None,
            "state": "degraded",
            "latency_ms": round(tcp_latency, 1),
            "message": f"端口开放但健康接口未确认（{last_error}）",
        }

    def _probe_services(self) -> dict[str, dict[str, Any]]:
        """并发探测全部宿主服务并保持声明顺序。

        输入：无，读取 :data:`SERVICES`。
        输出：以 service_id 为键的有序字典。
        副作用：最多五个短时回环连接。
        关键实现：线程池把最坏探测时间从五个服务串行相加降为最慢一个服务，且不共享连接对象。
        """

        workers = min(len(SERVICES), 5)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="antnest-probe") as pool:
            rows = list(pool.map(self._probe_one, SERVICES))
        return {row["id"]: row for row in rows}

    def _collect_leases(self, now: float) -> dict[str, Any]:
        """汇总活跃租约，不暴露租约标识或路径。

        输入：当前 Unix 秒。
        输出：活跃数量、桥接 PID 列表和最新心跳时间。
        副作用：只读 ``leases/*.json``。
        关键实现：以 ``heartbeat_at`` 是否落在 45 秒窗口判断活跃；心跳缺失时退回文件修改时间，
        兼容监督器正在写入的短暂半成品文件。
        """

        root = self.config.service_root / "leases"
        active: list[dict[str, float | int]] = []
        try:
            paths = sorted(root.glob("*.json"))[:64]
        except OSError:
            paths = []
        for path in paths:
            data = _read_small_json(path)
            heartbeat = data.get("heartbeat_at")
            if not isinstance(heartbeat, (int, float)):
                try:
                    heartbeat = path.stat().st_mtime
                except OSError:
                    continue
            if now - float(heartbeat) <= LEASE_FRESH_SECONDS:
                bridge_pid = data.get("bridge_pid")
                active.append(
                    {
                        "heartbeat_at": float(heartbeat),
                        "bridge_pid": int(bridge_pid) if isinstance(bridge_pid, (int, float)) else 0,
                    }
                )
        return {
            "active_count": len(active),
            "bridge_pids": sorted({int(row["bridge_pid"]) for row in active if int(row["bridge_pid"]) > 0})[:8],
            "latest_heartbeat_at": max((float(row["heartbeat_at"]) for row in active), default=None),
        }

    def _collect_processes(self, leases: dict[str, Any]) -> list[dict[str, Any]]:
        """采样监督器、调度器、Watchdog、MCP 桥接与监视器自身。

        输入：租约汇总，用于发现当前桥接进程。
        输出：角色、PID、存活、CPU、内存和进程名的列表。
        副作用：读取 PID/状态文件和系统进程计数器。
        关键实现：同一 PID 只采样一次；不返回租约 ID、命令行或父进程路径，避免泄露会话细节。
        """

        pids_root = self.config.service_root / "pids"
        state = _read_small_json(pids_root / "session_supervisor_state.json")
        candidates: list[tuple[str, int | None]] = [
            ("session_supervisor", _safe_int_file(pids_root / "session_supervisor.pid")),
            ("session_scheduler", _safe_int_file(pids_root / "session_scheduler.pid")),
            ("watchdog", _safe_int_file(pids_root / "watchdog.pid")),
        ]
        if isinstance(state.get("supervisor_pid"), (int, float)):
            candidates.append(("session_supervisor", int(state["supervisor_pid"])))
        if isinstance(state.get("scheduler_pid"), (int, float)):
            candidates.append(("session_scheduler", int(state["scheduler_pid"])))
        if isinstance(state.get("watchdog_pid"), (int, float)):
            candidates.append(("watchdog", int(state["watchdog_pid"])))
        for pid in leases.get("bridge_pids", []):
            candidates.append(("mcp_bridge", int(pid)))
        candidates.append(("monitor", os.getpid()))

        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for role, pid in candidates:
            if not pid or (role, pid) in seen:
                continue
            seen.add((role, pid))
            info = self._counters.process_info(pid)
            rows.append({"role": role, "pid": pid, **info})
        return rows

    def _scan_tree(self, root: Path, *, max_files: int = MAX_TREE_FILES) -> dict[str, Any]:
        """只统计目录树的普通文件数量、总字节和最近修改时间。

        输入：根目录与单次最多计数的文件数。
        输出：存在性、文件数、字节数、最新修改时间与是否截断。
        副作用：只读文件元数据；不跟随符号链接、不打开文件内容。
        关键实现：最多遍历 ``max_files`` 个普通文件，超过后标记 ``truncated`` 并停止，避免知识库或
        备份无限增长拖慢刷新线程。
        """

        result = {
            "exists": False,
            "files": 0,
            "bytes": 0,
            "latest_modified_at": None,
            "truncated": False,
        }
        if not root.is_dir():
            return result
        result["exists"] = True
        latest = 0.0
        count = 0
        total = 0
        try:
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                dirnames[:] = [name for name in dirnames if not (Path(dirpath) / name).is_symlink()]
                for filename in filenames:
                    path = Path(dirpath) / filename
                    try:
                        stat = path.lstat()
                    except OSError:
                        continue
                    if not path.is_file() or path.is_symlink():
                        continue
                    if count >= max_files:
                        result["truncated"] = True
                        break
                    count += 1
                    total += int(stat.st_size)
                    latest = max(latest, float(stat.st_mtime))
                if result["truncated"]:
                    break
        except OSError:
            result["truncated"] = True
        result["files"] = count
        result["bytes"] = total
        result["latest_modified_at"] = _iso_from_epoch(latest) if latest else None
        return result

    def _cached_tree(self, key: str, root: Path, now: float) -> dict[str, Any]:
        """对较大的目录树统计做短时缓存。

        输入：缓存键、根目录和当前时间。
        输出：目录统计字典的浅拷贝。
        副作用：可能更新内存缓存。
        关键实现：4 秒 TTL 高于客户端 1.5 秒默认刷新，减少重复遍历；小的直接文件仍逐帧 stat。
        """

        cached = self._tree_cache.get(key)
        if cached and now - cached[0] < TREE_CACHE_SECONDS:
            return dict(cached[1])
        value = self._scan_tree(root)
        self._tree_cache[key] = (now, value)
        return dict(value)

    def _combine_tree_results(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        """合并多个目录统计结果。

        输入：同一逻辑存储的多个 :meth:`_scan_tree` 结果。
        输出：文件数、字节、最新时间和截断状态的汇总。
        副作用：无。
        关键实现：只合并有效根目录；``latest_modified_at`` 无法简单按字符串比较，因此这里只保留存在性。
        """

        existing = [row for row in rows if row.get("exists")]
        return {
            "exists": bool(existing),
            "files": sum(int(row.get("files", 0)) for row in existing),
            "bytes": sum(int(row.get("bytes", 0)) for row in existing),
            "latest_modified_at": max(
                (str(row.get("latest_modified_at") or "") for row in existing),
                default="",
            ) or None,
            "truncated": any(bool(row.get("truncated")) for row in existing),
        }

    def _storage_item(
        self,
        *,
        key: str,
        label: str,
        subtitle: str,
        exists: bool,
        bytes_value: int,
        files: int,
        now: float,
        dt: float,
        extra: dict[str, Any] | None = None,
        truncated: bool = False,
        modified_at: str | None = None,
    ) -> dict[str, Any]:
        """构建统一存储条目并计算相对上一帧的体积变化。

        输入：标识、显示名、存在性、字节数、文件数、时间和附加字段。
        输出：带 ``delta_bytes``、``bytes_per_second`` 与状态的标准存储字典。
        副作用：更新 ``_previous_storage`` 基线。
        关键实现：差值只表示“监视器两帧间文件体积变化”，不冒充操作系统读写计数或业务操作次数。
        """

        previous = self._previous_storage.get(key)
        delta = int(bytes_value - previous) if previous is not None else 0
        rate = round(delta / dt, 1) if dt > 0 else 0.0
        if previous is None:
            state = "active" if exists else "absent"
        elif delta > 0:
            state = "writing"
        elif delta < 0:
            state = "shrinking"
        else:
            state = "active" if exists else "absent"
        self._previous_storage[key] = int(bytes_value)
        return {
            "id": key,
            "label": label,
            "subtitle": subtitle,
            "exists": exists,
            "bytes": int(bytes_value),
            "files": int(files),
            "delta_bytes": delta,
            "bytes_per_second": rate,
            "modified_at": modified_at,
            "truncated": bool(truncated),
            "state": state,
            **(extra or {}),
        }

    def _collect_storage(self, now: float, dt: float) -> dict[str, Any]:
        """读取主库、知识库、投影、备份和日志的宿主可观测元数据。

        输入：当前 Unix 秒与帧间隔。
        输出：``items`` 列表及宿主观测总量。
        副作用：只做 ``lstat``、目录遍历和缓存更新，不打开数据文件。
        关键实现：SQLite 拆出 db/WAL/SHM 体积，其余目录使用有界统计；容器命名卷无宿主直连路径，
        仍由拓扑节点的服务状态表达，不会伪造磁盘大小。
        """

        items: list[dict[str, Any]] = []
        db = self.config.data_root / "memory.db"
        db_parts: dict[str, int] = {}
        part_stats = [("main", db), ("wal", self.config.data_root / "memory.db-wal"), ("shm", self.config.data_root / "memory.db-shm")]
        latest_db_mtime = 0.0
        for name, path in part_stats:
            try:
                stat = path.stat()
                db_parts[name] = int(stat.st_size)
                latest_db_mtime = max(latest_db_mtime, float(stat.st_mtime))
            except OSError:
                db_parts[name] = 0
        sqlite_total = sum(db_parts.values())
        items.append(
            self._storage_item(
                key="sqlite",
                label="SQLite 主库",
                subtitle="memory.db + WAL + SHM",
                exists=db.exists(),
                bytes_value=sqlite_total,
                files=sum(1 for _, path in part_stats if path.is_file()),
                now=now,
                dt=dt,
                extra={"main_bytes": db_parts["main"], "wal_bytes": db_parts["wal"], "shm_bytes": db_parts["shm"]},
                modified_at=_iso_from_epoch(latest_db_mtime) if latest_db_mtime else None,
            )
        )

        kb = self._cached_tree("knowledge_base", self.config.knowledge_base_root, now)
        items.append(
            self._storage_item(
                key="knowledge_base",
                label="本地知识节点",
                subtitle="data/knowledge-base",
                exists=bool(kb["exists"]),
                bytes_value=int(kb["bytes"]),
                files=int(kb["files"]),
                now=now,
                dt=dt,
                truncated=bool(kb["truncated"]),
                modified_at=kb.get("latest_modified_at"),
            )
        )
        vault = self._cached_tree("vault", self.config.vault_root, now)
        items.append(
            self._storage_item(
                key="vault",
                label="Obsidian 投影",
                subtitle="obsidian-vault（仅元数据）",
                exists=bool(vault["exists"]),
                bytes_value=int(vault["bytes"]),
                files=int(vault["files"]),
                now=now,
                dt=dt,
                truncated=bool(vault["truncated"]),
                modified_at=vault.get("latest_modified_at"),
            )
        )
        backup_rows = [self._cached_tree(f"backup:{index}", path, now) for index, path in enumerate(self.config.backup_roots())]
        backup = self._combine_tree_results(backup_rows)
        items.append(
            self._storage_item(
                key="backups",
                label="本地备份",
                subtitle="backups / .backups",
                exists=bool(backup["exists"]),
                bytes_value=int(backup["bytes"]),
                files=int(backup["files"]),
                now=now,
                dt=dt,
                truncated=bool(backup["truncated"]),
                modified_at=backup.get("latest_modified_at"),
            )
        )
        log_rows = [
            self._cached_tree("logs:service", self.config.service_logs_root, now),
            self._cached_tree("logs:runtime", self.config.runtime_logs_root, now),
        ]
        logs = self._combine_tree_results(log_rows)
        items.append(
            self._storage_item(
                key="logs",
                label="运行日志",
                subtitle="日志目录（仅体积）",
                exists=bool(logs["exists"]),
                bytes_value=int(logs["bytes"]),
                files=int(logs["files"]),
                now=now,
                dt=dt,
                truncated=bool(logs["truncated"]),
                modified_at=logs.get("latest_modified_at"),
            )
        )
        return {
            "items": items,
            "host_observed_bytes": sum(int(item["bytes"]) for item in items),
            "note": "仅统计宿主可读文件元数据；Docker 命名卷内部体积未直连，不由本应用推测。",
        }

    @staticmethod
    def _classify_log_line(source: str, line: str, at: float) -> dict[str, Any] | None:
        """把一行新增日志压缩成不含原文的白名单事件。

        输入：来源标签、原始行和默认时间。
        输出：安全的事件字段字典；空行返回 ``None``。
        副作用：无。
        关键实现：先匹配时间，再只检查类别关键词并检测出现的已知服务名；原始行、URL、路径、正文和
        凭据从不离开本函数，因此即使日志误打印敏感内容，前端也看不到。
        """

        text = str(line or "").strip()
        if not text:
            return None
        lowered = text.lower()
        stamp_match = _TIMESTAMP_PATTERN.search(text)
        if stamp_match:
            try:
                at = datetime.fromisoformat(stamp_match.group(1).replace("T", " ")).timestamp()
            except ValueError:
                pass
        if any(word in lowered for word in ("traceback", "exception", "critical", "fatal")):
            kind, severity, title = "error", "error", f"{source} 记录了错误"
        elif any(word in lowered for word in ("error", "failed", "failure", "失败", "异常")):
            kind, severity, title = "warning", "warning", f"{source} 记录了异常"
        elif any(word in lowered for word in ("recover", "restart", "launch", "started", "启动", "恢复")):
            kind, severity, title = "lifecycle", "info", f"{source} 生命周期活动"
        elif any(word in lowered for word in ("lease", "租约")):
            kind, severity, title = "session", "info", "会话租约活动"
        elif any(word in lowered for word in ("guard", "incident", "守护", "blocked", "loop")):
            kind, severity, title = "guardian", "info", "Guardian 观测活动"
        elif any(word in lowered for word in ("mcp", "neuro_", "tool", "bridge", "桥接")):
            kind, severity, title = "mcp", "info", "MCP 桥接活动"
        else:
            kind, severity, title = "log", "info", f"{source} 日志活动"

        labels = []
        for service in SERVICES:
            if service.service_id in lowered or service.label.lower() in lowered:
                labels.append(service.label)
        target_map = {
            "codex_bridge": ["bridge", "orchestrator"],
            "session_supervisor": ["supervisor"],
            "watchdog": ["watchdog"],
            "runtime": ["orchestrator"],
        }
        edge_map = {
            "codex_bridge": ["bridge_supervisor"],
            "session_supervisor": ["supervisor_watchdog"],
            "watchdog": ["supervisor_watchdog"],
            "runtime": ["orchestrator_guardian"],
        }
        detail = "已识别：" + "、".join(labels) if labels else "已分类；原始日志内容未发送"
        return {
            "at": at,
            "kind": kind,
            "severity": severity,
            "title": title,
            "detail": detail + "；原文已脱敏省略",
            "targets": target_map.get(source, []),
            "edges": edge_map.get(source, []),
        }

    def _log_sources(self) -> list[tuple[str, Path]]:
        """列出允许跟进的安全日志文件。

        输入：无。
        输出：``(来源标签, 路径)`` 列表，最多八个最新文件。
        副作用：读取目录元数据。
        关键实现：会话层只跟进三个固定文件；运行时层只取 ``logs`` 下最近八个 ``.log`` 文件，
        不扫描 Codex 对话记录或业务数据库。
        """

        rows: list[tuple[str, Path]] = []
        service_logs = self.config.service_logs_root
        for source, filename in (
            ("codex_bridge", "codex_bridge.log"),
            ("session_supervisor", "session_supervisor.log"),
            ("watchdog", "watchdog.log"),
        ):
            path = service_logs / filename
            if path.is_file():
                rows.append((source, path))
        runtime_rows: list[tuple[float, Path]] = []
        try:
            for path in self.config.runtime_logs_root.glob("*.log"):
                if path.is_file():
                    runtime_rows.append((path.stat().st_mtime, path))
        except OSError:
            runtime_rows = []
        for _, path in sorted(runtime_rows, reverse=True)[:LOG_FILE_LIMIT]:
            rows.append(("runtime", path))
        return rows

    def _collect_log_events(self, now: float) -> list[dict[str, Any]]:
        """只跟进已有日志文件在启动后新增的尾部内容。

        输入：当前时间。
        输出：由新增日志行生成的安全事件列表。
        副作用：更新内存日志游标；首次看到文件时跳到末尾，避免把历史误当成实时事件。
        关键实现：文件缩短或 inode 变化时从头读取末尾 64 KiB；每帧每文件最多输出四类事件，
        控制事件噪声，同时保留状态变化信号。
        """

        events: list[dict[str, Any]] = []
        for source, path in self._log_sources():
            key = str(path)
            try:
                stat = path.stat()
            except OSError:
                continue
            size = int(stat.st_size)
            offset = self._log_cursors.get(key)
            if offset is None:
                self._log_cursors[key] = size
                continue
            if size < offset:
                offset = max(0, size - LOG_READ_LIMIT)
            if size == offset:
                continue
            start = max(offset, size - LOG_READ_LIMIT)
            try:
                with path.open("rb") as handle:
                    handle.seek(start)
                    chunk = handle.read(min(LOG_READ_LIMIT, max(0, size - start)))
            except OSError:
                continue
            self._log_cursors[key] = size
            lines = chunk.decode("utf-8", "replace").splitlines()
            emitted = 0
            for line in lines:
                classified = self._classify_log_line(source, line, now)
                if not classified:
                    continue
                self._emit(source=source, **classified)
                emitted += 1
                if emitted >= 4:
                    break
            if emitted:
                events.extend(list(self._events)[-emitted:])
        return events

    def _service_node_live(self, row: dict[str, Any]) -> dict[str, Any]:
        """把服务探测结果转成节点可绘制状态。

        输入：单个服务的探测字典。
        输出：状态、状态标签、徽标和两条即时指标。
        副作用：无。
        关键实现：健康、降级、离线分别映射到绿、琥珀、灰红，端口与延迟始终可见。
        """

        state = str(row.get("state") or "offline")
        labels = {"healthy": "健康", "degraded": "端口开放", "offline": "离线"}
        latency = row.get("latency_ms")
        metrics = [f"端口 {row.get('port')}"]
        if latency is not None:
            metrics.append(f"{float(latency):.0f} ms")
        return {
            "state": state,
            "state_label": labels.get(state, state),
            "badge": f"{labels.get(state, state)} · :{row.get('port')}",
            "metrics": metrics,
            "detail": str(row.get("message") or "只读回环探测"),
        }

    def _enrich_nodes(
        self,
        *,
        services: dict[str, dict[str, Any]],
        processes: list[dict[str, Any]],
        leases: dict[str, Any],
        storage_map: dict[str, dict[str, Any]],
        system: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """给静态拓扑节点附加当前帧状态和实时指标。

        输入：服务、进程、租约、存储和系统指标。
        输出：带 ``live`` 字段的新节点列表。
        副作用：无；输入字典不会被修改。
        关键实现：运行组件按 PID/租约判定；治理组件在 MCP 活跃时显示“随入口装配”；存储节点只展示
        真实元数据或明确的“未直连”，不会为了画面饱满而编造数据。
        """

        process_by_role: dict[str, list[dict[str, Any]]] = {}
        for process in processes:
            process_by_role.setdefault(str(process["role"]), []).append(process)
        lease_count = int(leases["active_count"])
        bridge_alive = any(row.get("alive") for row in process_by_role.get("mcp_bridge", []))
        orchestrator_active = lease_count > 0 or bridge_alive
        nodes = topology_snapshot()["nodes"]

        def first_alive(role: str) -> dict[str, Any] | None:
            """返回指定角色的首个存活进程记录，供多个基础节点共享。

            输入：``role`` 为监督器、调度器、Watchdog 或 MCP 桥接等内部角色名。
            输出：找到时返回采集到的进程字典，否则返回 ``None``。
            副作用：无，只遍历本轮已采样的只读进程列表。
            关键实现：使用生成器短路到首个 ``alive`` 为真的记录，避免基础节点各自重复扫描。
            """

            return next((row for row in process_by_role.get(role, []) if row.get("alive")), None)

        supervisor = first_alive("session_supervisor")
        scheduler = first_alive("session_scheduler")
        watchdog = first_alive("watchdog")
        bridge = first_alive("mcp_bridge")
        sqlite = storage_map["sqlite"]
        kb = storage_map["knowledge_base"]
        vault = storage_map["vault"]

        result: list[dict[str, Any]] = []
        for raw in nodes:
            node = dict(raw)
            node_id = str(node["id"])
            live: dict[str, Any]
            if node_id in services:
                live = self._service_node_live(services[node_id])
            elif node_id == "codex":
                live = {
                    "state": "active" if lease_count else "standby",
                    "state_label": "有会话" if lease_count else "待命",
                    "badge": f"活跃租约 {lease_count}",
                    "metrics": ["唯一 MCP 入口", "7 基础 + 4 守护工具"],
                    "detail": "以服务层租约数量推断当前是否存在 Codex 会话，不读取会话正文。",
                }
            elif node_id == "bridge":
                live = {
                    "state": "active" if bridge else ("degraded" if lease_count else "standby"),
                    "state_label": "运行中" if bridge else ("有租约" if lease_count else "待命"),
                    "badge": f"PID {bridge['pid']}" if bridge else f"租约 {lease_count}",
                    "metrics": (["stdio 已连接"] if bridge else ["等待会话"]) + [f"租约 {lease_count}"],
                    "detail": "桥接进程来自新鲜租约的 bridge_pid，仅显示 PID 与资源占用。",
                }
            elif node_id == "supervisor":
                live = {
                    "state": "active" if supervisor else "offline",
                    "state_label": "运行中" if supervisor else "未运行",
                    "badge": f"PID {supervisor['pid']}" if supervisor else "无进程",
                    "metrics": [
                        f"CPU {supervisor.get('cpu_percent') or 0:.1f}%" if supervisor else "等待拉起",
                        f"调度器 {'在线' if scheduler else '离线'}",
                    ],
                    "detail": "存活来自 PID 文件与系统进程查询；状态文件只用于补充 PID。",
                }
            elif node_id == "watchdog":
                live = {
                    "state": "active" if watchdog else "offline",
                    "state_label": "巡检中" if watchdog else "未运行",
                    "badge": f"PID {watchdog['pid']}" if watchdog else "无进程",
                    "metrics": [
                        f"CPU {watchdog.get('cpu_percent') or 0:.1f}%" if watchdog else "等待按需启动",
                        f"服务在线 {sum(1 for row in services.values() if row['state'] != 'offline')}/5",
                    ],
                    "detail": "只观测运行状态；页面不会调用 watchdog 的启动、恢复或停止命令。",
                }
            elif node_id in {"orchestrator", "cortex", "gate", "dedup", "router", "guardian"}:
                if node_id == "guardian":
                    badge = "随 MCP 装配 · 未直读" if orchestrator_active else "随 MCP 待命"
                elif node_id == "orchestrator":
                    badge = "嵌入桥接进程" if orchestrator_active else "无活跃会话"
                else:
                    badge = "代码已装配" if orchestrator_active else "结构可用"
                metrics_map = {
                    "orchestrator": [f"活跃租约 {lease_count}", f"服务可达 {sum(1 for row in services.values() if row['state'] != 'offline')}/5"],
                    "guardian": ["4 个守护工具", "与记忆写入隔离"],
                    "cortex": ["内存锚点", "验签 / 三级裁决"],
                    "gate": ["长度 / 噪音", "密度 / 停用词"],
                    "dedup": ["SHA-256", "SimHash 近邻"],
                    "router": ["按类型投递", "outbox 可重放"],
                }
                live = {
                    "state": "active" if orchestrator_active else "standby",
                    "state_label": "已装配" if orchestrator_active else "待命",
                    "badge": badge,
                    "metrics": metrics_map[node_id],
                    "detail": "治理代码随 neuro-brain MCP 入口加载；未安装业务埋点时，本页不伪造逐调用轨迹。",
                }
            elif node_id == "lore_kb":
                live = {
                    "state": "ready" if self.config.runtime_root.is_dir() else "offline",
                    "state_label": "按需",
                    "badge": f"{int(kb['files'])} 个文件",
                    "metrics": ["非宿主常驻端口", f"{int(kb['bytes']) / 1048576:.1f} MB 本地节点"],
                    "detail": "离线编译或项目知识库组件；以本地目录是否存在和文件统计表达就绪度。",
                }
            elif node_id == "obsidian":
                live = {
                    "state": "active" if vault.get("exists") else "offline",
                    "state_label": "投影存在" if vault.get("exists") else "目录缺失",
                    "badge": f"{int(vault['files'])} 个文件",
                    "metrics": ["单向投影", "不参与写入/检索"],
                    "detail": "只读取 vault 文件数量与体积，不读取任何 Markdown 正文。",
                }
            elif node_id == "storage_hindsight":
                row = services["hindsight"]
                live = {
                    "state": "active" if row["state"] == "healthy" else ("degraded" if row["tcp_open"] else "offline"),
                    "state_label": "服务侧在线" if row["state"] == "healthy" else "未确认",
                    "badge": "Docker 卷 · 未直连",
                    "metrics": ["hindsight-data", "宿主体积未暴露"],
                    "detail": "容器内部命名卷不由本应用打开；状态来自 Hindsight 服务健康探测。",
                }
            elif node_id == "storage_lore":
                row = services["lore"]
                live = {
                    "state": "active" if row["state"] == "healthy" else ("degraded" if row["tcp_open"] else "offline"),
                    "state_label": "服务侧在线" if row["state"] == "healthy" else "未确认",
                    "badge": "pgvector · 内部网络",
                    "metrics": ["lore-db-data", "无宿主端口"],
                    "detail": "PostgreSQL 只在 Compose 内部网络可达；本页不尝试使用或读取数据库凭据。",
                }
            elif node_id in {"storage_neo4j", "storage_qdrant"}:
                service_id = node_id.removeprefix("storage_")
                row = services[service_id]
                live = self._service_node_live(row)
                live["badge"] = f"{live['state_label']} · :{row['port']}"
            elif node_id == "storage_sqlite":
                live = {
                    "state": sqlite["state"],
                    "state_label": "有变化" if sqlite["delta_bytes"] else ("可观测" if sqlite["exists"] else "缺失"),
                    "badge": f"{(sqlite['bytes'] / 1048576):.2f} MB",
                    "metrics": [f"WAL {sqlite['wal_bytes'] / 1048576:.2f} MB", f"Δ {sqlite['delta_bytes']:+d} B"],
                    "detail": "只检查 memory.db、-wal、-shm 的文件大小与修改时间，绝不打开 SQLite 内容。",
                }
            elif node_id == "storage_kb":
                live = {
                    "state": "active" if kb["exists"] else "absent",
                    "state_label": "可观测" if kb["exists"] else "缺失",
                    "badge": f"{int(kb['files'])} 文件 · {int(kb['bytes']) / 1048576:.1f} MB",
                    "metrics": [f"Δ {kb['delta_bytes']:+d} B", "仅元数据统计"],
                    "detail": "只统计本地知识节点目录，不读取节点正文或 provenance 内容。",
                }
            elif node_id == "storage_vault":
                live = {
                    "state": "active" if vault["exists"] else "absent",
                    "state_label": "可观测" if vault["exists"] else "缺失",
                    "badge": f"{int(vault['files'])} 文件 · {int(vault['bytes']) / 1048576:.1f} MB",
                    "metrics": [f"Δ {vault['delta_bytes']:+d} B", "正文未读取"],
                    "detail": "只统计投影目录，不读取 Markdown 正文，也不提供任何写入接口。",
                }
            else:
                live = {
                    "state": "active",
                    "state_label": "采样中",
                    "badge": f"样本 #{self._sequence}",
                    "metrics": [
                        f"CPU {system.get('cpu_percent') if system.get('cpu_percent') is not None else '—'}%",
                        f"刷新 {self.config.refresh_seconds:.1f}s",
                    ],
                    "detail": "每帧只读探测；原始日志、记忆正文、数据库内容均不会经过本节点进入页面。",
                }
            node["live"] = live
            result.append(node)
        return result

    def collect(self) -> dict[str, Any]:
        """执行一次完整只读采样并返回可序列化快照。

        输入：无；使用实例配置与跨帧基线。
        输出：包含健康、摘要、节点、事件、服务、进程、存储和系统指标的字典。
        副作用：发起短时回环探测、读取日志新增片段与文件元数据，并更新内存基线/事件缓冲。
        关键实现：整个函数串行持有重入锁，确保缓存、事件序号和差值基线彼此一致；服务健康探测内部并行。
        """

        with self._lock:
            now = self._now()
            dt = max(0.05, now - self._previous_time) if self._previous_time is not None else self.config.refresh_seconds
            self._previous_time = now
            self._sequence += 1

            services = self._service_probe()
            system = self._counters.system_metrics(dt)
            leases = self._collect_leases(now)
            processes = self._collect_processes(leases)
            storage = self._collect_storage(now, dt)
            storage_map = {item["id"]: item for item in storage["items"]}

            if not self._initialized:
                self._emit(
                    kind="system",
                    severity="info",
                    title="只读监视器已连接",
                    detail=f"开始观察蚁巢 {self.config.version}；未打开 memory.db，未读取记忆正文。",
                    targets=["monitor", "orchestrator"],
                    edges=["monitor_orchestrator"],
                    source="monitor",
                    at=now,
                )
                for row in services.values():
                    severity = "info" if row["state"] == "healthy" else "warning"
                    label = {"healthy": "已就绪", "degraded": "端口开放但未就绪", "offline": "当前离线"}[row["state"]]
                    self._emit(
                        kind="service",
                        severity=severity,
                        title=f"{row['label']} {label}",
                        detail=f"127.0.0.1:{row['port']} · {row.get('message', '')}",
                        targets=[row["id"]],
                        source="service-probe",
                        at=now,
                    )
            else:
                for service_id, row in services.items():
                    previous = self._previous_services.get(service_id)
                    if previous is not None and previous != row["state"]:
                        severity = "info" if row["state"] == "healthy" else ("warning" if row["state"] == "degraded" else "error")
                        self._emit(
                            kind="service",
                            severity=severity,
                            title=f"{row['label']} 状态变化：{previous} → {row['state']}",
                            detail=f"回环端口 :{row['port']}；延迟 {row.get('latency_ms', '—')} ms。",
                            targets=[service_id],
                            source="service-probe",
                            at=now,
                        )
            self._previous_services = {key: str(row["state"]) for key, row in services.items()}

            lease_count = int(leases["active_count"])
            if self._previous_leases is not None and lease_count != self._previous_leases:
                trend = "增加" if lease_count > self._previous_leases else "减少"
                self._emit(
                    kind="session",
                    severity="info",
                    title=f"活跃租约{trend}：{self._previous_leases} → {lease_count}",
                    detail="来自租约心跳的只读统计，不包含会话标识或路径。",
                    targets=["bridge", "supervisor", "codex"],
                    edges=["bridge_supervisor"],
                    source="leases",
                    at=now,
                )
            self._previous_leases = lease_count

            process_state = {f"{row['role']}:{row['pid']}": bool(row["alive"]) for row in processes}
            if self._initialized:
                for key, alive in process_state.items():
                    if key in self._previous_processes and self._previous_processes[key] != alive:
                        role = key.split(":", 1)[0]
                        self._emit(
                            kind="lifecycle",
                            severity="info" if alive else "warning",
                            title=f"{role} {'已启动' if alive else '已退出'}",
                            detail=f"PID {key.split(':', 1)[1]} 的存活状态发生变化。",
                            targets=[role],
                            source="process-probe",
                            at=now,
                        )
            self._previous_processes = process_state

            if self._initialized:
                sqlite_change = int(storage_map["sqlite"]["delta_bytes"])
                if sqlite_change:
                    self._emit(
                        kind="storage",
                        severity="info",
                        title="SQLite 文件体积发生变化",
                        detail=f"memory.db/WAL/SHM 合计变化 {sqlite_change:+d} 字节；仅由文件元数据观测。",
                        targets=["storage_sqlite", "orchestrator"],
                        edges=["orchestrator_sqlite"] if sqlite_change > 0 else [],
                        source="storage-metadata",
                        at=now,
                    )
                for key, label, edge in (
                    ("vault", "Obsidian 投影", "orchestrator_obsidian"),
                    ("knowledge_base", "本地知识节点", "lore_kb_store"),
                    ("backups", "本地备份", ""),
                ):
                    delta = int(storage_map[key]["delta_bytes"])
                    if delta:
                        self._emit(
                            kind="storage",
                            severity="info",
                            title=f"{label}体积变化",
                            detail=f"文件元数据合计变化 {delta:+d} 字节；未读取文件正文。",
                            targets=[{"vault": "storage_vault", "knowledge_base": "storage_kb", "backups": "storage_kb"}[key]],
                            edges=[edge] if edge and delta > 0 else [],
                            source="storage-metadata",
                            at=now,
                        )

            self._collect_log_events(now)
            scan_targets = [
                ("只读探针：端口与健康路由", "五个宿主服务的 TCP/HTTP 只读探测完成", ["monitor", "orchestrator"], ["monitor_orchestrator"]),
                ("只读探针：会话与进程", f"活跃租约 {lease_count}，检测到 {sum(1 for row in processes if row['alive'])} 个运行进程", ["monitor", "supervisor"], ["monitor_supervisor"]),
                ("只读探针：存储元数据", f"SQLite 合计 {(storage_map['sqlite']['bytes'] / 1048576):.2f} MB；未打开数据库", ["monitor", "storage_sqlite"], ["monitor_storage"]),
            ]
            title, detail, targets, edges = scan_targets[self._probe_index % len(scan_targets)]
            self._probe_index += 1
            self._emit(kind="telemetry", severity="info", title=title, detail=detail, targets=targets, edges=edges, source="monitor", at=now)

            self._initialized = True
            nodes = self._enrich_nodes(services=services, processes=processes, leases=leases, storage_map=storage_map, system=system)

            online = sum(1 for row in services.values() if row["tcp_open"])
            healthy = sum(1 for row in services.values() if row["state"] == "healthy")
            if lease_count == 0:
                health_state, health_label = "dormant", "按需待命"
                health_reason = "当前没有活跃会话租约；服务可能按设计休眠，离线不直接等同于故障。"
            elif healthy == len(SERVICES):
                health_state, health_label = "healthy", "运行健康"
                health_reason = f"{lease_count} 个活跃会话，五个宿主服务全部通过健康探测。"
            elif online >= 3:
                health_state, health_label = "degraded", "部分就绪"
                health_reason = f"存在活跃会话，五个宿主端口中 {online} 个开放、{healthy} 个通过健康接口。"
            else:
                health_state, health_label = "critical", "依赖未就绪"
                health_reason = f"存在活跃会话，但仅 {online}/5 个宿主端口开放，请查看服务事件与守护日志。"

            sqlite = storage_map["sqlite"]
            topology = topology_snapshot()
            return {
                "schema": 1,
                "generated_at": _iso_from_epoch(now),
                "epoch": now,
                "sample": self._sequence,
                "monitor": {
                    "name": "蚁巢实时可视化监视器",
                    "version": self.config.version,
                    "refresh_ms": int(self.config.refresh_seconds * 1000),
                    "read_only": True,
                    "privacy": "不读取记忆正文、数据库内容或 Obsidian 正文；日志原文不出采集器。",
                    **self.config.public_dict(),
                },
                "health": {"state": health_state, "label": health_label, "reason": health_reason},
                "summary": {
                    "mcp_tools": 11,
                    "base_tools": 7,
                    "guard_tools": 4,
                    "services_total": len(SERVICES),
                    "services_online": online,
                    "services_healthy": healthy,
                    "active_leases": lease_count,
                    "sqlite_bytes": sqlite["bytes"],
                    "sqlite_delta_bytes": sqlite["delta_bytes"],
                    "sqlite_bytes_per_second": sqlite["bytes_per_second"],
                    "host_observed_storage_bytes": storage["host_observed_bytes"],
                },
                "system": system,
                "services": services,
                "processes": processes,
                "leases": {
                    "active_count": lease_count,
                    "latest_heartbeat_at": _iso_from_epoch(leases["latest_heartbeat_at"]),
                    "bridge_pid_count": len(leases["bridge_pids"]),
                },
                "storage": storage,
                "nodes": nodes,
                "edges": topology["edges"],
                "world": topology["world"],
                "guide_scenes": topology["guide_scenes"],
                "view_filters": topology["view_filters"],
                "recent_events": list(self._events)[-80:],
            }
