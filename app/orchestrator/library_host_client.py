"""宿主资料库客户端（纯加法）：把本机资料库 CLI 包装成 LibraryMcpClient 契约。

设计要点（与 library_mcp_client.py 的约定对齐）：
  - 三个 callable：library_search / clip_page / library_upload，全部经本机资料库 CLI
    （space_api.py）转发到真实资料库；凭证由宿主会话环境变量提供，绝不落代码/配置。
  - 仅在检测到宿主凭证（WORKBUDDY_CONFIG_DIR + CODEBUDDY_SESSION_ID）时才构造 client；
    缺失时 build_host_backend() 返回 None，由调用方按既有降级语义处理，不静默假装连上。
  - targets（项目 folder nodeId）通过 --node-ids 传 JSON 数组字符串，保证项目隔离。
  - clip_page 的真实资料库 API（doc.create-link）不支持指定父节点，parent_node_id
    仅用于构造标题前缀与返回回执；这是真实 API 的能力边界，已在 docstring 标注。
  - upload 走 get-upload-credential → COS PUT → import-local-file 三步；任一步失败
    返回 ok=False，由 McpLibraryBackend 归一化为 ClipResult，不抛异常打断调度。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：宿主资料库客户端（纯加法）：把本机资料库 CLI 包装成 LibraryMcpClient 契约。 设计要点（与 library_mcp_client.py 的约定对齐）： - 三个 callable：library_search / clip_page / library_upload，全部经本机资料库 CLI （space_api.py）转发到真实资料库；凭证由宿主会话环境变量提供，绝不落代码/配置。 - 仅在检测到宿主凭证（WORKBUDDY_CONFIG_DIR +
# 主要实现逻辑：先加载依赖与符号，定义 9 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# 资料库 CLI 路径；允许宿主用 NEURO_SPACE_API 覆盖（换机/换安装目录时只改环境变量）。
_DEFAULT_SPACE_API = os.environ.get("NEURO_SPACE_API", "")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `space_api_path`。
# 目的：实现 `space_api_path` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.getenv`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def space_api_path() -> str:
    """解析 WorkBuddy 资料库 CLI，避免把某一台电脑的用户目录写入发行版。

    优先级：
      1. 调用时显式设置的 `NEURO_SPACE_API`；
      2. 模块加载时已有的同名环境变量；
      3. `%LOCALAPPDATA%` 下 WorkBuddy 的标准安装位置。

    返回值可能为空串；调用方会据此判定宿主后端不可用并走既有降级路径。
    这里只检查文件是否存在，不读取 CLI 内容，也不接触任何会话凭据。
    """
    configured = os.getenv("NEURO_SPACE_API", "").strip()
    if configured:
        return configured
    if _DEFAULT_SPACE_API:
        return _DEFAULT_SPACE_API
    local_app_data = os.getenv("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidate = (
            Path(local_app_data)
            / "Programs"
            / "WorkBuddy"
            / "resources"
            / "app.asar.unpacked"
            / "resources"
            / "plugins"
            / "workbuddy-builtin"
            / "skills"
            / "library"
            / "space_api.py"
        )
        if candidate.is_file():
            return str(candidate)
    return ""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `has_host_credentials`。
# 目的：只检测凭证是否存在，不读取/不打印凭证值。
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `bool`、`os.getenv`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def has_host_credentials() -> bool:
    """只检测凭证是否存在，不读取/不打印凭证值。"""
    return bool(os.getenv("WORKBUDDY_CONFIG_DIR") and os.getenv("CODEBUDDY_SESSION_ID"))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_call`。
# 目的：同步调用资料库 CLI；返回解析后的 JSON dict。参数值一律命令行传入，不写文件。
# 输入：`api`（str）、关键字参数 `raw`（bool），默认 `True`、额外关键字参数 `**kwargs`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `space_api_path`、`cmd.append`、`kwargs.items`、`cmd.extend`、`key.replace`、`str`、`subprocess.run`、`RuntimeError` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _call(api: str, *, raw: bool = True, **kwargs) -> dict:
    """同步调用资料库 CLI；返回解析后的 JSON dict。参数值一律命令行传入，不写文件。"""
    cmd = [sys.executable, space_api_path(), api]
    if raw:
        cmd.append("--raw")
    for key, value in kwargs.items():
        if value is None:
            continue
        cmd.extend(["--" + key.replace("_", "-"), str(value)])
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(f"资料库 CLI 退出码 {proc.returncode}: {(proc.stderr or '')[:200]}")
    out = (proc.stdout or "").strip()
    try:
        return json.loads(out)
    except Exception:
        return {"code": -1, "msg": out[:300]}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_unwrap`。
# 目的：资料库返回统一信封：code=0 / msg=OK / data=...；非 raw 时为 {'error': ...}。
# 输入：`payload`（dict）。
# 输出：返回类型声明为 `tuple[bool, dict, str]`。
# 副作用：函数体直接调用 `str`、`payload.get`、`isinstance`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _unwrap(payload: dict) -> tuple[bool, dict, str]:
    """资料库返回统一信封：code=0 / msg=OK / data=...；非 raw 时为 {'error': ...}。"""
    if "error" in payload:
        return False, {}, str(payload["error"])[:200]
    code = payload.get("code")
    if str(code) not in ("0", "OK"):
        return False, {}, str(payload.get("msg") or code)[:200]
    data = payload.get("data") or {}
    return True, data if isinstance(data, dict) else {}, str(payload.get("msg") or "")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `library_search`。
# 目的：真实语义检索；targets 为 folder/node id 列表，JSON 数组透传实现项目隔离。
# 输入：`query`（str）、关键字参数 `targets`（list[str]）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `json.dumps`、`list`、`_unwrap`、`_call`、`data.get`、`hits.append`、`item.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def library_search(query: str, *, targets: list[str]) -> list[dict]:
    """真实语义检索；targets 为 folder/node id 列表，JSON 数组透传实现项目隔离。"""
    kwargs: dict = {"query": query, "limit": 12}
    if targets:
        kwargs["node_ids"] = json.dumps(list(targets), ensure_ascii=False)
    ok, data, _ = _unwrap(_call("space.searcher.search-chunks", **kwargs))
    if not ok:
        return []
    hits = []
    for item in data.get("items") or []:
        hits.append({
            "node_id": item.get("nodeId") or "",
            "content": item.get("text") or "",
            "score": item.get("score"),
            "kind": item.get("nodeKind"),
            "node_title": item.get("nodeTitle"),
            "source_url": None,
        })
    return hits


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `clip_page`。
# 目的：网页剪藏为 link 节点。真实 create-link API 不接受 parent 参数， parent_node_id 仅进标题前缀与回执，父节点归属由资料库默认位置决定。
# 输入：`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_unwrap`、`_call`、`data.get`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def clip_page(url: str, *, parent_node_id: str, content: str | None = None):
    """网页剪藏为 link 节点。真实 create-link API 不接受 parent 参数，
    parent_node_id 仅进标题前缀与回执，父节点归属由资料库默认位置决定。"""
    title = f"[{parent_node_id}] {content or url}"[:120]
    ok, data, err = _unwrap(_call("doc.create-link", url=url, title=title))
    node_id = data.get("nodeBlockId") or ""
    return {"node_id": node_id, "ok": ok and bool(node_id), "error": err if not ok else None}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `library_upload`。
# 目的：本地文件上传：凭证 → COS PUT → import-local-file。失败返回 ok=False。
# 输入：`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `open`、`fh.read`、`os.path.basename`、`_unwrap`、`_call`、`len`、`cred.get`、`urllib.request.Request` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def library_upload(path: str, *, parent_node_id: str, node_kind: str = "doc"):
    """本地文件上传：凭证 → COS PUT → import-local-file。失败返回 ok=False。"""
    try:
        with open(path, "rb") as fh:
            body = fh.read()
        file_name = os.path.basename(path) or "kb-curated.md"
        ok, cred, err = _unwrap(_call(
            "space.importer.get-upload-credential", file_name=file_name,
            file_size=len(body), parent_id=parent_node_id))
        if not ok or not cred.get("uploadUrl") or not cred.get("cosKey"):
            return {"node_id": "", "ok": False, "error": err or "上传凭证缺 uploadUrl/cosKey"}

        req = urllib.request.Request(cred["uploadUrl"], data=body, method="PUT")
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.status >= 300:
                return {"node_id": "", "ok": False, "error": f"COS PUT HTTP {resp.status}"}

        ok, data, err = _unwrap(_call(
            "space.importer.import-local-file", cos_key=cred["cosKey"],
            file_name=file_name, parent_id=parent_node_id))
        node_id = data.get("nodeBlockId") or ""
        return {"node_id": node_id, "ok": ok and bool(node_id),
                "error": err if not ok else None}
    except Exception as exc:
        return {"node_id": "", "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `build_host_client`。
# 目的：构造 LibraryMcpClient；无宿主凭证时返回 None（不构造空壳）。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `has_host_credentials`、`LibraryMcpClient.from_callables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def build_host_client():
    """构造 LibraryMcpClient；无宿主凭证时返回 None（不构造空壳）。"""
    if not has_host_credentials():
        return None
    from .library_mcp_client import LibraryMcpClient
    return LibraryMcpClient.from_callables(
        search=library_search, clip=clip_page, upload=library_upload)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `build_host_backend`。
# 目的：构造 McpLibraryBackend；无凭证或无有效调用能力时返回 None。 返回 None 表示"宿主未注入"，调用方应保持既有降级语义（LocalFSBackend + warning）。
# 输入：`config`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `build_host_client`、`make_library_backend`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def build_host_backend(config=None):
    """构造 McpLibraryBackend；无凭证或无有效调用能力时返回 None。

    返回 None 表示"宿主未注入"，调用方应保持既有降级语义（LocalFSBackend + warning）。
    """
    client = build_host_client()
    if client is None:
        return None
    from .library_factory import make_library_backend
    cfg = config if config is not None else {"backend": "mcp"}
    return make_library_backend(cfg, client=client)
