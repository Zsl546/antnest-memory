"""统一守护循环 + CLI（设计 §2.5/§5.5/§6.5/§A2.5 触发入口）。

把 S2/S5/S6/A2 的治理动作合成可 cron 调用的单步与常驻循环。纯加法：
不接入 6+1 工具，不改任何既有文件。conn / now_fn 全部注入，默认 dry-run。

CLI：
  python -m orchestrator.hardening.hardening_daemon --once --db <path>
  python -m orchestrator.hardening.hardening_daemon --forever --db <path>
  python -m orchestrator.hardening.hardening_daemon --catch-up-ttl --db <path>
  python -m orchestrator.hardening.hardening_daemon --guard-outbox --db <path>
  python -m orchestrator.hardening.hardening_daemon --sweep-provenance --apply --db <path>
  python -m orchestrator.hardening.hardening_daemon --scan-stale --apply --db <path>
  python -m orchestrator.hardening.hardening_daemon --review-queue-stats --db <path>
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：统一守护循环 + CLI（设计 §2.5/§5.5/§6.5/§A2.5 触发入口）。 把 S2/S5/S6/A2 的治理动作合成可 cron 调用的单步与常驻循环。纯加法： 不接入 6+1 工具，不改任何既有文件。conn / now_fn 全部注入，默认 dry-run。 CLI： python -m orchestrator.hardening.hardening_daemon --once --db <path> python -m orchestrator.hard
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time

from . import hardening_store as hstore
from .hardening_config import clock, load_config, resolve_db_path
from . import ttl_selfheal, outbox_guard, provenance_gc, stale_scan
from .review_queue import ReviewQueueGuard


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_open_conn`。
# 目的：封装内部步骤 `_open_conn`，限制实现细节的可见范围
# 输入：`db_path`（str | None）、`cfg`。
# 输出：返回类型声明为 `sqlite3.Connection`。
# 副作用：函数体直接调用 `resolve_db_path`、`SystemExit`、`sqlite3.connect`、`conn.executescript`、`_ip.create_tables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _open_conn(db_path: str | None, cfg) -> sqlite3.Connection:
    path = resolve_db_path(db_path, cfg)
    if not path:
        raise SystemExit("必须显式 --db <path> 或在 config/hardening.yaml 配置 paths.db_path（零污染）")
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # 建齐既有表（引用既有 DDL 常量，纯加法；生产库已有则 IF NOT EXISTS 无副作用）
    from .. import store as _store, ingest_provenance as _ip
    conn.executescript(_store.SCHEMA)
    _ip.create_tables(conn)
    return conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_once`。
# 目的：单步治理循环。 【全开关通电】S2/S5/S6/A2 全部受对应 enabled 门控（此前无条件调用）； dry_run 由「--apply 显式确认」+「container.require_apply_flag 安全阀」共同决定， 未显式 apply 时连 outbox_guard 也只做只读预演，绝不落库。
# 输入：`conn`、关键字参数 `cfg`，默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `apply_changes`（bool），默认 `False`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`clock`、`hstore.create_tables`、`bool`、`float`、`nf`、`ttl_selfheal.catch_up`、`ttl_selfheal.TtlSelfHealConfig` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run_once(conn, *, cfg=None, now_fn=None, apply_changes: bool = False) -> dict:
    """单步治理循环。

    【全开关通电】S2/S5/S6/A2 全部受对应 enabled 门控（此前无条件调用）；
    dry_run 由「--apply 显式确认」+「container.require_apply_flag 安全阀」共同决定，
    未显式 apply 时连 outbox_guard 也只做只读预演，绝不落库。
    """
    hc = cfg if cfg is not None else load_config()
    nf = clock(now_fn)
    hstore.create_tables(conn)
    # 安全阀：require_apply_flag=true 时，只有显式 --apply 才允许真实写库
    effective_apply = bool(apply_changes)
    out: dict = {"at": float(nf()), "enabled": hc.enabled,
                 "apply_guard": {"require_apply_flag": hc.container.require_apply_flag,
                                 "apply_changes": bool(apply_changes),
                                 "effective_apply": effective_apply}}
    if not hc.enabled:
        out["skipped"] = "hardening.enabled=false"
        return out
    try:
        if hc.ttl_selfheal.enabled:
            out["ttl"] = ttl_selfheal.catch_up(
                conn, now_fn=nf, cfg=ttl_selfheal.TtlSelfHealConfig(
                    catch_up_after_days=hc.ttl_selfheal.catch_up_after_days,
                    first_run_baseline=hc.ttl_selfheal.first_run_baseline,
                    max_catch_up_per_start=hc.ttl_selfheal.max_catch_up_per_start))
        else:
            out["ttl"] = {"skipped": "hardening.ttl_selfheal.enabled=false"}
    except Exception as e:
        out["ttl"] = {"ran": False, "reason": f"{type(e).__name__}: {e}"}
    try:
        if hc.outbox_guard.enabled:
            out["outbox"] = outbox_guard.enforce(
                conn, cfg=outbox_guard.OutboxGuardConfig(
                    max_pending=hc.outbox_guard.max_pending,
                    max_age_days=hc.outbox_guard.max_age_days,
                    max_attempts=hc.outbox_guard.max_attempts,
                    retain_done_days=hc.outbox_guard.retain_done_days,
                    prune_batch=hc.outbox_guard.prune_batch),
                now_fn=nf, dry_run=not effective_apply)
        else:
            out["outbox"] = {"skipped": "hardening.outbox_guard.enabled=false"}
    except Exception as e:
        out["outbox"] = {"error": f"{type(e).__name__}: {e}"}
    try:
        if hc.provenance_gc.enabled:
            out["provenance"] = provenance_gc.sweep(
                conn, cfg=provenance_gc.ProvenanceGcConfig(
                    dry_run_default=hc.provenance_gc.dry_run,
                    stale_after_days=hc.provenance_gc.stale_after_days,
                    batch_size=hc.provenance_gc.batch_size),
                now_fn=nf, dry_run=(not effective_apply) if hc.provenance_gc.dry_run else False)
        else:
            out["provenance"] = {"skipped": "hardening.provenance_gc.enabled=false"}
    except Exception as e:
        out["provenance"] = {"error": f"{type(e).__name__}: {e}"}
    try:
        if hc.stale_scan.enabled:
            out["stale"] = stale_scan.scan_once(
                conn, cfg=stale_scan.StaleScanConfig(
                    dry_run_default=hc.stale_scan.dry_run,
                    stale_age_days=hc.stale_scan.stale_age_days),
                now_fn=nf, dry_run=(not effective_apply) if hc.stale_scan.dry_run else False)
        else:
            out["stale"] = {"skipped": "hardening.stale_scan.enabled=false"}
    except Exception as e:
        out["stale"] = {"error": f"{type(e).__name__}: {e}"}
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：`argv`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_mutually_exclusive_group`、`g.add_argument`、`ap.add_argument`、`ap.parse_args`、`load_config`、`_open_conn`、`hstore.create_tables` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="neuro-hardening-daemon")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true")
    g.add_argument("--forever", action="store_true")
    g.add_argument("--catch-up-ttl", action="store_true")
    g.add_argument("--guard-outbox", action="store_true")
    g.add_argument("--sweep-provenance", action="store_true")
    g.add_argument("--scan-stale", action="store_true")
    g.add_argument("--review-queue-stats", action="store_true")
    ap.add_argument("--apply", action="store_true", help="显式确认：把 dry-run 动作落库")
    ap.add_argument("--db", default=None)
    a = ap.parse_args(argv)
    cfg = load_config()
    conn = _open_conn(a.db, cfg)
    hstore.create_tables(conn)

    if a.catch_up_ttl:
        rep = ttl_selfheal.catch_up(conn, now_fn=clock(None))
    elif a.guard_outbox:
        rep = outbox_guard.enforce(conn, now_fn=clock(None))
    elif a.sweep_provenance:
        rep = provenance_gc.sweep(conn, dry_run=not a.apply, now_fn=clock(None))
    elif a.scan_stale:
        rep = stale_scan.scan_once(conn, dry_run=not a.apply, now_fn=clock(None))
    elif a.review_queue_stats:
        rep = ReviewQueueGuard(conn).stats()
    else:  # --once 或默认
        rep = run_once(conn, cfg=cfg, apply_changes=a.apply)
        if a.forever:
            while True:
                print(json.dumps(rep, ensure_ascii=False), flush=True)
                time.sleep(int(cfg.daemon.interval_seconds))
                rep = run_once(conn, cfg=cfg, apply_changes=a.apply)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
