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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：投递重试 worker（批次2）：兜底"本地已落盘但引擎写失败"的记忆。 设计约束： 1. 纯加法：不装也不影响主流程；remember 成功路径照旧同步 dispatch。 2. 仅消费 dispatch 返回 error 而落入 outbox 的条目。 3. 指数退避（5s → 10s → 20s ... 上限 300s），避免打死故障引擎。 4. 可单步（drain_once，供 cron/测试）也可常驻循环（run_forever）。 用法： python -m or
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import json
import time

from .brain import NeuroBrain


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `drain_once`。
# 目的：实现 `drain_once` 对应的单一职责，供模块内或外部调用
# 输入：`brain`（NeuroBrain | None），默认 `None`、`max_items`（int），默认 `20`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `NeuroBrain`、`brain.store.outbox_due`、`json.loads`、`brain.router.dispatch`、`isinstance`、`res.get`、`brain.store.outbox_done`、`RuntimeError` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `reconcile`。
# 目的：对账（方案承诺）：列出本地 layers 标记了外部引擎、但 outbox 仍有未完成条目的记忆 id。 只报告、不自动改写记忆（避免触碰现有数据语义），供管家节点裁决。
# 输入：`brain`（NeuroBrain | None），默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `NeuroBrain`、`brain.store.outbox_due`、`float`、`sorted`、`json.loads(r['payload']).get`、`json.loads`、`brain.store.outbox_stats`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_forever`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：`interval`（float），默认 `10.0`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `NeuroBrain`、`drain_once`、`time.sleep`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
