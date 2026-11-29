"""Neuro-Orchestrator CLI —— 统一记忆入口。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：Neuro-Orchestrator CLI —— 统一记忆入口。
# 主要实现逻辑：先加载依赖与符号，定义 1 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import json
import sys

from .brain import NeuroBrain


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`p.add_subparsers`、`sub.add_parser`、`r.add_argument`、`q.add_argument`、`c.add_argument`、`p.parse_args`、`NeuroBrain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    p = argparse.ArgumentParser(prog="neuro", description="神经元大脑统一记忆编排器")
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("remember", help="写入一条记忆（自动门控/去重/分层）")
    r.add_argument("content")
    r.add_argument("--type", dest="mem_type", default=None)
    r.add_argument("--importance", type=float, default=1.0)

    q = sub.add_parser("recall", help="检索记忆（多源融合+衰减）")
    q.add_argument("query")
    q.add_argument("-k", type=int, default=None)

    sub.add_parser("status", help="查看系统状态")
    sub.add_parser("maintain", help="执行衰减归档维护")
    sub.add_parser("snapshot", help="投影记忆到 Obsidian vault")
    sub.add_parser("schedule", help="[批次5] 单步维护：归档+日志清理+投递重放")
    sub.add_parser("outbox", help="[批次2] 单步重放失败投递队列")

    c = sub.add_parser("correct", help="用新事实修正旧记忆（保留审计链）")
    c.add_argument("old_id", type=int)
    c.add_argument("new_content")

    args = p.parse_args()
    brain = NeuroBrain()

    if args.cmd == "remember":
        res = brain.remember(args.content, mem_type=args.mem_type, importance=args.importance)
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    elif args.cmd == "recall":
        res = brain.recall(args.query, args.k)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "status":
        print(json.dumps(brain.status(), ensure_ascii=False, indent=2))
    elif args.cmd == "maintain":
        print(json.dumps(brain.maintain(), ensure_ascii=False, indent=2))
    elif args.cmd == "snapshot":
        n = brain.snapshot_to_vault()
        print(json.dumps({"projected": n, "vault": brain.cfg.vault_path}, ensure_ascii=False, indent=2))
    elif args.cmd == "correct":
        res = brain.correct(args.old_id, args.new_content, "CLI 修正")
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    elif args.cmd == "schedule":
        from .scheduler import tick
        print(json.dumps(tick(brain), ensure_ascii=False, indent=2))
    elif args.cmd == "outbox":
        from .outbox import drain_once, reconcile
        print(json.dumps({"drain": drain_once(brain), "reconcile": reconcile(brain)},
                         ensure_ascii=False, indent=2))
    else:
        p.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
