"""Codex MCP bootstrap for the local Neuro-Brain resident service.

Runs INSIDE the MCP server process: verify local services, wake the standalone
daemon if needed, then hand over to orchestrator.mcp_server_guardian in-process.
Never writes to stdout (MCP JSON-RPC channel); diagnostics go to a log file.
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


def ensure_services() -> None:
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
