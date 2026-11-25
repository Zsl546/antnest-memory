"""新 MCP 入口（纯加法）：import 原 mcp_server → install 装配 → serve。

原 mcp_server.py 的 6+1 工具与 dispatch() 七分支一行不改；本入口仅在
config/hardening.yaml enabled=true 时通过运行时装配替换 brain/bridge 单例，
异常 fail-safe 回退。enabled=false 时与原入口行为完全一致。

用法：
  .venv/bin/python -m orchestrator.mcp_server_hardened
"""
from __future__ import annotations

import asyncio
import json
import sys

from . import mcp_server as _mcp
from .hardening import hardened_runtime as _rt


def _install_or_report():
    rep = _rt.install(mcp_module=_mcp)
    # 装配结论走 stderr，不污染 MCP stdio 协议流
    print("[hardening] " + json.dumps(rep, ensure_ascii=False), file=sys.stderr)
    return rep


async def _serve():
    # [R2·V1] 统一委托原入口的 serve()：SDK 2.3.0 下 Server 实例在 serve() 内，
    # 模块级无 _mcp.server 属性；直接调用 serve() 消除不存在的属性引用。
    await _mcp.serve()


def main():
    _install_or_report()
    if not getattr(_mcp, "HAS_MCP", False):
        print("[hardening] MCP SDK 不可用，仅完成装配检查，未启动 stdio server",
              file=sys.stderr)
        return 0
    asyncio.run(_serve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
