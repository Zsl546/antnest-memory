"""资料库（Library）桥接：search / clip / upload（纯加法，可注入 backend）。

关键设计（管家节点拍板）：本环境可能无法访问真实资料库 MCP，因此
  - 提供 LocalFSBackend：用本地目录模拟项目 folder 隔离，search 做确定性本地检索，
    clip/upload 落地为本地文件。无外部凭证也能端到端跑通、可验证。
  - 保留 McpLibraryBackend：注入真实 mcp_client 即转发到 library_search/clip_page/
    library_upload，接口抽象与本地实现一致（可替换、可注入）。
  - targets 隔离：search 只在给定 folder nodeId 范围内命中，项目间不串味。

不 import、不修改任何现有 NeuroBrain / store / router 的行为。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：资料库（Library）桥接：search / clip / upload（纯加法，可注入 backend）。 关键设计（管家节点拍板）：本环境可能无法访问真实资料库 MCP，因此 - 提供 LocalFSBackend：用本地目录模拟项目 folder 隔离，search 做确定性本地检索， clip/upload 落地为本地文件。无外部凭证也能端到端跑通、可验证。 - 保留 McpLibraryBackend：注入真实 mcp_client 即转发到 library_se
# 主要实现逻辑：先加载依赖与符号，定义 4 个类，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_safe_name`。
# 目的：folder/node id 落到本地目录名，防路径穿越（确定性结构校验）。
# 输入：`value`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `_SAFE.sub('_', str(value)).strip`、`_SAFE.sub`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _safe_name(value: str) -> str:
    """folder/node id 落到本地目录名，防路径穿越（确定性结构校验）。"""
    name = _SAFE.sub("_", str(value)).strip("_")
    return name or "_root"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ClipResult`。
# 目的：定义 `ClipResult` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ClipResult:
    node_id: str
    parent_node_id: str
    ok: bool
    error: str | None = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LibraryBackend`。
# 目的：桥接层契约：任何 backend 实现这三个方法即可注入。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LibraryBackend(Protocol):
    """桥接层契约：任何 backend 实现这三个方法即可注入。"""
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `search`。
    # 目的：实现 `search` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、关键字参数 `targets`（list[str]）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def search(self, query: str, *, targets: list[str]) -> list[dict]: ...
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `clip`。
    # 目的：实现 `clip` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def clip(self, url: str, *, parent_node_id: str, content: str | None = None) -> ClipResult: ...
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `upload`。
    # 目的：实现 `upload` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def upload(self, path: str, *, parent_node_id: str,
               node_kind: str = "doc") -> ClipResult: ...


# ---------------- 本地降级 backend ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LocalFSBackend`。
# 目的：本地文件系统 adapter：root 下每个子目录 = 一个项目 folder（隔离边界）。 每篇剪藏/文档落为一个 .node.json 文件；search 遍历 targets 目录做确定性检索。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `os.getenv`、`os.path.join`、`tempfile.gettempdir`、`os.makedirs`、`_safe_name`、`hashlib.sha256(seed.encode('utf-8')).hexdigest`、`hashlib.sha256`、`seed.encode` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LocalFSBackend:
    """本地文件系统 adapter：root 下每个子目录 = 一个项目 folder（隔离边界）。
    每篇剪藏/文档落为一个 .node.json 文件；search 遍历 targets 目录做确定性检索。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`root`（str | None），默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `os.getenv`、`os.path.join`、`tempfile.gettempdir`、`os.makedirs`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, root: str | None = None):
        self.root = root or os.getenv(
            "NEURO_LIBRARY_ROOT", os.path.join(tempfile.gettempdir(), "neuro-library"))
        os.makedirs(self.root, exist_ok=True)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_folder`。
    # 目的：封装内部步骤 `_folder`，限制实现细节的可见范围
    # 输入：实例自身、`parent_node_id`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `os.path.join`、`_safe_name`、`os.makedirs`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _folder(self, parent_node_id: str) -> str:
        path = os.path.join(self.root, _safe_name(parent_node_id))
        os.makedirs(path, exist_ok=True)
        return path

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_node_id`。
    # 目的：封装内部步骤 `_node_id`，限制实现细节的可见范围
    # 输入：`seed`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `hashlib.sha256(seed.encode('utf-8')).hexdigest`、`hashlib.sha256`、`seed.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _node_id(seed: str) -> str:
        return "n_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_vector`。
    # 目的：确定性词袋 hash 投影向量（本地轻量'向量检索'，无外部依赖）。
    # 输入：`text`（str）、`dim`（int），默认 `64`。
    # 输出：返回类型声明为 `list[float]`。
    # 副作用：函数体直接调用 `set`、`tokenize`、`int.from_bytes`、`hashlib.md5(tok.encode('utf-8')).digest`、`hashlib.md5`、`tok.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _vector(text: str, dim: int = 64) -> list[float]:
        """确定性词袋 hash 投影向量（本地轻量'向量检索'，无外部依赖）。"""
        vec = [0.0] * dim
        for tok in set(tokenize(text)):
            h = int.from_bytes(hashlib.md5(tok.encode("utf-8")).digest()[:8], "big")
            vec[h % dim] += 1.0 if (h >> 7) & 1 else -1.0
        return vec

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_score`。
    # 目的：封装内部步骤 `_score`，限制实现细节的可见范围
    # 输入：实例自身、`query`（str）、`text`（str）。
    # 输出：返回类型声明为 `float`。
    # 副作用：函数体直接调用 `self._vector`、`sum`、`zip`、`set`、`tokenize`、`len`、`round`、`max`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `search`。
    # 目的：只在 targets 指定的 folder 内检索；targets 为空 = 无可见范围 → 空。
    # 输入：实例自身、`query`（str）、关键字参数 `targets`（list[str]）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `set`、`os.path.join`、`_safe_name`、`os.path.isdir`、`seen.add`、`sorted`、`os.listdir`、`fname.endswith` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `clip`。
    # 目的：网页剪藏为 link 节点；content 可选（清洗正文，供本地检索命中主题词）。
    # 输入：实例自身、`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体直接调用 `self._node_id`、`time.time`、`os.path.join`、`self._folder`、`open`、`json.dump`、`ClipResult`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `upload`。
    # 目的：本地文件导入为 doc/database 节点（读文本内容落为 .node.json）。
    # 输入：实例自身、`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体直接调用 `ValueError`、`open`、`f.read`、`self._node_id`、`time.time`、`os.path.join`、`self._folder`、`json.dump` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `McpLibraryBackend`。
# 目的：注入宿主 mcp_client（提供 library_search/clip_page/library_upload）即转发到真实资料库。 无 client 时构造即报错——明确失败，绝不静默占位。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `callable`、`getattr`、`ValueError`、`self.client.library_search`、`self.client.clip_page`、`dict`、`ClipResult`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class McpLibraryBackend:
    """注入宿主 mcp_client（提供 library_search/clip_page/library_upload）即转发到真实资料库。
    无 client 时构造即报错——明确失败，绝不静默占位。"""
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`mcp_client`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `callable`、`getattr`、`ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, mcp_client):
        required = ("library_search", "clip_page", "library_upload")
        missing = [m for m in required if not callable(getattr(mcp_client, m, None))]
        if missing:
            raise ValueError(f"mcp_client 缺必要方法: {missing}")
        self.client = mcp_client

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `search`。
    # 目的：实现 `search` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、关键字参数 `targets`（list[str]）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `self.client.library_search`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def search(self, query: str, *, targets: list[str]) -> list[dict]:
        return self.client.library_search(query=query, targets=targets)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `clip`。
    # 目的：实现 `clip` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体直接调用 `self.client.clip_page`、`dict`、`ClipResult`、`str`、`r.get`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def clip(self, url: str, *, parent_node_id: str,
             content: str | None = None) -> ClipResult:
        try:
            r = self.client.clip_page(url=url, parent_node_id=parent_node_id)
            r = dict(r or {})
            return ClipResult(str(r.get("node_id", "")), parent_node_id,
                              bool(r.get("ok", True)), r.get("error"))
        except Exception as e:
            return ClipResult("", parent_node_id, False, str(e)[:200])

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `upload`。
    # 目的：实现 `upload` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
    # 输出：返回类型声明为 `ClipResult`。
    # 副作用：函数体直接调用 `self.client.library_upload`、`dict`、`ClipResult`、`str`、`r.get`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_backend`。
# 目的：注入 backend（LocalFSBackend / McpLibraryBackend / 自定义实现）。
# 输入：`backend`（LibraryBackend）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_backend(backend: LibraryBackend) -> None:
    """注入 backend（LocalFSBackend / McpLibraryBackend / 自定义实现）。"""
    global _backend
    _backend = backend


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `get_backend`。
# 目的：获取并返回指定对象、配置或派生值
# 输入：无显式参数。
# 输出：返回类型声明为 `LibraryBackend`。
# 副作用：函数体直接调用 `LocalFSBackend`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def get_backend() -> LibraryBackend:
    global _backend
    if _backend is None:
        _backend = LocalFSBackend()  # 默认本地降级，无需任何凭证
    return _backend


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `search`。
# 目的：语义检索（本地为确定性向量+关键词混合）；targets 限定 space/nodeId 实现隔离。 backend 异常按设计降级为空命中，不向上传播（与 verify_isolation 一致）。
# 输入：`query`（str）、关键字参数 `targets`（list[str]）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `get_backend().search`、`get_backend`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def search(query: str, *, targets: list[str]) -> list[dict]:
    """语义检索（本地为确定性向量+关键词混合）；targets 限定 space/nodeId 实现隔离。
    backend 异常按设计降级为空命中，不向上传播（与 verify_isolation 一致）。"""
    try:
        return get_backend().search(query, targets=targets or [])
    except Exception:
        return []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `clip`。
# 目的：网页剪藏为 link 节点到指定项目 folder；异常降级为 ok=False。
# 输入：`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
# 输出：返回类型声明为 `ClipResult`。
# 副作用：函数体直接调用 `get_backend().clip`、`get_backend`、`ClipResult`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def clip(url: str, *, parent_node_id: str,
         content: str | None = None) -> ClipResult:
    """网页剪藏为 link 节点到指定项目 folder；异常降级为 ok=False。"""
    try:
        return get_backend().clip(url, parent_node_id=parent_node_id, content=content)
    except Exception as e:
        return ClipResult("", parent_node_id, False, str(e)[:200])


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `upload`。
# 目的：本地文件导入为 doc/database 节点；node_kind ∈ {doc,database}；异常降级为 ok=False。
# 输入：`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
# 输出：返回类型声明为 `ClipResult`。
# 副作用：函数体直接调用 `get_backend().upload`、`get_backend`、`ClipResult`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def upload(path: str, *, parent_node_id: str, node_kind: str = "doc") -> ClipResult:
    """本地文件导入为 doc/database 节点；node_kind ∈ {doc,database}；异常降级为 ok=False。"""
    try:
        return get_backend().upload(path, parent_node_id=parent_node_id, node_kind=node_kind)
    except Exception as e:
        return ClipResult("", parent_node_id, False, str(e)[:200])
