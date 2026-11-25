"""扩展调度独立 CLI（不改动现有 orchestrator/cli.py）。

用法：
  .venv/bin/python demo/extension_cli.py --tick
  .venv/bin/python demo/extension_cli.py --forever
  .venv/bin/python demo/extension_cli.py --tick --config path/to/extensions.yaml
"""
from __future__ import annotations

import argparse
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from orchestrator.extension_runner import run_forever, tick_extensions  # noqa: E402
from orchestrator.library_host_client import build_host_backend  # noqa: E402


def _injected_bridge():
    """宿主凭证存在时注入真资料库 backend，否则返回 None 走既有降级路径。"""
    try:
        backend = build_host_backend({"backend": "mcp"})
        if backend is None:
            print("[library] 宿主凭证缺失：未注入 client，backend 将降级 local", file=sys.stderr)
        else:
            print("[library] 已注入宿主资料库 backend：McpLibraryBackend", file=sys.stderr)
        return backend
    except Exception as exc:
        print(f"[library] 注入失败，走降级：{type(exc).__name__}: {str(exc)[:160]}",
              file=sys.stderr)
        return None


def main() -> None:
    ap = argparse.ArgumentParser(prog="extension-cli", description="扩展维护独立调度入口")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--tick", action="store_true", help="单步执行扩展维护")
    g.add_argument("--forever", action="store_true", help="常驻循环执行")
    ap.add_argument("--config", default=os.path.join(_ROOT, "config", "extensions.yaml"),
                    help="扩展配置路径（默认 config/extensions.yaml）")
    args = ap.parse_args()
    bridge = _injected_bridge()
    if args.tick:
        print(json.dumps(tick_extensions(args.config, bridge=bridge), ensure_ascii=False,
                         indent=2, default=str))
    else:
        def emit(result):
            print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        run_forever(args.config, on_tick=emit, tick_fn=lambda cfg: tick_extensions(cfg, bridge=bridge))


if __name__ == "__main__":
    main()
