"""资料库 backend 工厂（纯加法）：按 extensions.yaml 选择 LocalFS / MCP。

backend=local（默认）→ LocalFSBackend（零凭证可跑）；
backend=mcp 且宿主注入 client → McpLibraryBackend（真实转发）；
backend=mcp 但无 client / client 无效 → 明确 warning + 降级 LocalFSBackend（不静默假装连上）。
"""
from __future__ import annotations

import warnings

from .library_bridge import LocalFSBackend, McpLibraryBackend


def _backend_name(config) -> str:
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
