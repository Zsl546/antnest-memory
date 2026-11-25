"""S3 性能基线脚本（设计 §3.3 / AC-S3-4）。

强制 --temp-only：合成数据只写 tempfile 临时库，拒绝任何生产 db_path 参数；
运行前后生产 data/ 与 ~/.neuro-brain 哈希不变。输出全扫描 vs 索引预筛的
p50/p95 延迟与加速比 JSON。诚实边界：合成数据基线，不替代真实生产压测。

用法：
  .venv/bin/python -m orchestrator.hardening.bench_fingerprint \\
      --sizes 1000 10000 --temp-only
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time

from .. import dedup as dedup_mod
from .hardening_store import assert_no_prod_pollution, prod_dirs_snapshot
from .fingerprint_index import FingerprintIndex


def _synth_rows(n: int) -> list[tuple]:
    rows = []
    for i in range(n):
        text = f"第{i}条记忆：团队决定采用方案{i % 97}作为会话缓存层并持续优化性能"
        rows.append((i + 1, dedup_mod.exact_hash(text), dedup_mod.simhash(text), text))
    return rows


def _bench_once(rows: list[tuple], query: str, use_index: bool, repeats: int = 30) -> dict:
    idx = FingerprintIndex(rows).build() if use_index else None
    eh, sh = dedup_mod.exact_hash(query), dedup_mod.simhash(query)
    d = dedup_mod.Deduper(__import__("orchestrator.config", fromlist=["DedupConfig"]).DedupConfig())
    lat: list[float] = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        cand = idx.candidates(query, eh, sh) if idx else rows
        d.is_duplicate(query, eh, sh, cand)
        lat.append((time.perf_counter() - t0) * 1000.0)
    lat.sort()
    return {"p50_ms": round(lat[len(lat) // 2], 4),
            "p95_ms": round(lat[int(len(lat) * 0.95) - 1], 4)}


def run(sizes: list[int], *, temp_only: bool = True, repeats: int = 30) -> dict:
    if not temp_only:
        raise ValueError("bench_fingerprint 强制 --temp-only：禁止在生产库上跑基线")
    before = prod_dirs_snapshot()
    td = tempfile.mkdtemp(prefix="neuro-bench-")
    db_path = os.path.join(td, "bench.db")  # 仅用于证明临时路径，索引本身纯内存
    results = {}
    for n in sizes:
        rows = _synth_rows(n)
        query = rows[len(rows) // 2][3]
        full = _bench_once(rows, query, use_index=False, repeats=repeats)
        indexed = _bench_once(rows, query, use_index=True, repeats=repeats)
        speedup = round(full["p50_ms"] / indexed["p50_ms"], 2) if indexed["p50_ms"] else None
        results[str(n)] = {"full_scan": full, "indexed": indexed,
                           "speedup_p50": speedup, "db_path": db_path}
    assert_no_prod_pollution(before)
    return {"temp_only": True, "sizes": sizes, "results": results,
            "note": "合成数据基线，非真实生产压测"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bench-fingerprint")
    ap.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    ap.add_argument("--temp-only", action="store_true", default=True,
                    help="强制：合成数据只写临时库（本脚本仅支持此模式）")
    ap.add_argument("--repeats", type=int, default=30)
    a = ap.parse_args(argv)
    out = run(a.sizes, temp_only=a.temp_only, repeats=a.repeats)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
