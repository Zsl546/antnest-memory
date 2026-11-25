"""守护存储单一入口（R1 设计 §3.9 / §3.2 / §3.3）。

3 张新表全部 `CREATE TABLE IF NOT EXISTS`，独立 DDL 常量，绝不并入
store.SCHEMA / hardening_store.HARDENING_SCHEMA。另幂等创建共享 op_state
（与 hardening 同 schema，IF NOT EXISTS 对既有库为 no-op），使 Guardian
在仅注入一个空 conn 时也能独立写心跳/阈值覆盖。

零污染纪律：
  - 只接受调用方注入的 conn；本模块不读 NEURO_DB_PATH、不写死路径、不调时钟。
  - 所有写函数收 now_fn，时钟由调用方注入（固定时钟可精确断言）。
  - 只写 guard_* 三表与 op_state 的 guardian.* 键；绝不写 memories/outbox/
    supersede_log/access_log/obsidian-vault。
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from typing import Any

# R1 §3.9：3 张新表（独立常量，不并入任何既有 SCHEMA）
GUARDIAN_SCHEMA = """
CREATE TABLE IF NOT EXISTS guard_call_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tool        TEXT NOT NULL,
    args_digest TEXT NOT NULL DEFAULT '',
    args_bytes  INTEGER NOT NULL DEFAULT 0,
    outcome     TEXT NOT NULL,
    latency_ms  INTEGER NOT NULL DEFAULT 0,
    error_type  TEXT NOT NULL DEFAULT '',
    error_hash  TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT '',
    at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_guard_call_tool_at ON guard_call_log(tool, at);

CREATE TABLE IF NOT EXISTS guard_incident (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    kind             TEXT NOT NULL,
    subtype          TEXT NOT NULL,
    severity         TEXT NOT NULL,
    tool             TEXT NOT NULL DEFAULT '',
    fingerprint      TEXT NOT NULL,
    title            TEXT NOT NULL,
    detail           TEXT NOT NULL DEFAULT '{}',
    first_at         REAL NOT NULL,
    last_at          REAL NOT NULL,
    occurrences      INTEGER NOT NULL DEFAULT 1,
    state            TEXT NOT NULL DEFAULT 'open',
    suppressed_until REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_guard_inc_fp ON guard_incident(fingerprint, state);
CREATE INDEX IF NOT EXISTS idx_guard_inc_kind_state ON guard_incident(kind, state, last_at);

CREATE TABLE IF NOT EXISTS guard_action_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    action  TEXT NOT NULL,
    target  TEXT NOT NULL DEFAULT '',
    reason  TEXT NOT NULL DEFAULT '',
    params  TEXT NOT NULL DEFAULT '{}',
    result  TEXT NOT NULL DEFAULT '{}',
    confirm INTEGER NOT NULL DEFAULT 0,
    at      REAL NOT NULL
);
"""

# 共享 op_state（与 hardening_store 同 schema；IF NOT EXISTS 不改动既有表）
_OP_STATE_DDL = """
CREATE TABLE IF NOT EXISTS op_state (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at REAL NOT NULL
);
"""

GUARDIAN_TABLES = ("guard_call_log", "guard_incident", "guard_action_log")
SEVERITY_RANK = {"info": 0, "warn": 1, "critical": 2}

# 仓库根：orchestrator/guardian/guardian_store.py -> ../../.. 为项目根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def create_tables(conn: sqlite3.Connection) -> None:
    """幂等建齐 3 张守护表 + 共享 op_state；不触碰任何既有业务表。"""
    conn.executescript(GUARDIAN_SCHEMA + _OP_STATE_DDL)
    conn.commit()


def _now(now_fn) -> float:
    return float(now_fn()) if callable(now_fn) else 0.0


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str, sort_keys=True)


# ---------------- guard_call_log ----------------

def log_call(conn: sqlite3.Connection, rec: dict, *, now_fn=None) -> int:
    at = float(rec.get("at")) if rec.get("at") is not None else _now(now_fn)
    cur = conn.execute(
        "INSERT INTO guard_call_log(tool,args_digest,args_bytes,outcome,latency_ms,"
        "error_type,error_hash,source,at) VALUES (?,?,?,?,?,?,?,?,?)",
        (str(rec.get("tool", "")), str(rec.get("args_digest", "")),
         int(rec.get("args_bytes", 0)), str(rec.get("outcome", "unknown")),
         int(rec.get("latency_ms", 0)), str(rec.get("error_type", "")),
         str(rec.get("error_hash", "")), str(rec.get("source", "")), at))
    conn.commit()
    return int(cur.lastrowid)


def count_calls(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM guard_call_log").fetchone()[0])


def prune_calls(conn: sqlite3.Connection, max_rows: int) -> int:
    """按最旧裁剪到 max_rows 行，返回删除数（容量上限防线）。"""
    total = count_calls(conn)
    if total <= max_rows:
        return 0
    cur = conn.execute(
        "DELETE FROM guard_call_log WHERE id IN ("
        "SELECT id FROM guard_call_log ORDER BY at ASC, id ASC LIMIT ?)",
        (int(total - max_rows),))
    conn.commit()
    return cur.rowcount or 0


# ---------------- guard_incident ----------------

def find_incident(conn: sqlite3.Connection, fingerprint: str,
                  states: tuple[str, ...] = ("open", "ack")) -> dict | None:
    marks = ",".join("?" for _ in states)
    row = conn.execute(
        f"SELECT id,kind,subtype,severity,tool,fingerprint,title,detail,first_at,"
        f"last_at,occurrences,state,suppressed_until FROM guard_incident "
        f"WHERE fingerprint=? AND state IN ({marks}) "
        "ORDER BY last_at DESC LIMIT 1", (str(fingerprint),) + tuple(states)).fetchone()
    if row is None:
        return None
    return _incident_dict(row)


def _incident_dict(row) -> dict:
    return {
        "id": row[0], "kind": row[1], "subtype": row[2], "severity": row[3],
        "tool": row[4], "fingerprint": row[5], "title": row[6], "detail": row[7],
        "first_at": row[8], "last_at": row[9], "occurrences": row[10],
        "state": row[11], "suppressed_until": row[12],
    }


def upsert_incident(conn: sqlite3.Connection, *, kind: str, subtype: str,
                    severity: str, tool: str, fingerprint: str, title: str,
                    detail: dict | None = None, at: float = 0.0,
                    suppress_window_s: float = 300.0) -> tuple[int, bool]:
    """同 fp 在抑制窗口内只累加 occurrences（并按需提升 severity）；否则新建。

    返回 (incident_id, is_new)。
    """
    existing = find_incident(conn, fingerprint)
    if existing is not None and (float(at) - float(existing["last_at"])) < float(suppress_window_s):
        new_rank = SEVERITY_RANK.get(severity, 0)
        old_rank = SEVERITY_RANK.get(existing["severity"], 0)
        new_sev = severity if new_rank > old_rank else existing["severity"]
        conn.execute(
            "UPDATE guard_incident SET occurrences=occurrences+1, last_at=?, "
            "severity=?, detail=? WHERE id=?",
            (float(at), new_sev, _dumps(detail or {}), int(existing["id"])))
        conn.commit()
        return int(existing["id"]), False
    cur = conn.execute(
        "INSERT INTO guard_incident(kind,subtype,severity,tool,fingerprint,title,"
        "detail,first_at,last_at,occurrences,state,suppressed_until) "
        "VALUES (?,?,?,?,?,?,?,?,?,1,'open',?)",
        (str(kind), str(subtype), str(severity), str(tool), str(fingerprint),
         str(title), _dumps(detail or {}), float(at), float(at),
         float(at) + float(suppress_window_s)))
    conn.commit()
    return int(cur.lastrowid), True


def set_incident_severity(conn: sqlite3.Connection, incident_id: int, severity: str) -> None:
    """升级 incident severity（同 fp 窗口内 >=5 次 -> critical，§3.2）。"""
    conn.execute("UPDATE guard_incident SET severity=? WHERE id=?",
                 (str(severity), int(incident_id)))
    conn.commit()


def count_incidents(conn: sqlite3.Connection, state: str | None = None) -> int:
    if state is None:
        return int(conn.execute("SELECT COUNT(*) FROM guard_incident").fetchone()[0])
    return int(conn.execute(
        "SELECT COUNT(*) FROM guard_incident WHERE state=?", (str(state),)).fetchone()[0])


def prune_incidents(conn: sqlite3.Connection, max_rows: int) -> int:
    """容量上限：先删最旧 resolved/suppressed，再删最旧 ack，绝不静默丢 open。"""
    total = count_incidents(conn)
    if total <= max_rows:
        return 0
    need = int(total - max_rows)
    deleted = 0
    for state_group in (("resolved", "suppressed"), ("ack",)):
        if need <= 0:
            break
        marks = ",".join("?" for _ in state_group)
        rows = conn.execute(
            f"SELECT id FROM guard_incident WHERE state IN ({marks}) "
            "ORDER BY last_at ASC, id ASC LIMIT ?",
            tuple(state_group) + (int(need),)).fetchall()
        ids = [int(r[0]) for r in rows]
        if ids:
            q = ",".join("?" for _ in ids)
            cur = conn.execute(f"DELETE FROM guard_incident WHERE id IN ({q})", tuple(ids))
            deleted += cur.rowcount or 0
            need -= cur.rowcount or 0
    conn.commit()
    return deleted


def list_incidents(conn: sqlite3.Connection, *, kind: str = "all",
                   state: str = "open", severity_min: str = "info",
                   limit: int = 20, since: float | None = None) -> list[dict]:
    where, params = [], []
    if kind != "all":
        where.append("kind=?")
        params.append(str(kind))
    if state != "all":
        where.append("state=?")
        params.append(str(state))
    rank = SEVERITY_RANK.get(severity_min, 0)
    if rank > 0:
        where.append(f"severity IN ({','.join('?' for _ in range(rank, len(SEVERITY_RANK)))})")
        params.extend([s for s, r in sorted(SEVERITY_RANK.items(), key=lambda kv: kv[1]) if r >= rank])
    if since is not None:
        where.append("last_at>=?")
        params.append(float(since))
    sql = (
        "SELECT id,kind,subtype,severity,tool,fingerprint,title,detail,first_at,"
        "last_at,occurrences,state,suppressed_until FROM guard_incident")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY last_at DESC, id DESC LIMIT ?"
    params.append(int(min(max(1, limit), 100)))
    rows = conn.execute(sql, tuple(params)).fetchall()
    return [_incident_dict(r) for r in rows]


def set_incident_state(conn: sqlite3.Connection, incident_id: int, state: str,
                       *, now_fn=None) -> bool:
    cur = conn.execute(
        "UPDATE guard_incident SET state=?, last_at=? WHERE id=?",
        (str(state), _now(now_fn), int(incident_id)))
    conn.commit()
    return (cur.rowcount or 0) > 0


# ---------------- guard_action_log ----------------

def log_action(conn: sqlite3.Connection, *, action: str, target: str = "",
               reason: str = "", params: dict | None = None,
               result: dict | None = None, confirm: bool = False,
               now_fn=None) -> int:
    cur = conn.execute(
        "INSERT INTO guard_action_log(action,target,reason,params,result,confirm,at) "
        "VALUES (?,?,?,?,?,?,?)",
        (str(action), str(target), str(reason), _dumps(params or {}),
         _dumps(result or {}), int(bool(confirm)), _now(now_fn)))
    conn.commit()
    return int(cur.lastrowid)


# ---------------- op_state（心跳 / 阈值覆盖，复用 hardening 表）----------------

def op_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM op_state WHERE key=?", (str(key),)).fetchone()
    return row[0] if row else default


def op_set(conn: sqlite3.Connection, key: str, value: Any, *, now_fn=None) -> None:
    conn.execute(
        "INSERT INTO op_state(key,value,updated_at) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (str(key), None if value is None else str(value), _now(now_fn)))
    conn.commit()


def get_heartbeat(conn: sqlite3.Connection) -> float | None:
    raw = op_get(conn, "guardian.heartbeat.last")
    if raw is None:
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


def set_heartbeat(conn: sqlite3.Connection, *, now_fn=None) -> float:
    at = _now(now_fn)
    op_set(conn, "guardian.heartbeat.last", at, now_fn=now_fn)
    op_set(conn, "guardian.heartbeat.source", "guardian", now_fn=now_fn)
    return at


# ---------------- 零污染辅助（测试用，镜像 hardening_store）----------------

def product_dirs_snapshot(paths: tuple[str, ...] | None = None) -> dict[str, str | None]:
    """拍下生产目录哈希快照（默认 data/ 与 ~/.neuro-brain）。"""
    if paths is None:
        paths = (os.path.join(_ROOT, "data"), os.path.expanduser("~/.neuro-brain"))
    return {p: _dir_hash(p) for p in paths}


# 兼容设计文档中的拼写
prod_dirs_snapshot = product_dirs_snapshot


def _dir_hash(path: str) -> str | None:
    if not os.path.isdir(path):
        return None
    digest = hashlib.sha256()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            fp = os.path.join(root, name)
            rel = os.path.relpath(fp, path)
            digest.update(rel.encode("utf-8", "replace"))
            try:
                with open(fp, "rb") as fh:
                    for chunk in iter(lambda: fh.read(8192), b""):
                        digest.update(chunk)
            except OSError:
                digest.update(b"<unreadable>")
    return digest.hexdigest()


def assert_no_prod_pollution(before: dict[str, str | None],
                             *, paths: tuple[str, ...] | None = None) -> None:
    after = product_dirs_snapshot(paths)
    for path, h in before.items():
        if after.get(path) != h:
            raise AssertionError(f"生产目录被污染: {path} {h} -> {after.get(path)}")
