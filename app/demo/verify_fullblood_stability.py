#!/usr/bin/env python3
"""满血稳定性实验（临时库、零污染）：重复运行 / 并发 / 去重竞争 / 内存 / TTL 水位。

用法：.venv/bin/python demo/verify_fullblood_stability.py
所有 DB 落在 tempfile.mkdtemp()，不触碰 data/ 与 ~/.neuro-brain。
"""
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


def rss_kb():
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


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


def exp_concurrency(workers=100):
    """并发写不同内容 + 并发读；检查无异常、无锁死、库完整。"""
    brain = NeuroBrain()
    contents = [f"并发写入测试条目{i}：团队决定采用方案{i % 7}提升检索吞吐" for i in range(workers)]
    errors, stored = [], []

    def w(c):
        try:
            r = brain.remember(c, skip_dedup=True)
            return r.status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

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


def exp_dedup_race(workers=50):
    """并发写【完全相同】内容：理想结果 1 stored + (N-1) duplicate。"""
    brain = NeuroBrain()
    same = "去重竞态验证：团队统一使用 Redis 作为会话缓存层并持续优化性能表现"
    out, errors = [], []

    def w():
        try:
            return brain.remember(same).status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    bar = threading.Barrier(workers)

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


def exp_ttl():
    """固定时钟：首次基线 / 未到期不跑 / 过期补跑一次 / 再调用不重复跑。"""
    from orchestrator.hardening.ttl_selfheal import catch_up, TtlSelfHealConfig, status

    tconn = sqlite3.connect(os.path.join(TD, "ttl.db"))
    tconn.execute("CREATE TABLE IF NOT EXISTS op_state (key TEXT PRIMARY KEY, value TEXT, updated_at REAL)")
    tconn.commit()
    FIXED = 1_700_000_000.0
    calls = []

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
