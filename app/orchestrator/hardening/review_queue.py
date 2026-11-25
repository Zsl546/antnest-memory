"""A5 · judge 降级堆积 —— 根治（容量上限 + 老化淘汰 + 归档可恢复，设计 §5）。

纯加法：`ReviewQueueGuard` 由 SnapshotCortex（S1 新类）可选持有；未注入时
`_need_human` 行为与今天逐字一致。被淘汰条目完整写入 review_queue_archive
（非静默丢弃），可人工 restore。

零污染：conn / now_fn 注入；只写自己的归档表。
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0


@dataclass
class ReviewQueueConfig:
    max_pending: int = 5000
    max_age_days: float = 30.0
    archive_enabled: bool = True


class ReviewQueueGuard:
    def __init__(self, conn: sqlite3.Connection, cfg: ReviewQueueConfig | None = None,
                 now_fn=None):
        self.conn = conn
        self.cfg = cfg or ReviewQueueConfig()
        self.now_fn = clock(now_fn)
        hstore.create_tables(conn)

    def _archive(self, entry: dict, reason: str, queue: str) -> None:
        self.conn.execute(
            "INSERT INTO review_queue_archive(queue,payload,eviction_reason,at) "
            "VALUES (?,?,?,?)",
            (queue, json.dumps(entry, ensure_ascii=False, default=str),
             reason, float(self.now_fn())))

    def enforce(self, entries: list[dict], *, reason: str = "enqueue") -> tuple[list[dict], dict]:
        """1) 老化 at<now-max_age_days → 归档(age)；2) 容量超限 → FIFO 最老归档(capacity)。"""
        now = float(self.now_fn())
        cutoff = now - float(self.cfg.max_age_days) * _DAY
        archived_age: list[dict] = []
        kept: list[dict] = []
        for e in entries:
            at = e.get("at") if isinstance(e, dict) else None
            if isinstance(at, (int, float)) and float(at) < cutoff:
                archived_age.append(e)
            else:
                kept.append(e)
        # 容量：仍超限 → 按原顺序（FIFO，最老在前）归档至 max_pending
        archived_cap: list[dict] = []
        overflow = max(0, len(kept) - int(self.cfg.max_pending))
        if overflow:
            archived_cap = kept[:overflow]
            kept = kept[overflow:]
        if self.cfg.archive_enabled:
            for e in archived_age:
                self._archive(e, "age", reason)
            for e in archived_cap:
                self._archive(e, "capacity", reason)
            self.conn.commit()
        info = {"archived_age": len(archived_age),
                "archived_cap": len(archived_cap), "kept": len(kept),
                "archived": len(archived_age) + len(archived_cap)}
        return kept, info

    def restore(self, archive_id: int) -> dict | None:
        """人工恢复入口：返回归档条目 payload（不自动回队，需调用方显式处理）。"""
        row = self.conn.execute(
            "SELECT payload,eviction_reason FROM review_queue_archive WHERE id=?",
            (int(archive_id),)).fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row["payload"])
        except (ValueError, TypeError):
            return None
        return {"payload": payload, "eviction_reason": row["eviction_reason"],
                "archive_id": int(archive_id)}

    def stats(self) -> dict:
        total = self.conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
        rows = self.conn.execute(
            "SELECT eviction_reason, COUNT(*) c FROM review_queue_archive GROUP BY eviction_reason"
        ).fetchall()
        return {"archived_total": total,
                "by_reason": {r["eviction_reason"]: r["c"] for r in rows},
                "max_pending": self.cfg.max_pending,
                "max_age_days": self.cfg.max_age_days}
