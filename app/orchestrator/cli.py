"""Neuro-Orchestrator CLI —— 统一记忆入口。"""
from __future__ import annotations

import argparse
import json
import sys

from .brain import NeuroBrain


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
