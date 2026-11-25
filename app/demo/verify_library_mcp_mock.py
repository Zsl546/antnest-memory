"""本地 mock 验证资料库 MCP 适配器（不是真实资料库账号调用）。

用 mock callables 断言：
  ① McpLibraryBackend 正确转发 search(query,targets) / clip / upload 参数
  ② targets 项目隔离参数真实传递（A/B 两个项目互不串味）
  ③ clip/upload 抛异常 → ClipResult(ok=False)，不崩溃
  ④ 无 client / client 契约无效 → library_factory 降级 LocalFS 且有 warning
"""
from __future__ import annotations

import os
import sys
import warnings

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from orchestrator.library_bridge import LocalFSBackend, McpLibraryBackend  # noqa: E402
from orchestrator.library_factory import make_library_backend  # noqa: E402
from orchestrator.library_mcp_client import LibraryMcpClient  # noqa: E402


def run() -> dict:
    checks: list[dict] = []
    calls: dict = {"search": [], "clip": [], "upload": []}

    def check(name: str, ok: bool, evidence: str) -> None:
        checks.append({"name": name, "pass": bool(ok), "evidence": evidence})

    def mock_search(*, query, targets):
        calls["search"].append({"query": query, "targets": list(targets)})
        return [{"node_id": "n-search-1", "content": "命中：向量检索", "score": 0.9}]

    def mock_clip(*, url, parent_node_id):
        calls["clip"].append({"url": url, "parent_node_id": parent_node_id})
        return {"node_id": "n-clip-1", "ok": True}

    def mock_upload(*, path, parent_node_id, node_kind="doc"):
        calls["upload"].append({"path": path, "parent_node_id": parent_node_id,
                                "node_kind": node_kind})
        return {"node_id": "n-upload-1", "ok": True}

    client = LibraryMcpClient.from_callables(mock_search, mock_clip, mock_upload)
    backend = McpLibraryBackend(client)

    # ① 参数转发
    hits = backend.search("向量检索", targets=["proj-A"])
    check("search_kwargs_forwarded",
          calls["search"][-1] == {"query": "向量检索", "targets": ["proj-A"]}
          and hits[0]["node_id"] == "n-search-1",
          f"mock 收到={calls['search'][-1]}, 返回命中={len(hits)}")
    cr = backend.clip("https://www.workbuddy.cn/space/d/mock", parent_node_id="proj-A")
    check("clip_kwargs_forwarded",
          calls["clip"][-1] == {"url": "https://www.workbuddy.cn/space/d/mock",
                                "parent_node_id": "proj-A"}
          and cr.ok and cr.node_id == "n-clip-1",
          f"mock 收到={calls['clip'][-1]}, ClipResult={cr}")
    ur = backend.upload("/tmp/mock-doc.md", parent_node_id="proj-A", node_kind="database")
    check("upload_kwargs_forwarded",
          calls["upload"][-1] == {"path": "/tmp/mock-doc.md", "parent_node_id": "proj-A",
                                  "node_kind": "database"}
          and ur.ok and ur.node_id == "n-upload-1",
          f"mock 收到={calls['upload'][-1]}, ClipResult={ur}")

    # ② targets 隔离参数真实传递
    backend.search("项目隔离", targets=["proj-A"])
    backend.search("项目隔离", targets=["proj-B"])
    check("targets_isolation_forwarded",
          calls["search"][-2]["targets"] == ["proj-A"]
          and calls["search"][-1]["targets"] == ["proj-B"],
          f"连续两次 targets={calls['search'][-2]['targets']} / {calls['search'][-1]['targets']}")

    # ③ clip/upload 异常降级为 ok=False
    def bad_clip(**kwargs):
        raise RuntimeError("mcp clip down")

    def bad_upload(**kwargs):
        raise RuntimeError("mcp upload down")

    bad_backend = McpLibraryBackend(
        LibraryMcpClient.from_callables(mock_search, bad_clip, bad_upload))
    c2 = bad_backend.clip("https://x.test/p", parent_node_id="proj-A")
    u2 = bad_backend.upload("/tmp/x.md", parent_node_id="proj-A")
    check("clip_exception_downgrade", c2.ok is False and "mcp clip down" in (c2.error or ""),
          f"ClipResult={c2}")
    check("upload_exception_downgrade", u2.ok is False and "mcp upload down" in (u2.error or ""),
          f"ClipResult={u2}")

    # ④ 工厂降级 & 正常装配
    with warnings.catch_warnings(record=True) as ws:
        warnings.simplefilter("always")
        no_client = make_library_backend({"backend": "mcp"}, client=None)
    check("no_client_fallback_with_warning",
          isinstance(no_client, LocalFSBackend)
          and any("未注入 client" in str(w.message) for w in ws),
          f"类型={type(no_client).__name__}, warnings={[str(w.message) for w in ws]}")
    check("with_client_returns_mcp_backend",
          isinstance(make_library_backend({"backend": "mcp"}, client=client), McpLibraryBackend),
          "backend=mcp + 有效 client → McpLibraryBackend")
    check("default_local_backend", isinstance(make_library_backend({}), LocalFSBackend),
          "默认（无 backend 配置）→ LocalFSBackend，零凭证可跑")
    with warnings.catch_warnings(record=True) as ws2:
        warnings.simplefilter("always")
        bad = make_library_backend({"backend": "mcp"}, client=object())
    check("invalid_client_fallback_with_warning",
          isinstance(bad, LocalFSBackend) and any("契约不完整" in str(w.message) for w in ws2),
          f"类型={type(bad).__name__}, warnings={len(ws2)}")
    check("client_contract_validation",
          _raises_valueerror(lambda: LibraryMcpClient(None, mock_clip, mock_upload)),
          "非 callable 注入 → ValueError（明确失败）")

    return {"checks": checks, "passed": sum(1 for c in checks if c["pass"]),
            "total": len(checks),
            "boundary": "mock callables 验证转发与降级；真实资料库账号未测（无凭证注入）"}


def _raises_valueerror(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    except Exception:
        return False
    return False


if __name__ == "__main__":
    rep = run()
    for c in rep["checks"]:
        print(("PASS " if c["pass"] else "FAIL ") + c["name"] + " | " + c["evidence"])
    print(f"\n资料库 mock 验证：{rep['passed']}/{rep['total']} PASS")
    print("边界：" + rep["boundary"])
    sys.exit(0 if rep["passed"] == rep["total"] else 1)
