"""本地维护调度入口：把自动调度开关接到真实 tick。

职责：
  - 读取 kb_manager.yaml 的 auto_schedule_enabled；
  - 汇总运行 scheduler（维护 / TTL / 加固 / outbox）；
  - 运行 extensions 流水线（开关由 extensions.yaml 决定）；
  - 运行离线巩固脑的本地维护。

所有步骤 best-effort，单步异常写入结果，不阻断后续步骤。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：本地维护调度入口：把自动调度开关接到真实 tick。 职责： - 读取 kb_manager.yaml 的 auto_schedule_enabled； - 汇总运行 scheduler（维护 / TTL / 加固 / outbox）； - 运行 extensions 流水线（开关由 extensions.yaml 决定）； - 运行离线巩固脑的本地维护。 所有步骤 best-effort，单步异常写入结果，不阻断后续步骤。
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import json
import time


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `status`。
# 目的：汇总当前运行状态与统计
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_kb`、`load_extensions`、`load_functional`、`bool`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def status() -> dict:
    from .functional_hub_config import load_config as load_functional
    from .extension_config import load_config as load_extensions
    from .kb_manager_config import load_config as load_kb

    kb = load_kb()
    ext = load_extensions()
    functional = load_functional()
    return {
        "auto_schedule_enabled": bool(kb.auto_schedule_enabled),
        "compress_interval_seconds": kb.compress_interval_seconds,
        "extension_enabled": bool(ext.enable_extension),
        "extension_tick_seconds": float(ext.tick_interval_seconds),
        "consolidate_enabled": bool(functional.enable_consolidate),
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `tick`。
# 目的：执行一次本地维护；auto_schedule_enabled=false 时整体 no-op。
# 输入：关键字参数 `run_scheduler`（bool），默认 `True`、关键字参数 `run_extensions`（bool），默认 `True`、关键字参数 `run_consolidate`（bool），默认 `True`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `status`、`time.time`、`scheduler_tick`、`type`、`str`、`tick_extensions`、`load_functional`、`NeuroBrain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def tick(*, run_scheduler: bool = True, run_extensions: bool = True,
         run_consolidate: bool = True) -> dict:
    """执行一次本地维护；auto_schedule_enabled=false 时整体 no-op。"""
    cfg = status()
    out: dict = {"at": time.time(), "enabled": cfg["auto_schedule_enabled"],
                 "steps": {}}
    if not cfg["auto_schedule_enabled"]:
        out["skipped"] = True
        out["note"] = "kb_manager.auto_schedule_enabled=false"
        return out

    if run_scheduler:
        try:
            from .scheduler import tick as scheduler_tick
            out["steps"]["scheduler"] = scheduler_tick()
        except Exception as exc:
            out["steps"]["scheduler"] = {
                "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"
            }

    if run_extensions and cfg["extension_enabled"]:
        try:
            from .extension_runner import tick_extensions
            out["steps"]["extensions"] = tick_extensions()
        except Exception as exc:
            out["steps"]["extensions"] = {
                "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"
            }

    if run_consolidate and cfg["consolidate_enabled"]:
        try:
            from .brain import NeuroBrain
            from .config import Config
            from .functional_hub_config import load_config as load_functional

            fcfg = load_functional()
            brain = NeuroBrain(Config(
                db_path=fcfg.db_path_for("consolidate"),
                enable_hindsight=False, enable_lore=False, enable_mos=False,
            ))
            try:
                out["steps"]["consolidate"] = brain.maintain()
            finally:
                brain.store.close()
        except Exception as exc:
            out["steps"]["consolidate"] = {
                "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"
            }

    out["ok"] = all(
        not isinstance(v, dict) or v.get("ok", True)
        for v in out["steps"].values()
    )
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_mutually_exclusive_group`、`group.add_argument`、`parser.parse_args`、`status`、`tick`、`print`、`json.dumps` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    parser = argparse.ArgumentParser(prog="neuro-maintenance")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--tick", action="store_true")
    group.add_argument("--status", action="store_true")
    args = parser.parse_args()
    payload = status() if args.status else tick()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
