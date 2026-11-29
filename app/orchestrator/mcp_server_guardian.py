"""守护 MCP 新入口（纯加法）：import 原 mcp_server → guardian install → serve。

原 mcp_server.py 的 7 工具与 dispatch 七分支业务语义一行不改；本入口仅在启动时
通过 guardian_runtime.install() 装配「运行时装配 + 源码埋点双保险」并追加 4 守护工具。
装配异常 fail-safe 回退，业务工具照常可用（源码埋点兜底观测）。

用法：
  .venv/bin/python -m orchestrator.mcp_server_guardian
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：守护 MCP 新入口（纯加法）：import 原 mcp_server → guardian install → serve。 原 mcp_server.py 的 7 工具与 dispatch 七分支业务语义一行不改；本入口仅在启动时 通过 guardian_runtime.install() 装配「运行时装配 + 源码埋点双保险」并追加 4 守护工具。 装配异常 fail-safe 回退，业务工具照常可用（源码埋点兜底观测）。 用法： .venv/bin/python -m
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import asyncio
import json
import sys

from . import mcp_server as _mcp
from .guardian import guardian_runtime as _rt


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_install_or_report`。
# 目的：封装内部步骤 `_install_or_report`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_rt.install`、`print`、`json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _install_or_report():
    rep = _rt.install(mcp_module=_mcp)
    # 装配结论走 stderr，不污染 MCP stdio 协议流
    print("[guardian] " + json.dumps(rep, ensure_ascii=False), file=sys.stderr)
    return rep


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：异步函数 `_serve`。
# 目的：封装内部步骤 `_serve`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_mcp.serve`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
async def _serve():
    # [R2·V1] 统一委托原入口的 serve()（SDK 2.3.0：Server 实例在 serve() 内）。
    await _mcp.serve()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_install_or_report`、`_hr.install`、`print`、`json.dumps`、`str`、`getattr`、`asyncio.run`、`_serve`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
