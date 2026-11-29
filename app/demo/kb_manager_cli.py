"""知识库独立管理者 CLI（不改动现有 orchestrator/cli.py，纯加法独立入口）。

用法：
  .venv/bin/python demo/kb_manager_cli.py --status
  .venv/bin/python demo/kb_manager_cli.py --tick
  .venv/bin/python demo/kb_manager_cli.py --distill <node_id>       # 手动单点精简提炼
  .venv/bin/python demo/kb_manager_cli.py --distill-pending         # 批量自动提炼（有界）
  .venv/bin/python demo/kb_manager_cli.py --confirm-delete <node_id> [--reviewer alice]
  .venv/bin/python demo/kb_manager_cli.py --reject <node_id> [--reviewer alice]
  .venv/bin/python demo/kb_manager_cli.py --forever     # 显式常驻：提炼+归档每小时 / 过期每天

说明：
  - 三条概念严格解耦：精简提炼（独立功能，自动+手动）≠ 90 天纯归档待审 ≠ 120 天删除候选。
  - --tick = 先 distill_pending（自动提炼，受 auto_distill_enabled 控制）→ compress_once（纯归档，不产摘要）→ expire_once。
  - --distill / --distill-pending 为手动入口，随时可调用，不改变节点 state。
  - 删除必须人终审：仅 --confirm-delete 置 deleted；--reject 驳回刷新时钟回 active。
  - --forever 需显式启动，默认 auto_schedule_enabled=false 时无任何后台调度。
  - --root 可注入临时 KB root（验证用），默认走 kb_container.ensure_kb_root() 常驻根。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：知识库独立管理者 CLI（不改动现有 orchestrator/cli.py，纯加法独立入口）。 用法： .venv/bin/python demo/kb_manager_cli.py --status .venv/bin/python demo/kb_manager_cli.py --tick .venv/bin/python demo/kb_manager_cli.py --distill <node_id> # 手动单点精简提炼 .venv/bin/python dem
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from orchestrator.kb_manager import KnowledgeBaseManager  # noqa: E402
from orchestrator.kb_manager_config import load_config  # noqa: E402


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `emit`。
# 目的：实现 `emit` 对应的单一职责，供模块内或外部调用
# 输入：`obj`（dict）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `print`、`json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str), flush=True)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_auto_distill`。
# 目的：自动提炼接线点：受 auto_distill_enabled 控制，关闭时直接跳过（不调 judge）。
# 输入：`mgr`（KnowledgeBaseManager）、关键字参数 `now`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `getattr`、`mgr.distill_pending`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run_auto_distill(mgr: KnowledgeBaseManager, *, now=None) -> dict:
    """自动提炼接线点：受 auto_distill_enabled 控制，关闭时直接跳过（不调 judge）。"""
    if not getattr(mgr.config, "auto_distill_enabled", True):
        return {"enabled": False, "distilled_count": 0}
    return {"enabled": True, **mgr.distill_pending(now=now)}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_forever`。
# 目的：显式常驻循环：提炼+压缩每小时、过期每天（间隔由配置注入，便于测试调快）。
# 输入：`mgr`（KnowledgeBaseManager）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `max`、`float`、`emit`、`str`、`time.time`、`run_auto_distill`、`mgr.compress_once`、`mgr.expire_once` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run_forever(mgr: KnowledgeBaseManager) -> None:
    """显式常驻循环：提炼+压缩每小时、过期每天（间隔由配置注入，便于测试调快）。"""
    last_compress = 0.0
    last_expire = 0.0
    c_interval = max(1.0, float(mgr.config.compress_interval_seconds))
    e_interval = max(1.0, float(mgr.config.expire_interval_seconds))
    emit({"event": "forever_start", "compress_interval_s": c_interval,
          "expire_interval_s": e_interval, "root": str(mgr.root)})
    while True:
        now = time.time()
        did = False
        if now - last_compress >= c_interval:
            emit({"event": "distill_tick", **run_auto_distill(mgr, now=now)})
            emit({"event": "compress_tick", **mgr.compress_once(now=now)})
            last_compress, did = now, True
        if now - last_expire >= e_interval:
            emit({"event": "expire_tick", **mgr.expire_once(now=now)})
            last_expire, did = now, True
        if not did:
            time.sleep(1.0)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_mutually_exclusive_group`、`g.add_argument`、`ap.add_argument`、`ap.parse_args`、`load_config`、`KnowledgeBaseManager`、`emit` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> None:
    ap = argparse.ArgumentParser(prog="kb-manager-cli", description="知识库独立管理者入口")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--status", action="store_true", help="可观测状态（节点数/状态计数/审计）")
    g.add_argument("--tick", action="store_true", help="单步：自动提炼 → 纯归档 → 过期扫描")
    g.add_argument("--distill", metavar="NODE_ID", help="手动单点精简提炼（不改 state）")
    g.add_argument("--distill-pending", action="store_true", help="批量自动提炼（有界，跳过 TTL 豁免）")
    g.add_argument("--confirm-delete", metavar="NODE_ID", help="人终审确认删除（仅 delete_candidate）")
    g.add_argument("--reject", metavar="NODE_ID", help="驳回删除候选，刷新时钟回 active")
    g.add_argument("--forever", action="store_true", help="显式常驻循环（压缩每小时/过期每天）")
    ap.add_argument("--reviewer", default="human-cli", help="人审操作者标识（默认 human-cli）")
    ap.add_argument("--root", default=None, help="注入 KB root（验证用 /tmp 前缀；默认常驻根）")
    ap.add_argument("--config", default=None, help="kb_manager 配置路径（默认 config/kb_manager.yaml）")
    args = ap.parse_args()

    cfg = load_config(args.config)
    mgr = KnowledgeBaseManager(root=args.root, config=cfg)

    if args.status:
        emit(mgr.status())
    elif args.tick:
        emit({"distill": run_auto_distill(mgr),
              "compress": mgr.compress_once(), "expire": mgr.expire_once()})
    elif args.distill:
        emit(mgr.distill(args.distill))
    elif args.distill_pending:
        emit(mgr.distill_pending())
    elif args.confirm_delete:
        emit(mgr.confirm_delete(args.confirm_delete, reviewer=args.reviewer))
    elif args.reject:
        emit(mgr.reject_candidate(args.reject, reviewer=args.reviewer))
    else:
        run_forever(mgr)


if __name__ == "__main__":
    main()
