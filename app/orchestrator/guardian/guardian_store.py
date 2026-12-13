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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：守护存储单一入口（R1 设计 §3.9 / §3.2 / §3.3）。 3 张新表全部 `CREATE TABLE IF NOT EXISTS`，独立 DDL 常量，绝不并入 store.SCHEMA / hardening_store.HARDENING_SCHEMA。另幂等创建共享 op_state （与 hardening 同 schema，IF NOT EXISTS 对既有库为 no-op），使 Guardian 在仅注入一个空 conn 时也能独立写心跳/阈值覆盖。
# 主要实现逻辑：先加载依赖与符号，定义 22 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `create_tables`。
# 目的：幂等建齐 3 张守护表 + 共享 op_state；不触碰任何既有业务表。
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.executescript`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def create_tables(conn: sqlite3.Connection) -> None:
    """幂等建齐 3 张守护表 + 共享 op_state；不触碰任何既有业务表。"""
    conn.executescript(GUARDIAN_SCHEMA + _OP_STATE_DDL)
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_now`。
# 目的：封装内部步骤 `_now`，限制实现细节的可见范围
# 输入：`now_fn`。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `callable`、`float`、`now_fn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _now(now_fn) -> float:
    return float(now_fn()) if callable(now_fn) else 0.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_dumps`。
# 目的：封装内部步骤 `_dumps`，限制实现细节的可见范围
# 输入：`obj`。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str, sort_keys=True)


# ---------------- guard_call_log ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `log_call`。
# 目的：实现 `log_call` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`rec`（dict）、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `rec.get`、`float`、`_now`、`conn.execute`、`str`、`int`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `count_calls`。
# 目的：实现 `count_calls` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `int`、`conn.execute('SELECT COUNT(*) FROM guard_call_log').fetchone`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def count_calls(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM guard_call_log").fetchone()[0])


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prune_calls`。
# 目的：按最旧裁剪到 max_rows 行，返回删除数（容量上限防线）。
# 输入：`conn`（sqlite3.Connection）、`max_rows`（int）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `count_calls`、`conn.execute`、`int`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `find_incident`。
# 目的：实现 `find_incident` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`fingerprint`（str）、`states`（tuple[str, ...]），默认 `('open', 'ack')`。
# 输出：返回类型声明为 `dict | None`。
# 副作用：函数体直接调用 `','.join`、`conn.execute(f'SELECT id,kind,subtype,severity,tool,fingerprint,title,detail,first_at,last_at,occurrences,state,suppressed_until FROM guard_incident WHERE fingerprint=? AND state IN ({marks}) ORDER BY last_at DESC LIMIT 1', (str(fingerprint),) + tuple(states)).fetchone`、`conn.execute`、`str`、`tuple`、`_incident_dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_incident_dict`。
# 目的：封装内部步骤 `_incident_dict`，限制实现细节的可见范围
# 输入：`row`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _incident_dict(row) -> dict:
    return {
        "id": row[0], "kind": row[1], "subtype": row[2], "severity": row[3],
        "tool": row[4], "fingerprint": row[5], "title": row[6], "detail": row[7],
        "first_at": row[8], "last_at": row[9], "occurrences": row[10],
        "state": row[11], "suppressed_until": row[12],
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `upsert_incident`。
# 目的：同一 fingerprint 只要仍有 open/ack 事件就始终复用并累加，绝不因抑制窗口过期而新建重复事件。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `kind`（str）、关键字参数 `subtype`（str）、关键字参数 `severity`（str）、关键字参数 `tool`（str）、关键字参数 `fingerprint`（str）、关键字参数 `title`（str）、关键字参数 `detail`（dict | None），默认 `None`、关键字参数 `at`（float），默认 `0.0`、关键字参数 `suppress_window_s`（float），默认 `300.0`。
# 输出：返回类型声明为 `tuple[int, bool]`。
# 副作用：函数体直接调用 `find_incident`、`float`、`SEVERITY_RANK.get`、`conn.execute`、`_dumps`、`int`、`conn.commit`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def upsert_incident(conn: sqlite3.Connection, *, kind: str, subtype: str,
                    severity: str, tool: str, fingerprint: str, title: str,
                    detail: dict | None = None, at: float = 0.0,
                    suppress_window_s: float = 300.0) -> tuple[int, bool]:
    """复用同 fingerprint 的未关闭事件；仅在确实没有活动事件时新建。

    输入：数据库连接、事件分类、稳定指纹、当前时间与抑制窗口。
    输出：``(incident_id, is_new)``；``is_new=False`` 表示累加了既有事件。
    副作用：更新 ``guard_incident`` 并提交事务。
    关键实现：抑制窗口只控制下次提醒时间 ``suppressed_until``，不再决定是否新建。
    这样同一持续故障无论持续多久都只有一条活动事件，避免每 5 分钟重新开单。
    """
    existing = find_incident(conn, fingerprint)
    if existing is not None:
        new_rank = SEVERITY_RANK.get(severity, 0)
        old_rank = SEVERITY_RANK.get(existing["severity"], 0)
        new_sev = severity if new_rank > old_rank else existing["severity"]
        conn.execute(
            "UPDATE guard_incident SET occurrences=occurrences+1, last_at=?, "
            "severity=?, detail=?, title=?, state='open', suppressed_until=? "
            "WHERE id=?",
            (float(at), new_sev, _dumps(detail or {}), str(title),
             float(at) + float(suppress_window_s), int(existing["id"])))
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


# 定义说明：
# 注释版本：2026-12-13-v1
# 类型：函数 `resolve_incidents_by_fingerprint`。
# 目的：当持续条件已恢复时，按其稳定指纹关闭所有仍处于 open/ack 的事件。
# 输入：``conn`` 数据库连接、``fingerprint`` 稳定指纹、可选时间函数。
# 输出：返回实际改为 resolved 的行数。
# 副作用：更新 ``guard_incident.state`` 与 ``last_at`` 并提交事务。
# 关键实现：一次更新同指纹全部活动行，可顺带收口历史上因旧逻辑产生的重复事件。
# 优势：恢复动作使用数据库精确匹配，不依赖界面或人工逐条确认，也不会误关其他指纹事件。
def resolve_incidents_by_fingerprint(conn: sqlite3.Connection, fingerprint: str,
                                     *, now_fn=None) -> int:
    cur = conn.execute(
        "UPDATE guard_incident SET state='resolved', last_at=? "
        "WHERE fingerprint=? AND state IN ('open','ack')",
        (_now(now_fn), str(fingerprint)))
    conn.commit()
    return int(cur.rowcount or 0)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_incident_severity`。
# 目的：升级 incident severity（同 fp 窗口内 >=5 次 -> critical，§3.2）。
# 输入：`conn`（sqlite3.Connection）、`incident_id`（int）、`severity`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`int`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_incident_severity(conn: sqlite3.Connection, incident_id: int, severity: str) -> None:
    """升级 incident severity（同 fp 窗口内 >=5 次 -> critical，§3.2）。"""
    conn.execute("UPDATE guard_incident SET severity=? WHERE id=?",
                 (str(severity), int(incident_id)))
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `count_incidents`。
# 目的：实现 `count_incidents` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`state`（str | None），默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `int`、`conn.execute('SELECT COUNT(*) FROM guard_incident').fetchone`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM guard_incident WHERE state=?', (str(state),)).fetchone`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def count_incidents(conn: sqlite3.Connection, state: str | None = None) -> int:
    if state is None:
        return int(conn.execute("SELECT COUNT(*) FROM guard_incident").fetchone()[0])
    return int(conn.execute(
        "SELECT COUNT(*) FROM guard_incident WHERE state=?", (str(state),)).fetchone()[0])


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prune_incidents`。
# 目的：容量上限：先删最旧 resolved/suppressed，再删最旧 ack，绝不静默丢 open。
# 输入：`conn`（sqlite3.Connection）、`max_rows`（int）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `count_incidents`、`int`、`','.join`、`conn.execute(f'SELECT id FROM guard_incident WHERE state IN ({marks}) ORDER BY last_at ASC, id ASC LIMIT ?', tuple(state_group) + (int(need),)).fetchall`、`conn.execute`、`tuple`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_incidents`。
# 目的：实现 `list_incidents` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、关键字参数 `kind`（str），默认 `'all'`、关键字参数 `state`（str），默认 `'open'`、关键字参数 `severity_min`（str），默认 `'info'`、关键字参数 `limit`（int），默认 `20`、关键字参数 `since`（float | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `where.append`、`params.append`、`str`、`SEVERITY_RANK.get`、`','.join`、`range`、`len`、`params.extend` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_incident_state`。
# 目的：设置目标状态或配置值
# 输入：`conn`（sqlite3.Connection）、`incident_id`（int）、`state`（str）、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`_now`、`int`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_incident_state(conn: sqlite3.Connection, incident_id: int, state: str,
                       *, now_fn=None) -> bool:
    cur = conn.execute(
        "UPDATE guard_incident SET state=?, last_at=? WHERE id=?",
        (str(state), _now(now_fn), int(incident_id)))
    conn.commit()
    return (cur.rowcount or 0) > 0


# ---------------- guard_action_log ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `log_action`。
# 目的：实现 `log_action` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、关键字参数 `action`（str）、关键字参数 `target`（str），默认 `''`、关键字参数 `reason`（str），默认 `''`、关键字参数 `params`（dict | None），默认 `None`、关键字参数 `result`（dict | None），默认 `None`、关键字参数 `confirm`（bool），默认 `False`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`_dumps`、`int`、`bool`、`_now`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `op_get`。
# 目的：实现 `op_get` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`key`（str）、`default`（str | None），默认 `None`。
# 输出：返回类型声明为 `str | None`。
# 副作用：函数体直接调用 `conn.execute('SELECT value FROM op_state WHERE key=?', (str(key),)).fetchone`、`conn.execute`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def op_get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM op_state WHERE key=?", (str(key),)).fetchone()
    return row[0] if row else default


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `op_set`。
# 目的：实现 `op_set` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`key`（str）、`value`（Any）、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`_now`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def op_set(conn: sqlite3.Connection, key: str, value: Any, *, now_fn=None) -> None:
    conn.execute(
        "INSERT INTO op_state(key,value,updated_at) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (str(key), None if value is None else str(value), _now(now_fn)))
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `get_heartbeat`。
# 目的：获取并返回指定对象、配置或派生值
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `float | None`。
# 副作用：函数体直接调用 `op_get`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def get_heartbeat(conn: sqlite3.Connection) -> float | None:
    raw = op_get(conn, "guardian.heartbeat.last")
    if raw is None:
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_heartbeat`。
# 目的：设置目标状态或配置值
# 输入：`conn`（sqlite3.Connection）、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `_now`、`op_set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_heartbeat(conn: sqlite3.Connection, *, now_fn=None) -> float:
    at = _now(now_fn)
    op_set(conn, "guardian.heartbeat.last", at, now_fn=now_fn)
    op_set(conn, "guardian.heartbeat.source", "guardian", now_fn=now_fn)
    return at


# ---------------- 零污染辅助（测试用，镜像 hardening_store）----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `product_dirs_snapshot`。
# 目的：拍下生产目录哈希快照（默认 data/ 与 ~/.neuro-brain）。
# 输入：`paths`（tuple[str, ...] | None），默认 `None`。
# 输出：返回类型声明为 `dict[str, str | None]`。
# 副作用：函数体直接调用 `os.path.join`、`os.path.expanduser`、`_dir_hash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def product_dirs_snapshot(paths: tuple[str, ...] | None = None) -> dict[str, str | None]:
    """拍下生产目录哈希快照（默认 data/ 与 ~/.neuro-brain）。"""
    if paths is None:
        paths = (os.path.join(_ROOT, "data"), os.path.expanduser("~/.neuro-brain"))
    return {p: _dir_hash(p) for p in paths}


# 兼容设计文档中的拼写
prod_dirs_snapshot = product_dirs_snapshot


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_dir_hash`。
# 目的：封装内部步骤 `_dir_hash`，限制实现细节的可见范围
# 输入：`path`（str）。
# 输出：返回类型声明为 `str | None`。
# 副作用：函数体直接调用 `os.path.isdir`、`hashlib.sha256`、`os.walk`、`dirs.sort`、`sorted`、`os.path.join`、`os.path.relpath`、`digest.update` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `assert_no_prod_pollution`。
# 目的：校验不变量；条件不满足时抛出异常阻止错误状态继续传播
# 输入：`before`（dict[str, str | None]）、关键字参数 `paths`（tuple[str, ...] | None），默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `product_dirs_snapshot`、`before.items`、`after.get`、`AssertionError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def assert_no_prod_pollution(before: dict[str, str | None],
                             *, paths: tuple[str, ...] | None = None) -> None:
    after = product_dirs_snapshot(paths)
    for path, h in before.items():
        if after.get(path) != h:
            raise AssertionError(f"生产目录被污染: {path} {h} -> {after.get(path)}")
