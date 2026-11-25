"""永久记忆存储：SQLite + WAL，落盘即永久。所有工具共享同一份去重数据库。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any

from .config import Config


SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    exact_hash    TEXT UNIQUE NOT NULL,
    simhash       TEXT NOT NULL,          -- 64位无符号存文本，规避SQLite有符号溢出
    content       TEXT NOT NULL,
    mem_type      TEXT NOT NULL,
    layers        TEXT NOT NULL,          -- JSON array: 实际写入的引擎层
    quality       REAL NOT NULL,
    importance    REAL NOT NULL DEFAULT 1.0,
    status        TEXT NOT NULL DEFAULT 'active',  -- active/superseded/archived
    superseded_by INTEGER,
    created_at    REAL NOT NULL,
    last_access   REAL NOT NULL,
    access_count  INTEGER NOT NULL DEFAULT 0,
    meta          TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_hash ON memories(exact_hash);
CREATE INDEX IF NOT EXISTS idx_simhash ON memories(simhash);
CREATE INDEX IF NOT EXISTS idx_status ON memories(status);
CREATE INDEX IF NOT EXISTS idx_type ON memories(mem_type);

CREATE TABLE IF NOT EXISTS access_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id    INTEGER,
    query     TEXT,
    at        REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS supersede_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    old_id    INTEGER,
    new_id    INTEGER,
    reason    TEXT,
    at        REAL NOT NULL
);

-- [批次2] 投递失败重试队列：仅同步 dispatch 失败时入队，成功路径不受影响
CREATE TABLE IF NOT EXISTS outbox (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    layer      TEXT NOT NULL,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',  -- pending/done/failed
    attempts   INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at REAL NOT NULL,
    next_retry REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status, next_retry);
"""


class MemoryStore:
    def __init__(self, cfg: Config):
        os.makedirs(os.path.dirname(cfg.db_path), exist_ok=True)
        # [R2·V2] RLock 串行化全部 DB 读写；可重入，允许脑层临界区内嵌套调 store 方法。
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(cfg.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        # [批次4] 并发加固：写锁等待 5s，避免多实例/多线程 database is locked
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)
        # [批次4] FTS5 全文检索加速（可选）：失败则静默跳过，回退原 SimHash 路径
        try:
            self.conn.executescript("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts
                USING fts5(content, content='memories', content_rowid='id');
                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES('delete', old.id, old.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES('delete', old.id, old.content);
                    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
                END;
            """)
            self.conn.commit()
            self.has_fts = True
        except Exception:
            self.has_fts = False

    @contextmanager
    def locked(self):
        """[R2·V2] 所有 DB 访问的唯一入口；RLock 可重入，脑层临界区可嵌套调 store 方法。"""
        with self._lock:
            yield self.conn

    def insert(self, *, exact_hash, simhash, content, mem_type, layers, quality,
               importance=1.0, meta=None) -> int:
        with self.locked() as conn:
            now = time.time()
            cur = conn.execute(
                """INSERT INTO memories
                   (exact_hash, simhash, content, mem_type, layers, quality, importance,
                    status, created_at, last_access, access_count, meta)
                   VALUES (?,?,?,?,?,?,?,'active',?,?,0,?)""",
                (exact_hash, str(simhash), content, mem_type, json.dumps(layers, ensure_ascii=False),
                 quality, importance, now, now, json.dumps(meta or {}, ensure_ascii=False)))
            conn.commit()
            return cur.lastrowid

    def insert_if_absent(self, *, exact_hash, simhash, content, mem_type,
                         layers, quality, importance=1.0, meta=None) -> tuple[str, int | None]:
        """[R2·V3] 原子插入：命中 exact_hash UNIQUE 返回 ('duplicate', 已存在id)，绝不抛 UNIQUE 异常。"""
        with self.locked() as conn:
            now = time.time()
            cur = conn.execute(
                """INSERT INTO memories
                   (exact_hash, simhash, content, mem_type, layers, quality, importance,
                    status, created_at, last_access, access_count, meta)
                   VALUES (?,?,?,?,?,?,?,'active',?,?,0,?)
                   ON CONFLICT(exact_hash) DO NOTHING""",
                (exact_hash, str(simhash), content, mem_type, json.dumps(layers, ensure_ascii=False),
                 quality, importance, now, now, json.dumps(meta or {}, ensure_ascii=False)))
            conn.commit()
            if cur.rowcount == 0:  # 被 UNIQUE 拦截：同事实已存在
                row = conn.execute("SELECT id FROM memories WHERE exact_hash=?",
                                   (exact_hash,)).fetchone()
                return "duplicate", (row["id"] if row else None)
            return "stored", cur.lastrowid

    def exists(self, mid: int) -> bool:
        """[R2·V7] 存在性校验（不限 status），供 correct() 前置校验复用。"""
        with self.locked() as conn:
            return conn.execute("SELECT 1 FROM memories WHERE id=?", (mid,)).fetchone() is not None

    def all_fingerprints(self, status="active"):
        with self.locked() as conn:
            return [(r["id"], r["exact_hash"], int(r["simhash"]), r["content"])
                    for r in conn.execute(
                        "SELECT id, exact_hash, simhash, content FROM memories WHERE status=?", (status,))]

    def get(self, mid: int):
        with self.locked() as conn:
            r = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
            return dict(r) if r else None

    def supersede(self, old_id: int, new_id: int, reason=""):
        """新证据修正旧事实：标记 superseded，保留审计链，绝不物理删除。"""
        with self.locked() as conn:
            conn.execute("UPDATE memories SET status='superseded', superseded_by=? WHERE id=?",
                         (new_id, old_id))
            conn.execute("INSERT INTO supersede_log(old_id,new_id,reason,at) VALUES (?,?,?,?)",
                         (old_id, new_id, reason, time.time()))
            conn.commit()

    def touch(self, mid: int, query: str = ""):
        with self.locked() as conn:
            conn.execute("UPDATE memories SET last_access=?, access_count=access_count+1 WHERE id=?",
                         (time.time(), mid))
            conn.execute("INSERT INTO access_log(mem_id,query,at) VALUES (?,?,?)",
                         (mid, query, time.time()))
            conn.commit()

    def archive(self, mid: int):
        with self.locked() as conn:
            conn.execute("UPDATE memories SET status='archived' WHERE id=?", (mid,))
            conn.commit()

    def active_rows(self):
        with self.locked() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM memories WHERE status='active'")]

    # ---- [批次3] 幽灵记忆过滤：只读返回已被否定的内容，供读回比对 ----
    def superseded_contents(self) -> list[str]:
        with self.locked() as conn:
            return [r["content"] for r in conn.execute(
                "SELECT content FROM memories WHERE status='superseded'")]

    # ---- [批次4] 日志保留窗口 + FTS 检索：纯新增 ----
    def fts_search(self, query: str, limit: int = 20) -> list[int]:
        """FTS5 全文检索命中 id；不可用时返回空（由调用方回退原路径）。"""
        if not getattr(self, "has_fts", False):
            return []
        with self.locked() as conn:
            try:
                rows = conn.execute(
                    "SELECT rowid FROM memories_fts WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                    (query, limit)).fetchall()
                return [r["rowid"] for r in rows]
            except Exception:
                return []

    def prune_logs(self, keep_days: float = 90.0) -> dict:
        """清理超过保留期的 access_log，防止无限膨胀（supersede_log 是审计链，保留不删）。"""
        with self.locked() as conn:
            cutoff = time.time() - keep_days * 86400
            cur = conn.execute("DELETE FROM access_log WHERE at < ?", (cutoff,))
            conn.commit()
            return {"deleted_access_log": cur.rowcount, "keep_days": keep_days}

    def stats(self):
        with self.locked() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM memories GROUP BY status").fetchall()
            by_type = conn.execute(
                "SELECT mem_type, COUNT(*) c FROM memories GROUP BY mem_type").fetchall()
            return {
                "by_status": {r["status"]: r["c"] for r in rows},
                "by_type": {r["mem_type"]: r["c"] for r in by_type},
                "total": conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
            }

    # ---- [批次2] outbox 重试队列：纯新增方法，不触碰既有方法 ----
    def outbox_enqueue(self, layer: str, payload: dict, error: str = ""):
        with self.locked() as conn:
            conn.execute(
                """INSERT INTO outbox(layer,payload,status,attempts,last_error,created_at,next_retry)
                   VALUES (?,?,'pending',0,?,?,?)""",
                (layer, json.dumps(payload, ensure_ascii=False), error[:200],
                 time.time(), time.time()))
            conn.commit()

    def outbox_due(self, limit: int = 20, now: float | None = None):
        with self.locked() as conn:
            now = now if now is not None else time.time()
            return [dict(r) for r in conn.execute(
                "SELECT * FROM outbox WHERE status='pending' AND next_retry<=? ORDER BY id LIMIT ?",
                (now, limit))]

    def outbox_done(self, oid: int):
        with self.locked() as conn:
            conn.execute("UPDATE outbox SET status='done' WHERE id=?", (oid,))
            conn.commit()

    def outbox_fail(self, oid: int, error: str, backoff: float):
        with self.locked() as conn:
            conn.execute(
                """UPDATE outbox SET attempts=attempts+1, last_error=?, next_retry=? WHERE id=?""",
                (error[:200], time.time() + backoff, oid))
            conn.commit()

    def outbox_stats(self):
        with self.locked() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM outbox GROUP BY status").fetchall()
            return {r["status"]: r["c"] for r in rows}

    def close(self):
        with self.locked() as conn:
            conn.close()
