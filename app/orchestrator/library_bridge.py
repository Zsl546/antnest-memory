"""资料库（Library）桥接：search / clip / upload（纯加法，可注入 backend）。

关键设计（管家节点拍板）：本环境可能无法访问真实资料库 MCP，因此
  - 提供 LocalFSBackend：用本地目录模拟项目 folder 隔离，search 做确定性本地检索，
    clip/upload 落地为本地文件。无外部凭证也能端到端跑通、可验证。
  - 保留 McpLibraryBackend：注入真实 mcp_client 即转发到 library_search/clip_page/
    library_upload，接口抽象与本地实现一致（可替换、可注入）。
  - targets 隔离：search 只在给定 folder nodeId 范围内命中，项目间不串味。

不 import、不修改任何现有 NeuroBrain / store / router 的行为。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from typing import Protocol

from .dedup import tokenize

_SAFE = re.compile(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+")


def _safe_name(value: str) -> str:
    """folder/node id 落到本地目录名，防路径穿越（确定性结构校验）。"""
    name = _SAFE.sub("_", str(value)).strip("_")
    return name or "_root"


@dataclass
class ClipResult:
    node_id: str
    parent_node_id: str
    ok: bool
    error: str | None = None


class LibraryBackend(Protocol):
    """桥接层契约：任何 backend 实现这三个方法即可注入。"""
    def search(self, query: str, *, targets: list[str]) -> list[dict]: ...
    def clip(self, url: str, *, parent_node_id: str, content: str | None = None) -> ClipResult: ...
    def upload(self, path: str, *, parent_node_id: str,
               node_kind: str = "doc") -> ClipResult: ...


# ---------------- 本地降级 backend ----------------
class LocalFSBackend:
    """本地文件系统 adapter：root 下每个子目录 = 一个项目 folder（隔离边界）。
    每篇剪藏/文档落为一个 .node.json 文件；search 遍历 targets 目录做确定性检索。"""

    def __init__(self, root: str | None = None):
        self.root = root or os.getenv(
            "NEURO_LIBRARY_ROOT", os.path.join(tempfile.gettempdir(), "neuro-library"))
        os.makedirs(self.root, exist_ok=True)

    def _folder(self, parent_node_id: str) -> str:
        path = os.path.join(self.root, _safe_name(parent_node_id))
        os.makedirs(path, exist_ok=True)
        return path

    @staticmethod
    def _node_id(seed: str) -> str:
        return "n_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _vector(text: str, dim: int = 64) -> list[float]:
        """确定性词袋 hash 投影向量（本地轻量'向量检索'，无外部依赖）。"""
        vec = [0.0] * dim
        for tok in set(tokenize(text)):
            h = int.from_bytes(hashlib.md5(tok.encode("utf-8")).digest()[:8], "big")
            vec[h % dim] += 1.0 if (h >> 7) & 1 else -1.0
        return vec

    def _score(self, query: str, text: str) -> float:
        a, b = self._vector(query), self._vector(text)
        dot = sum(x * y for x, y in zip(a, b))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(y * y for y in b) ** 0.5
        if na == 0 or nb == 0:
            return 0.0
        cos = dot / (na * nb)
        sa, sb = set(tokenize(query)), set(tokenize(text))
        jac = len(sa & sb) / len(sa | sb) if (sa | sb) else 0.0
        return round(max(0.0, 0.6 * cos + 0.4 * jac), 4)

    def search(self, query: str, *, targets: list[str]) -> list[dict]:
        """只在 targets 指定的 folder 内检索；targets 为空 = 无可见范围 → 空。"""
        hits: list[dict] = []
        if not targets:
            return hits
        seen = set()
        for target in targets:
            folder = os.path.join(self.root, _safe_name(target))
            if not os.path.isdir(folder) or _safe_name(target) in seen:
                continue
            seen.add(_safe_name(target))
            for fname in sorted(os.listdir(folder)):
                if not fname.endswith(".node.json"):
                    continue
                try:
                    with open(os.path.join(folder, fname), encoding="utf-8") as f:
                        node = json.load(f)
                except Exception:
                    continue
                text = str(node.get("content") or "")
                score = self._score(query, text)
                if score > 0.01:
                    hits.append({"node_id": node.get("node_id"),
                                 "parent_node_id": target,
                                 "content": text[:800],
                                 "kind": node.get("kind", "doc"),
                                 "source_url": node.get("source_url"),
                                 "score": score})
        hits.sort(key=lambda h: h["score"], reverse=True)
        return hits

    def clip(self, url: str, *, parent_node_id: str,
             content: str | None = None) -> ClipResult:
        """网页剪藏为 link 节点；content 可选（清洗正文，供本地检索命中主题词）。"""
        try:
            node_id = self._node_id("clip|" + url + "|" + parent_node_id)
            node = {"node_id": node_id, "parent_node_id": parent_node_id,
                    "kind": "link", "source_url": url,
                    "content": content or url, "created_at": time.time()}
            path = os.path.join(self._folder(parent_node_id), node_id + ".node.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(node, f, ensure_ascii=False, sort_keys=True)
            return ClipResult(node_id, parent_node_id, True, None)
        except Exception as e:
            return ClipResult("", parent_node_id, False, str(e)[:200])

    def upload(self, path: str, *, parent_node_id: str,
               node_kind: str = "doc") -> ClipResult:
        """本地文件导入为 doc/database 节点（读文本内容落为 .node.json）。"""
        try:
            if node_kind not in ("doc", "database"):
                raise ValueError(f"未知 node_kind: {node_kind}")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            node_id = self._node_id("upload|" + path + "|" + parent_node_id)
            node = {"node_id": node_id, "parent_node_id": parent_node_id,
                    "kind": node_kind, "source_url": None,
                    "content": text, "created_at": time.time()}
            out = os.path.join(self._folder(parent_node_id), node_id + ".node.json")
            with open(out, "w", encoding="utf-8") as f:
                json.dump(node, f, ensure_ascii=False, sort_keys=True)
            return ClipResult(node_id, parent_node_id, True, None)
        except Exception as e:
            return ClipResult("", parent_node_id, False, str(e)[:200])


# ---------------- 真实 MCP backend（可注入 client，非占位）----------------
class McpLibraryBackend:
    """注入宿主 mcp_client（提供 library_search/clip_page/library_upload）即转发到真实资料库。
    无 client 时构造即报错——明确失败，绝不静默占位。"""
    def __init__(self, mcp_client):
        required = ("library_search", "clip_page", "library_upload")
        missing = [m for m in required if not callable(getattr(mcp_client, m, None))]
        if missing:
            raise ValueError(f"mcp_client 缺必要方法: {missing}")
        self.client = mcp_client

    def search(self, query: str, *, targets: list[str]) -> list[dict]:
        return self.client.library_search(query=query, targets=targets)

    def clip(self, url: str, *, parent_node_id: str,
             content: str | None = None) -> ClipResult:
        try:
            r = self.client.clip_page(url=url, parent_node_id=parent_node_id)
            r = dict(r or {})
            return ClipResult(str(r.get("node_id", "")), parent_node_id,
                              bool(r.get("ok", True)), r.get("error"))
        except Exception as e:
            return ClipResult("", parent_node_id, False, str(e)[:200])

    def upload(self, path: str, *, parent_node_id: str,
               node_kind: str = "doc") -> ClipResult:
        try:
            r = self.client.library_upload(path=path, parent_node_id=parent_node_id,
                                           node_kind=node_kind)
            r = dict(r or {})
            return ClipResult(str(r.get("node_id", "")), parent_node_id,
                              bool(r.get("ok", True)), r.get("error"))
        except Exception as e:
            return ClipResult("", parent_node_id, False, str(e)[:200])


# ---------------- 全局可注入后端 + 模块级封装 ----------------
_backend: LibraryBackend | None = None


def set_backend(backend: LibraryBackend) -> None:
    """注入 backend（LocalFSBackend / McpLibraryBackend / 自定义实现）。"""
    global _backend
    _backend = backend


def get_backend() -> LibraryBackend:
    global _backend
    if _backend is None:
        _backend = LocalFSBackend()  # 默认本地降级，无需任何凭证
    return _backend


def search(query: str, *, targets: list[str]) -> list[dict]:
    """语义检索（本地为确定性向量+关键词混合）；targets 限定 space/nodeId 实现隔离。
    backend 异常按设计降级为空命中，不向上传播（与 verify_isolation 一致）。"""
    try:
        return get_backend().search(query, targets=targets or [])
    except Exception:
        return []


def clip(url: str, *, parent_node_id: str,
         content: str | None = None) -> ClipResult:
    """网页剪藏为 link 节点到指定项目 folder；异常降级为 ok=False。"""
    try:
        return get_backend().clip(url, parent_node_id=parent_node_id, content=content)
    except Exception as e:
        return ClipResult("", parent_node_id, False, str(e)[:200])


def upload(path: str, *, parent_node_id: str, node_kind: str = "doc") -> ClipResult:
    """本地文件导入为 doc/database 节点；node_kind ∈ {doc,database}；异常降级为 ok=False。"""
    try:
        return get_backend().upload(path, parent_node_id=parent_node_id, node_kind=node_kind)
    except Exception as e:
        return ClipResult("", parent_node_id, False, str(e)[:200])
