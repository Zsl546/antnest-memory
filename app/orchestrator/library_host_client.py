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
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import urllib.request

# 资料库 CLI 路径；允许宿主用 NEURO_SPACE_API 覆盖（换机/换安装目录时只改环境变量）。
_DEFAULT_SPACE_API = os.environ.get("NEURO_SPACE_API", "")


def space_api_path() -> str:
    return os.getenv("NEURO_SPACE_API", _DEFAULT_SPACE_API)


def has_host_credentials() -> bool:
    """只检测凭证是否存在，不读取/不打印凭证值。"""
    return bool(os.getenv("WORKBUDDY_CONFIG_DIR") and os.getenv("CODEBUDDY_SESSION_ID"))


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


def _unwrap(payload: dict) -> tuple[bool, dict, str]:
    """资料库返回统一信封：code=0 / msg=OK / data=...；非 raw 时为 {'error': ...}。"""
    if "error" in payload:
        return False, {}, str(payload["error"])[:200]
    code = payload.get("code")
    if str(code) not in ("0", "OK"):
        return False, {}, str(payload.get("msg") or code)[:200]
    data = payload.get("data") or {}
    return True, data if isinstance(data, dict) else {}, str(payload.get("msg") or "")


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


def clip_page(url: str, *, parent_node_id: str, content: str | None = None):
    """网页剪藏为 link 节点。真实 create-link API 不接受 parent 参数，
    parent_node_id 仅进标题前缀与回执，父节点归属由资料库默认位置决定。"""
    title = f"[{parent_node_id}] {content or url}"[:120]
    ok, data, err = _unwrap(_call("doc.create-link", url=url, title=title))
    node_id = data.get("nodeBlockId") or ""
    return {"node_id": node_id, "ok": ok and bool(node_id), "error": err if not ok else None}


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


def build_host_client():
    """构造 LibraryMcpClient；无宿主凭证时返回 None（不构造空壳）。"""
    if not has_host_credentials():
        return None
    from .library_mcp_client import LibraryMcpClient
    return LibraryMcpClient.from_callables(
        search=library_search, clip=clip_page, upload=library_upload)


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
