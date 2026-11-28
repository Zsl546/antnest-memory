"""蚁巢本地常驻服务的 Codex MCP 启动桥。

运行在 MCP 服务进程内：检查本地服务、必要时唤醒独立守护进程，再把控制权交给
进程内的 orchestrator.mcp_server_guardian。不得写入 stdout（MCP JSON-RPC 通道），
诊断信息只写入日志文件。
"""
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


def log(msg: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def port_up(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def all_up() -> bool:
    return all(port_up(p) for p in PORTS)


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


def daemon_running() -> bool:
    """读取守护 PID 并验证进程，避免桥接重复拉起守护实例。"""
    try:
        pid = int(WATCHDOG_PID.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return False
    return pid_alive(pid)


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
