"""蚁巢本地桥接自检：端口连通性与 MCP stdio 握手。

使用项目虚拟环境 Python 运行：
  C:\...\neuro-brain\.venv\Scripts\python.exe <NEURO_SERVICE_ROOT>\verify.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢本地桥接自检：端口连通性与 MCP stdio 握手。 使用项目虚拟环境 Python 运行： C:\... euro-brain\.venv\Scripts\python.exe <NEURO_SERVICE_ROOT> erify.py
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_ports`。
# 目的：检查给定对象或状态是否满足约束
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `PORTS.items`、`socket.create_connection`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：异步函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `check_ports`、`dict`、`env.update`、`str`、`os.environ.get`、`StdioServerParameters`、`stdio_client`、`ClientSession` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
