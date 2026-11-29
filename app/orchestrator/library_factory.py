"""资料库 backend 工厂（纯加法）：按 extensions.yaml 选择 LocalFS / MCP。

backend=local（默认）→ LocalFSBackend（零凭证可跑）；
backend=mcp 且宿主注入 client → McpLibraryBackend（真实转发）；
backend=mcp 但无 client / client 无效 → 明确 warning + 降级 LocalFSBackend（不静默假装连上）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：资料库 backend 工厂（纯加法）：按 extensions.yaml 选择 LocalFS / MCP。 backend=local（默认）→ LocalFSBackend（零凭证可跑）； backend=mcp 且宿主注入 client → McpLibraryBackend（真实转发）； backend=mcp 但无 client / client 无效 → 明确 warning + 降级 LocalFSBackend（不静默假装连上）。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import warnings

from .library_bridge import LocalFSBackend, McpLibraryBackend


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_backend_name`。
# 目的：封装内部步骤 `_backend_name`，限制实现细节的可见范围
# 输入：`config`。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `get`、`isinstance`、`nested.get`、`str(name or 'local').strip().lower`、`str(name or 'local').strip`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _backend_name(config) -> str:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `get`。
    # 目的：获取并返回指定对象、配置或派生值
    # 输入：`key`、`default`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `isinstance`、`config.get`、`getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def get(key, default=None):
        return config.get(key, default) if isinstance(config, dict) else getattr(config, key, default)

    name = get("backend")
    if name is None:  # 兼容嵌套写法 library: {backend: mcp}
        nested = get("library")
        if isinstance(nested, dict):
            name = nested.get("backend", "local")
        elif nested is not None:
            name = nested
    return str(name or "local").strip().lower()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_library_backend`。
# 目的：返回 LibraryBackend 实例；无 client 时降级 LocalFS 并发出 RuntimeWarning。
# 输入：`config`、关键字参数 `client`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_backend_name`、`LocalFSBackend`、`warnings.warn`、`McpLibraryBackend`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_library_backend(config, *, client=None):
    """返回 LibraryBackend 实例；无 client 时降级 LocalFS 并发出 RuntimeWarning。"""
    name = _backend_name(config)
    if name not in ("mcp", "library"):
        return LocalFSBackend()
    if client is None:
        warnings.warn(
            "[library] backend=mcp 但未注入 client，降级 LocalFSBackend（未连接真实资料库）",
            RuntimeWarning)
        return LocalFSBackend()
    try:
        return McpLibraryBackend(client)
    except ValueError as e:
        warnings.warn(f"[library] client 契约不完整（{e}），降级 LocalFSBackend", RuntimeWarning)
        return LocalFSBackend()
