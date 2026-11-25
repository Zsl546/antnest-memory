"""S6 · provenance 孤儿记录 —— 根治（孤儿扫描 + 标 orphaned + GC 审计，设计 §6）。

纯加法：按 mem_id 应用层外键语义扫描 ingest_provenance；只 UPDATE sync_status
与写自己的 provenance_gc_log，不建外键、不改 INGEST_PROV_SCHEMA、物理行永不删。
复用 lifecycle._stale_provenance_for_mem 的「标 stale 而非物理删」保守范式。

诚实边界：判据 c（长期悬挂）是启发式，默认开启可关，误标可人工恢复 sync_status；
跨库迁移需显式 mem_id 映射，本模块只按现有 mem_id 判定。

零污染：conn / now_fn / dry_run 注入；dry_run 默认必须为 True（防误标）。
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0


@dataclass
class ProvenanceGcConfig:
    include_statuses: tuple = ("deleted",)
    stale_sync_statuses: tuple = ("deferred", "failed")
    stale_after_days: float = 90.0
    batch_size: int = 500
    dry_run_default: bool = True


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


def stats(conn: sqlite3.Connection) -> dict:
    by_status = {r["sync_status"]: r["c"] for r in conn.execute(
        "SELECT sync_status, COUNT(*) c FROM ingest_provenance GROUP BY sync_status")}
    gc_log = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
    return {"total": total, "by_status": by_status, "gc_log": gc_log,
            "orphaned": by_status.get("orphaned", 0)}
