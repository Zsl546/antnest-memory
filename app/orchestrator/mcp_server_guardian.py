"""守护 MCP 新入口（纯加法）：import 原 mcp_server → guardian install → serve。

原 mcp_server.py 的 7 工具与 dispatch 七分支业务语义一行不改；本入口仅在启动时
通过 guardian_runtime.install() 装配「运行时装配 + 源码埋点双保险」并追加 4 守护工具。
装配异常 fail-safe 回退，业务工具照常可用（源码埋点兜底观测）。

用法：
  .venv/bin/python -m orchestrator.mcp_server_guardian
"""
from __future__ import annotations

import asyncio
import json
import sys

from . import mcp_server as _mcp
from .guardian import guardian_runtime as _rt


def _install_or_report():
    rep = _rt.install(mcp_module=_mcp)
    # 装配结论走 stderr，不污染 MCP stdio 协议流
    print("[guardian] " + json.dumps(rep, ensure_ascii=False), file=sys.stderr)
    return rep


async def _serve():
    # [R2·V1] 统一委托原入口的 serve()（SDK 2.3.0：Server 实例在 serve() 内）。
    await _mcp.serve()


def main():
    _install_or_report()
    # 纯加法：在守护装配之后接入强化运行时（WAL 回放 / 有界人审队列）。
    # install() 自带 fail-safe：enabled=false 或任何异常均不替换原对象。
    try:
        from .hardening import hardened_runtime as _hr
        _rep2 = _hr.install(mcp_module=_mcp)
        print("[hardening] " + json.dumps(_rep2, ensure_ascii=False), file=sys.stderr)
    except Exception as e:
        print("[hardening] 装配失败，已回退: " + str(e), file=sys.stderr)
    if not getattr(_mcp, "HAS_MCP", False):
        print("[guardian] MCP SDK 不可用，仅完成装配检查，未启动 stdio server",
              file=sys.stderr)
        return 0
    asyncio.run(_serve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
