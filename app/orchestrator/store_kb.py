"""项目级向量知识库 · 存储地基（纯加法）。

职责：4 张新表的 DDL + 读写辅助。全部 CREATE TABLE IF NOT EXISTS，
不改 store.py 的 SCHEMA 常量，不改 MemoryStore 现有任何方法；老库零迁移、
一条不丢。新表由独立函数 create_tables(conn) 创建，不调用即不存在。

表（依据设计 §4.4 / 落地清单 §3.1）：
  lifecycle_review  TTL 审核状态（pending_review/delete_candidate/judged/keep/compress/delete）
  kb_staging        采集暂存 + 增量去重（UNIQUE(project, content_hash) 幂等键）
  kb_provenance     溯源：无来源不入库
  tombstone         删除/压缩审计链（墓碑，不物理丢审计）
"""
from __future__ import annotations

import json
import time
from typing import Any, Iterable

# 新表 DDL —— 独立常量，绝不并入 store.SCHEMA
KB_SCHEMA = """
CREATE TABLE IF NOT EXISTS lifecycle_review (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id        INTEGER NOT NULL,
    state         TEXT NOT NULL DEFAULT 'pending_review',
    verdict       TEXT,
    judge_conf    REAL,
    reviewer      TEXT,
    last_access_at REAL,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lc_state ON lifecycle_review(state);
CREATE INDEX IF NOT EXISTS idx_lc_mem ON lifecycle_review(mem_id);

CREATE TABLE IF NOT EXISTS kb_staging (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    project       TEXT NOT NULL,
    source_url    TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    clean_text    TEXT NOT NULL,
    state         TEXT NOT NULL DEFAULT 'staging',
    created_at    REAL NOT NULL,
    UNIQUE(project, content_hash)
);
CREATE INDEX IF NOT EXISTS idx_stage_state ON kb_staging(project, state);

CREATE TABLE IF NOT EXISTS kb_provenance (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id      TEXT NOT NULL,
    project       TEXT NOT NULL,
    source_url    TEXT NOT NULL,
    source_kind   TEXT NOT NULL DEFAULT 'web',
    space_id      TEXT,
    node_id       TEXT,
    content_sha256 TEXT NOT NULL,
    fetched_at    REAL NOT NULL,
    judge_verdict TEXT,
    reviewer      TEXT,
    node_state    TEXT NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS idx_prov_entry ON kb_provenance(entry_id);
CREATE INDEX IF NOT EXISTS idx_prov_proj ON kb_provenance(project);

CREATE TABLE IF NOT EXISTS tombstone (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id        INTEGER NOT NULL,
    reason        TEXT,
    action        TEXT NOT NULL,
    project_node_id TEXT,
    deleted_at    REAL NOT NULL,
    reviewer      TEXT
);
CREATE INDEX IF NOT EXISTS idx_tomb_mem ON tombstone(mem_id);
"""


def create_tables(conn) -> None:
    """独立建表；幂等。调用方显式调用才建，不调用对老库零影响。"""
    conn.executescript(KB_SCHEMA)
    conn.commit()


# ---------------- kb_staging ----------------
def stage_item(conn, *, project: str, source_url: str, content_hash: str,
               clean_text: str, state: str = "staging") -> int:
    """暂存条目，幂等键 (project, content_hash)。重复返回既有 id（不覆盖原文）。
    无来源不入库：source_url 为空/空白直接拒写；本地采集无 URL 时用明确占位
    来源标识（如 local://...），禁止空串入库。"""
    if not str(source_url or "").strip():
        raise ValueError("stage_item 缺 source_url：无来源不入库（本地来源请用 local:// 占位标识）")
    now = time.time()
    conn.execute(
        """INSERT OR IGNORE INTO kb_staging
           (project, source_url, content_hash, clean_text, state, created_at)
           VALUES (?,?,?,?,?,?)""",
        (project, source_url, content_hash, clean_text, state, now))
    conn.commit()
    row = conn.execute(
        "SELECT id FROM kb_staging WHERE project=? AND content_hash=?",
        (project, content_hash)).fetchone()
    return int(row[0])


def set_staging_state(conn, item_id: int, state: str) -> None:
    conn.execute("UPDATE kb_staging SET state=? WHERE id=?", (state, item_id))
    conn.commit()


def staging_by_hash(conn, project: str, content_hash: str):
    row = conn.execute(
        "SELECT * FROM kb_staging WHERE project=? AND content_hash=?",
        (project, content_hash)).fetchone()
    return dict(row) if row else None


def list_staging(conn, *, project: str | None = None,
                 state: str | None = None) -> list[dict]:
    sql, params = "SELECT * FROM kb_staging WHERE 1=1", []
    if project is not None:
        sql += " AND project=?"; params.append(project)
    if state is not None:
        sql += " AND state=?"; params.append(state)
    sql += " ORDER BY id"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ---------------- kb_provenance ----------------
def _asdict(obj) -> dict:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dataclass_fields__"):
        from dataclasses import asdict
        return asdict(obj)
    if hasattr(obj, "__dict__"):
        return dict(obj.__dict__)
    return {}


def write_provenance(conn, *, entry, source, project: str, node_id: str | None,
                     verdict: str | None, reviewer: str) -> int:
    """溯源绑定（确定性操作）：无来源不入库——缺 content_sha256 直接拒写。"""
    e, s = _asdict(entry), _asdict(source)
    sha = s.get("content_sha256") or e.get("content_sha256")
    if not sha:
        raise ValueError("provenance 缺 content_sha256：无来源不入库")
    entry_id = e.get("entry_id") or s.get("entry_id") or ""
    source_url = s.get("source_url") or e.get("source_url") or ""
    if not str(source_url or "").strip():
        raise ValueError("provenance 缺 source_url：无来源不入库（本地来源请用 local:// 占位标识）")
    source_kind = s.get("source_kind") or "web"
    space_id = s.get("space_id")
    node_state = s.get("node_state") or "active"
    fetched_at = s.get("fetched_at") or time.time()
    cur = conn.execute(
        """INSERT INTO kb_provenance
           (entry_id, project, source_url, source_kind, space_id, node_id,
            content_sha256, fetched_at, judge_verdict, reviewer, node_state)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (entry_id, project, source_url, source_kind, space_id, node_id, sha,
         fetched_at, verdict, reviewer, node_state))
    conn.commit()
    return int(cur.lastrowid)


def list_provenance(conn, *, project: str | None = None,
                    entry_id: str | None = None) -> list[dict]:
    sql, params = "SELECT * FROM kb_provenance WHERE 1=1", []
    if project is not None:
        sql += " AND project=?"; params.append(project)
    if entry_id is not None:
        sql += " AND entry_id=?"; params.append(entry_id)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", params).fetchall()]


def mark_provenance_stale(conn, *, entry_id: str, reviewer: str = "system") -> int:
    """库侧无删除 API：淘汰=标 stale（非物理删除）。"""
    cur = conn.execute(
        "UPDATE kb_provenance SET node_state='stale' WHERE entry_id=?", (entry_id,))
    conn.commit()
    return cur.rowcount


# ---------------- lifecycle_review ----------------
def upsert_lifecycle_review(conn, *, mem_id: int, state: str,
                            verdict: str | None = None, judge_conf: float | None = None,
                            reviewer: str | None = None,
                            last_access_at: float | None = None) -> None:
    now = time.time()
    conn.execute(
        """INSERT INTO lifecycle_review
           (mem_id, state, verdict, judge_conf, reviewer, last_access_at, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (mem_id, state, verdict, judge_conf, reviewer, last_access_at, now, now))
    conn.commit()


def latest_lifecycle_review(conn, mem_id: int):
    row = conn.execute(
        "SELECT * FROM lifecycle_review WHERE mem_id=? ORDER BY id DESC LIMIT 1",
        (mem_id,)).fetchone()
    return dict(row) if row else None


def list_lifecycle_reviews(conn, *, state: str | None = None) -> list[dict]:
    if state is None:
        rows = conn.execute("SELECT * FROM lifecycle_review ORDER BY id").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM lifecycle_review WHERE state=? ORDER BY id", (state,)).fetchall()
    return [dict(r) for r in rows]


# ---------------- tombstone ----------------
def write_tombstone(conn, *, mem_id: int, action: str, reason: str = "",
                    project_node_id: str | None = None,
                    reviewer: str = "system") -> int:
    if action not in ("compress", "delete"):
        raise ValueError(f"未知墓碑动作: {action}")
    cur = conn.execute(
        """INSERT INTO tombstone(mem_id, reason, action, project_node_id, deleted_at, reviewer)
           VALUES (?,?,?,?,?,?)""",
        (mem_id, reason[:500], action, project_node_id, time.time(), reviewer))
    conn.commit()
    return int(cur.lastrowid)


def list_tombstones(conn, *, mem_id: int | None = None) -> list[dict]:
    if mem_id is None:
        rows = conn.execute("SELECT * FROM tombstone ORDER BY id").fetchall()
    else:
        rows = conn.execute("SELECT * FROM tombstone WHERE mem_id=? ORDER BY id", (mem_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------------- status 变更（仅改 memories 的 TEXT 列取值，不改表结构）----------------
def set_memory_status(conn, mem_id: int, status: str) -> None:
    """status ∈ active/compressed/deleted（+ 现有 superseded/archived）。"""
    if status not in ("active", "compressed", "deleted", "superseded", "archived"):
        raise ValueError(f"未知 status: {status}")
    conn.execute("UPDATE memories SET status=? WHERE id=?", (status, mem_id))
    conn.commit()


def get_memory(conn, mem_id: int):
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mem_id,)).fetchone()
    return dict(row) if row else None


def kb_stats(conn) -> dict:
    """只读统计，供 verify_extensions 使用。"""
    out = {}
    for table in ("lifecycle_review", "kb_staging", "kb_provenance", "tombstone"):
        try:
            out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except Exception:
            out[table] = -1  # 表未创建
    return out
