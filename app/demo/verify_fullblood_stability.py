#!/usr/bin/env python3
"""满血稳定性实验（临时库、零污染）：重复运行 / 并发 / 去重竞争 / 内存 / TTL 水位。

用法：.venv/bin/python demo/verify_fullblood_stability.py
所有 DB 落在 tempfile.mkdtemp()，不触碰 data/ 与 ~/.neuro-brain。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：满血稳定性实验（临时库、零污染）：重复运行 / 并发 / 去重竞争 / 内存 / TTL 水位。 用法：.venv/bin/python demo/verify_fullblood_stability.py 所有 DB 落在 tempfile.mkdtemp()，不触碰 data/ 与 ~/.neuro-brain。
# 主要实现逻辑：先加载依赖与符号，定义 7 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
import os
import sys
import json
import time
import shutil
import sqlite3
import tempfile
import threading
import resource
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TD = tempfile.mkdtemp(prefix="neuro-fullblood-stability-")
DB = os.path.join(TD, "stability.db")
os.environ["NEURO_DB_PATH"] = DB
for k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[k] = "0"  # 稳定性实验只测本地闭环，不投递真实引擎

from orchestrator.brain import NeuroBrain
from orchestrator.config import Config

C1 = "用户决定采用 PostgreSQL 作为主数据库，因为它支持 JSONB 字段"
C2 = "用户决定采用 PostgreSQL 作为主数据库，因为支持 JSONB"
NOISE = "嗯"
results = {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `rss_kb`。
# 目的：实现 `rss_kb` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `open`、`int`、`f.read().split`、`f.read`、`os.sysconf`、`resource.getrusage`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def rss_kb():
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_repeat`。
# 目的：重复 N 次核心闭环（每轮独立临时库），观察偶发 FAIL / 状态泄漏 / 库膨胀。 注：首版用同一个库重复跑，第 2 轮起 C1 变 duplicate 属测试夹具错误（非系统缺陷）， 已修正为每轮独立 db_path，保持每轮初始条件一致。
# 输入：`n`，默认 `20`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `range`、`os.path.join`、`NeuroBrain`、`brain.remember`、`brain.recall`、`len`、`statuses.append`、`details.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_repeat(n=20):
    """重复 N 次核心闭环（每轮独立临时库），观察偶发 FAIL / 状态泄漏 / 库膨胀。

    注：首版用同一个库重复跑，第 2 轮起 C1 变 duplicate 属测试夹具错误（非系统缺陷），
    已修正为每轮独立 db_path，保持每轮初始条件一致。
    """
    sizes, statuses, details = [], [], []
    for i in range(n):
        db_i = os.path.join(TD, f"repeat_{i}.db")
        os.environ["NEURO_DB_PATH"] = db_i
        brain = NeuroBrain()
        r1 = brain.remember(C1)
        r2 = brain.remember(C2)
        r3 = brain.remember(NOISE)
        hits = brain.recall("主数据库")
        ok = (r1.status == "stored" and r2.status == "duplicate"
              and r3.status == "rejected" and len(hits) >= 1)
        statuses.append(ok)
        details.append([r1.status, r2.status, r3.status, len(hits)])
        sizes.append(os.path.getsize(db_i) if os.path.exists(db_i) else 0)
    os.environ["NEURO_DB_PATH"] = DB
    results["repeat"] = {
        "runs": n, "all_ok": all(statuses), "fail_index": [i for i, v in enumerate(statuses) if not v],
        "db_size_first": sizes[0], "db_size_last": sizes[-1],
        "db_growth_bytes": sizes[-1] - sizes[0], "db_sizes": sizes,
        "status_samples": details[:3],
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_concurrency`。
# 目的：并发写不同内容 + 并发读；检查无异常、无锁死、库完整。
# 输入：`workers`，默认 `100`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `NeuroBrain`、`range`、`time.time`、`ThreadPoolExecutor`、`ex.submit`、`as_completed`、`f.result`、`errors.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_concurrency(workers=100):
    """并发写不同内容 + 并发读；检查无异常、无锁死、库完整。"""
    brain = NeuroBrain()
    contents = [f"并发写入测试条目{i}：团队决定采用方案{i % 7}提升检索吞吐" for i in range(workers)]
    errors, stored = [], []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w`。
    # 目的：实现 `w` 对应的单一职责，供模块内或外部调用
    # 输入：`c`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `brain.remember`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w(c):
        try:
            r = brain.remember(c, skip_dedup=True)
            return r.status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `rd`。
    # 目的：实现 `rd` 对应的单一职责，供模块内或外部调用
    # 输入：`q`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `len`、`brain.recall`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def rd(q):
        try:
            return len(brain.recall(q)), None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(w, c) for c in contents] + [ex.submit(rd, "检索") for _ in range(20)]
        for f in as_completed(futs):
            v, err = f.result()
            (errors.append(err) if err else stored.append(v))
    elapsed = time.time() - t0
    conn = sqlite3.connect(DB)
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    conn.close()
    results["concurrency"] = {
        "workers": workers, "elapsed_s": round(elapsed, 3),
        "errors": errors[:5], "error_count": len(errors),
        "stored_count": stored.count("stored"), "status_hist": {s: stored.count(s) for s in set(stored)},
        "integrity": integrity, "db_rows": total,
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_dedup_race`。
# 目的：并发写【完全相同】内容：理想结果 1 stored + (N-1) duplicate。
# 输入：`workers`，默认 `50`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `NeuroBrain`、`threading.Barrier`、`ThreadPoolExecutor`、`ex.map`、`w_sync`、`range`、`errors.append`、`out.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_dedup_race(workers=50):
    """并发写【完全相同】内容：理想结果 1 stored + (N-1) duplicate。"""
    brain = NeuroBrain()
    same = "去重竞态验证：团队统一使用 Redis 作为会话缓存层并持续优化性能表现"
    out, errors = [], []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w`。
    # 目的：实现 `w` 对应的单一职责，供模块内或外部调用
    # 输入：无显式参数。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `brain.remember`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w():
        try:
            return brain.remember(same).status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    bar = threading.Barrier(workers)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w_sync`。
    # 目的：实现 `w_sync` 对应的单一职责，供模块内或外部调用
    # 输入：无显式参数。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `bar.wait`、`w`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w_sync():
        bar.wait()
        return w()

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for st, err in ex.map(lambda _: w_sync(), range(workers)):
            (errors.append(err) if err else out.append(st))
    results["dedup_race"] = {
        "workers": workers, "stored": out.count("stored"),
        "duplicate": out.count("duplicate"), "rejected": out.count("rejected"),
        "error_count": len(errors), "errors": errors[:3],
        "ideal": "stored=1, duplicate=49",
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_memory`。
# 目的：长循环 RSS 趋势（当前 RSS，非峰值）。
# 输入：`rounds`，默认 `30`、`per_round`，默认 `50`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `NeuroBrain`、`rss_kb`、`range`、`brain.remember`、`rss.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_memory(rounds=30, per_round=50):
    """长循环 RSS 趋势（当前 RSS，非峰值）。"""
    brain = NeuroBrain()
    rss = [rss_kb()]
    for i in range(rounds):
        for j in range(per_round):
            brain.remember(f"内存观察轮次{i}条目{j}：缓存层方案{j % 5}的吞吐与一致性评估", skip_dedup=True)
        rss.append(rss_kb())
    results["memory"] = {
        "rounds": rounds, "per_round": per_round,
        "rss_kb_first": rss[0], "rss_kb_last": rss[-1],
        "rss_growth_kb": rss[-1] - rss[0], "rss_series": rss[::5],
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_ttl`。
# 目的：固定时钟：首次基线 / 未到期不跑 / 过期补跑一次 / 再调用不重复跑。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `sqlite3.connect`、`os.path.join`、`tconn.execute`、`tconn.commit`、`TtlSelfHealConfig`、`catch_up`、`tconn.close`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_ttl():
    """固定时钟：首次基线 / 未到期不跑 / 过期补跑一次 / 再调用不重复跑。"""
    from orchestrator.hardening.ttl_selfheal import catch_up, TtlSelfHealConfig, status

    tconn = sqlite3.connect(os.path.join(TD, "ttl.db"))
    tconn.execute("CREATE TABLE IF NOT EXISTS op_state (key TEXT PRIMARY KEY, value TEXT, updated_at REAL)")
    tconn.commit()
    FIXED = 1_700_000_000.0
    calls = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `review_fn`。
    # 目的：根据规则和证据生成审核结论
    # 输入：`now`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `calls.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def review_fn(now=None):
        calls.append(now)
        return {"reviewed": True, "now": now}

    cfg = TtlSelfHealConfig(catch_up_after_days=1.0, first_run_baseline=True, max_catch_up_per_start=1)
    r1 = catch_up(tconn, now_fn=lambda: FIXED, cfg=cfg, review_fn=review_fn)
    r2 = catch_up(tconn, now_fn=lambda: FIXED + 0.5 * 86400, cfg=cfg, review_fn=review_fn)
    r3 = catch_up(tconn, now_fn=lambda: FIXED + 2 * 86400, cfg=cfg, review_fn=review_fn)
    r4 = catch_up(tconn, now_fn=lambda: FIXED + 2 * 86400, cfg=cfg, review_fn=review_fn)
    tconn.close()
    results["ttl"] = {
        "first_baseline": r1, "not_due": r2, "catch_up": r3, "second_not_due": r4,
        "review_call_count": len(calls), "status": status(sqlite3.connect(os.path.join(TD, "ttl.db"))),
        "expect_one_call": len(calls) == 1,
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `exp_repeat`、`exp_concurrency`、`exp_dedup_race`、`exp_memory`、`exp_ttl`、`print`、`json.dumps`、`shutil.rmtree`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    exp_repeat(20)
    exp_concurrency(100)
    exp_dedup_race(50)
    exp_memory(30, 50)
    exp_ttl()
    out = {"temp_dir": TD, "db": DB, "results": results}
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    shutil.rmtree(TD, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
