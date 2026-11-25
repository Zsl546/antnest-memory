"""宿主注入的 MCP 工具函数 → library_bridge.McpLibraryBackend 所需 client 对象（纯加法）。

凭证不进代码：三个 callable 由宿主注入（library_search / clip_page / library_upload）。
本模块只做薄包装与参数校验，不做任何语义判断；异常由 backend 层降级为 ClipResult(ok=False)。
"""
from __future__ import annotations


class LibraryMcpClient:
    """把宿主 callable 包装成 McpLibraryBackend 契约对象。

    宿主签名约定（与 library_bridge.McpLibraryBackend 调用一致）：
      library_search(query=..., targets=[...])
      clip_page(url=..., parent_node_id=...)
      library_upload(path=..., parent_node_id=..., node_kind="doc")
    """

    def __init__(self, search, clip, upload):
        for name, fn in (("search", search), ("clip", clip), ("upload", upload)):
            if not callable(fn):
                raise ValueError(f"LibraryMcpClient 需要 callable：{name} 不是可调用对象")
        self._search, self._clip, self._upload = search, clip, upload

    @classmethod
    def from_callables(cls, search, clip, upload) -> "LibraryMcpClient":
        """工厂：由宿主注入三个工具函数（凭证留在宿主侧）。"""
        return cls(search, clip, upload)

    def library_search(self, query: str, *, targets: list[str]) -> list[dict]:
        return self._search(query=query, targets=targets)

    def clip_page(self, url: str, *, parent_node_id: str, content: str | None = None):
        # content 是桥接层可选参数，宿主 clip 工具签名不含它，不向下透传
        return self._clip(url=url, parent_node_id=parent_node_id)

    def library_upload(self, path: str, *, parent_node_id: str, node_kind: str = "doc"):
        return self._upload(path=path, parent_node_id=parent_node_id, node_kind=node_kind)
