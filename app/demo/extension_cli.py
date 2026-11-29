"""扩展调度独立 CLI（不改动现有 orchestrator/cli.py）。

用法：
  .venv/bin/python demo/extension_cli.py --tick
  .venv/bin/python demo/extension_cli.py --forever
  .venv/bin/python demo/extension_cli.py --tick --config path/to/extensions.yaml
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：扩展调度独立 CLI（不改动现有 orchestrator/cli.py）。 用法： .venv/bin/python demo/extension_cli.py --tick .venv/bin/python demo/extension_cli.py --forever .venv/bin/python demo/extension_cli.py --tick --config path/to/extensions.yaml
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_injected_bridge`。
# 目的：宿主凭证存在时注入真资料库 backend，否则返回 None 走既有降级路径。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `build_host_backend`、`print`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_mutually_exclusive_group`、`g.add_argument`、`ap.add_argument`、`os.path.join`、`ap.parse_args`、`_injected_bridge`、`print` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `emit`。
        # 目的：实现 `emit` 对应的单一职责，供模块内或外部调用
        # 输入：`result`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `print`、`json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def emit(result):
            print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        run_forever(args.config, on_tick=emit, tick_fn=lambda cfg: tick_extensions(cfg, bridge=bridge))


if __name__ == "__main__":
    main()
