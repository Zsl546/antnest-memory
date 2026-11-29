"""S6 · provenance 孤儿记录 —— 根治（孤儿扫描 + 标 orphaned + GC 审计，设计 §6）。

纯加法：按 mem_id 应用层外键语义扫描 ingest_provenance；只 UPDATE sync_status
与写自己的 provenance_gc_log，不建外键、不改 INGEST_PROV_SCHEMA、物理行永不删。
复用 lifecycle._stale_provenance_for_mem 的「标 stale 而非物理删」保守范式。

诚实边界：判据 c（长期悬挂）是启发式，默认开启可关，误标可人工恢复 sync_status；
跨库迁移需显式 mem_id 映射，本模块只按现有 mem_id 判定。

零污染：conn / now_fn / dry_run 注入；dry_run 默认必须为 True（防误标）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S6 · provenance 孤儿记录 —— 根治（孤儿扫描 + 标 orphaned + GC 审计，设计 §6）。 纯加法：按 mem_id 应用层外键语义扫描 ingest_provenance；只 UPDATE sync_status 与写自己的 provenance_gc_log，不建外键、不改 INGEST_PROV_SCHEMA、物理行永不删。 复用 lifecycle._stale_provenance_for_mem 的「标 stale 而非物理删」保守范
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProvenanceGcConfig`。
# 目的：定义 `ProvenanceGcConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ProvenanceGcConfig:
    include_statuses: tuple = ("deleted",)
    stale_sync_statuses: tuple = ("deferred", "failed")
    stale_after_days: float = 90.0
    batch_size: int = 500
    dry_run_default: bool = True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_where_and_params`。
# 目的：孤儿判据 a/b/c 的确定性 SQL（不做任何内容语义判断）。
# 输入：`cfg`（ProvenanceGcConfig）、`now`（float）。
# 输出：返回类型声明为 `tuple[str, tuple]`。
# 副作用：函数体直接调用 `list`、`','.join`、`float`、`tuple`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _where_and_params(cfg: ProvenanceGcConfig, now: float) -> tuple[str, tuple]:
    """孤儿判据 a/b/c 的确定性 SQL（不做任何内容语义判断）。"""
    inc = list(cfg.include_statuses) or ["deleted"]
    stale = list(cfg.stale_sync_statuses) or ["deferred", "failed"]
    inc_ph = ",".join("?" for _ in inc)
    stale_ph = ",".join("?" for _ in stale)
    cutoff = now - float(cfg.stale_after_days) * _DAY
    where = (
        "(p.mem_id NOT IN (SELECT id FROM memories) "
        f"OR p.mem_id IN (SELECT id FROM memories WHERE status IN ({inc_ph})) "
        f"OR (p.at < ? AND p.sync_status IN ({stale_ph})))"
    )
    params = tuple(inc) + (cutoff,) + tuple(stale)
    return where, params


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `find_orphans`。
# 目的：返回命中孤儿判据的 provenance 行（只读）。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `cfg`（ProvenanceGcConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `ProvenanceGcConfig`、`float`、`clock(now_fn)`、`clock`、`_where_and_params`、`conn.execute(f'SELECT id,mem_id,source,project,kb_node_id,sync_status,at FROM ingest_provenance p WHERE {where} ORDER BY p.id LIMIT ?', params + (int(cfg.batch_size),)).fetchall`、`conn.execute`、`int` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def find_orphans(conn: sqlite3.Connection, *, cfg: ProvenanceGcConfig | None = None,
                 now_fn=None) -> list[dict]:
    """返回命中孤儿判据的 provenance 行（只读）。"""
    cfg = cfg or ProvenanceGcConfig()
    now = float(clock(now_fn)())
    where, params = _where_and_params(cfg, now)
    rows = conn.execute(
        "SELECT id,mem_id,source,project,kb_node_id,sync_status,at "
        f"FROM ingest_provenance p WHERE {where} ORDER BY p.id LIMIT ?",
        params + (int(cfg.batch_size),)).fetchall()
    return [dict(r) for r in rows]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `sweep`。
# 目的：dry_run=True（默认）只报告；False 标 sync_status='orphaned' + 写 GC 审计。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `cfg`（ProvenanceGcConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `dry_run`，默认 `None`、关键字参数 `reviewer`（str），默认 `'system_gc'`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ProvenanceGcConfig`、`clock`、`float`、`now_fn`、`bool`、`hstore.create_tables`、`find_orphans`、`o.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def sweep(conn: sqlite3.Connection, *, cfg: ProvenanceGcConfig | None = None,
          now_fn=None, dry_run=None, reviewer: str = "system_gc") -> dict:
    """dry_run=True（默认）只报告；False 标 sync_status='orphaned' + 写 GC 审计。"""
    cfg = cfg or ProvenanceGcConfig()
    now_fn = clock(now_fn)
    now = float(now_fn())
    is_dry = cfg.dry_run_default if dry_run is None else bool(dry_run)
    hstore.create_tables(conn)
    orphans = find_orphans(conn, cfg=cfg, now_fn=lambda: now)
    # 只标仍非 orphaned 的行（幂等）
    targets = [o for o in orphans if o.get("sync_status") != "orphaned"]
    marked = 0
    if not is_dry:
        for o in targets:
            conn.execute(
                "UPDATE ingest_provenance SET sync_status='orphaned' WHERE id=?",
                (o["id"],))
            conn.execute(
                "INSERT INTO provenance_gc_log(prov_id,mem_id,action,at) VALUES (?,?,?,?)",
                (o["id"], o["mem_id"], "orphan_stale", now))
            marked += 1
        conn.commit()
    return {"dry_run": is_dry, "found": len(orphans), "marked": marked,
            "targets": [{"id": o["id"], "mem_id": o["mem_id"],
                         "sync_status": o.get("sync_status")} for o in targets],
            "reviewer": reviewer}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stats`。
# 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute`、`conn.execute('SELECT COUNT(*) FROM provenance_gc_log').fetchone`、`conn.execute('SELECT COUNT(*) FROM ingest_provenance').fetchone`、`by_status.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stats(conn: sqlite3.Connection) -> dict:
    by_status = {r["sync_status"]: r["c"] for r in conn.execute(
        "SELECT sync_status, COUNT(*) c FROM ingest_provenance GROUP BY sync_status")}
    gc_log = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
    return {"total": total, "by_status": by_status, "gc_log": gc_log,
            "orphaned": by_status.get("orphaned", 0)}
