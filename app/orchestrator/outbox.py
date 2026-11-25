"""投递重试 worker（批次2）：兜底"本地已落盘但引擎写失败"的记忆。

设计约束：
  1. 纯加法：不装也不影响主流程；remember 成功路径照旧同步 dispatch。
  2. 仅消费 dispatch 返回 error 而落入 outbox 的条目。
  3. 指数退避（5s → 10s → 20s ... 上限 300s），避免打死故障引擎。
  4. 可单步（drain_once，供 cron/测试）也可常驻循环（run_forever）。

用法：
  python -m orchestrator.outbox --once      # 单步 Drain（适合 cron 每分钟）
  python -m orchestrator.outbox --forever   # 常驻（适合独立进程）
"""
from __future__ import annotations

import argparse
import json
import time

from .brain import NeuroBrain


def drain_once(brain: NeuroBrain | None = None, max_items: int = 20) -> dict:
    brain = brain or NeuroBrain()
    due = brain.store.outbox_due(limit=max_items)
    ok = fail = 0
    for row in due:
        try:
            payload = json.loads(row["payload"])
            res = brain.router.dispatch(row["layer"], payload)
            if isinstance(res, dict) and res.get("status") == "ok":
                brain.store.outbox_done(row["id"])
                ok += 1
            else:
                raise RuntimeError(str(res.get("error", res.get("status", "unknown"))))
        except Exception as e:
            backoff = min(300.0, 5.0 * (2 ** min(row["attempts"], 6)))
            brain.store.outbox_fail(row["id"], str(e), backoff)
            fail += 1
    return {"processed": len(due), "ok": ok, "retry": fail,
            "queue": brain.store.outbox_stats()}


def reconcile(brain: NeuroBrain | None = None) -> dict:
    """对账（方案承诺）：列出本地 layers 标记了外部引擎、但 outbox 仍有未完成条目的记忆 id。
    只报告、不自动改写记忆（避免触碰现有数据语义），供管家节点裁决。"""
    brain = brain or NeuroBrain()
    pending = brain.store.outbox_due(limit=1000, now=float("inf"))
    return {
        "pending_ids": sorted({json.loads(r["payload"]).get("id") for r in pending}),
        "queue_stats": brain.store.outbox_stats(),
        "note": "仅报告未完成投递的记忆 id，不修改任何记忆状态",
    }


def run_forever(interval: float = 10.0):
    brain = NeuroBrain()
    while True:
        drain_once(brain)
        time.sleep(interval)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="neuro-outbox")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true")
    g.add_argument("--forever", action="store_true")
    g.add_argument("--reconcile", action="store_true")
    a = ap.parse_args()
    if a.once:
        print(json.dumps(drain_once(), ensure_ascii=False, indent=2))
    elif a.reconcile:
        print(json.dumps(reconcile(), ensure_ascii=False, indent=2))
    else:
        run_forever()
