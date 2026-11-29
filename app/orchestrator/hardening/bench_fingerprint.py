"""S3 性能基线脚本（设计 §3.3 / AC-S3-4）。

强制 --temp-only：合成数据只写 tempfile 临时库，拒绝任何生产 db_path 参数；
运行前后生产 data/ 与 ~/.neuro-brain 哈希不变。输出全扫描 vs 索引预筛的
p50/p95 延迟与加速比 JSON。诚实边界：合成数据基线，不替代真实生产压测。

用法：
  .venv/bin/python -m orchestrator.hardening.bench_fingerprint \\
      --sizes 1000 10000 --temp-only
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S3 性能基线脚本（设计 §3.3 / AC-S3-4）。 强制 --temp-only：合成数据只写 tempfile 临时库，拒绝任何生产 db_path 参数； 运行前后生产 data/ 与 ~/.neuro-brain 哈希不变。输出全扫描 vs 索引预筛的 p50/p95 延迟与加速比 JSON。诚实边界：合成数据基线，不替代真实生产压测。 用法： .venv/bin/python -m orchestrator.hardening.bench_fingerprin
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_synth_rows`。
# 目的：封装内部步骤 `_synth_rows`，限制实现细节的可见范围
# 输入：`n`（int）。
# 输出：返回类型声明为 `list[tuple]`。
# 副作用：函数体直接调用 `range`、`rows.append`、`dedup_mod.exact_hash`、`dedup_mod.simhash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _synth_rows(n: int) -> list[tuple]:
    rows = []
    for i in range(n):
        text = f"第{i}条记忆：团队决定采用方案{i % 97}作为会话缓存层并持续优化性能"
        rows.append((i + 1, dedup_mod.exact_hash(text), dedup_mod.simhash(text), text))
    return rows


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_bench_once`。
# 目的：封装内部步骤 `_bench_once`，限制实现细节的可见范围
# 输入：`rows`（list[tuple]）、`query`（str）、`use_index`（bool）、`repeats`（int），默认 `30`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `FingerprintIndex(rows).build`、`FingerprintIndex`、`dedup_mod.exact_hash`、`dedup_mod.simhash`、`dedup_mod.Deduper`、`__import__('orchestrator.config', fromlist=['DedupConfig']).DedupConfig`、`__import__`、`range` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：`sizes`（list[int]）、关键字参数 `temp_only`（bool），默认 `True`、关键字参数 `repeats`（int），默认 `30`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ValueError`、`prod_dirs_snapshot`、`tempfile.mkdtemp`、`os.path.join`、`_synth_rows`、`len`、`_bench_once`、`round` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：`argv`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_argument`、`ap.parse_args`、`run`、`print`、`json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
