"""Self-check for the local Neuro-Brain bridge: ports + MCP stdio handshake.

Run with the project venv python:
  C:\...\neuro-brain\.venv\Scripts\python.exe <NEURO_SERVICE_ROOT>\verify.py
"""
from __future__ import annotations

import asyncio
import os
import socket
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from paths import BRIDGE_PATH as BRIDGE, MAIN_DB, PROJECT_ROOT as ROOT, PYTHON_EXE as PY, VAULT
PORTS = {"neo4j": 7687, "qdrant": 6333, "hindsight": 8888, "lore": 8765, "mos": 8001}


def check_ports() -> bool:
    ok = True
    for name, port in PORTS.items():
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.6):
                print("OK   %-10s :%s" % (name, port))
        except OSError:
            print("DOWN %-10s :%s" % (name, port))
            ok = False
    return ok


async def main() -> int:
    ports_ok = check_ports()

    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(ROOT),
        "PYTHONUTF8": "1",
        "NEURO_DB_PATH": str(MAIN_DB),
        "NEURO_VAULT_PATH": str(VAULT),
        "NEURO_ENABLE_HINDSIGHT": "1",
        "NEURO_ENABLE_LORE": "1",
        "NEURO_ENABLE_MOS": "1",
        "HINDSIGHT_URL": "http://127.0.0.1:8888",
        "LORE_API_URL": "http://127.0.0.1:8765",
        "LORE_API_KEY": os.environ.get("LORE_API_KEY", ""),
        "MOS_API_URL": "http://127.0.0.1:8001",
    })
    params = StdioServerParameters(command=str(PY), args=[str(BRIDGE)], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print("SERVER", init.server_info.name, init.server_info.version)
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print("TOOL_COUNT", len(names))
            for n in names:
                print("  -", n)
            basic = [n for n in names if n.startswith("neuro_") and not n.startswith("neuro_guard_")]
            guard = [n for n in names if n.startswith("neuro_guard_")]
            print("BASIC_COUNT", len(basic), "GUARD_COUNT", len(guard))

            if "neuro_status" in names:
                try:
                    res = await session.call_tool("neuro_status", {})
                    text = "".join(getattr(c, "text", "") for c in res.content)
                    print("NEURO_STATUS", text[:600].replace("\n", " "))
                except Exception as exc:
                    print("NEURO_STATUS_SKIP", repr(exc))

            if "neuro_guard_status" in names:
                try:
                    res = await session.call_tool("neuro_guard_status", {"detail": "summary"})
                    text = "".join(getattr(c, "text", "") for c in res.content)
                    print("GUARD_STATUS_SNIPPET", text[:400].replace("\n", " "))
                except Exception as exc:
                    print("GUARD_STATUS_SKIP", repr(exc))

    print("RESULT", "PASS" if (ports_ok and len(names) == 11) else "PARTIAL")
    return 0 if (ports_ok and len(names) == 11) else 2


sys.exit(asyncio.run(main()))
