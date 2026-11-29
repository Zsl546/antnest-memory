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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：项目级向量知识库 · 存储地基（纯加法）。 职责：4 张新表的 DDL + 读写辅助。全部 CREATE TABLE IF NOT EXISTS， 不改 store.py 的 SCHEMA 常量，不改 MemoryStore 现有任何方法；老库零迁移、 一条不丢。新表由独立函数 create_tables(conn) 创建，不调用即不存在。 表（依据设计 §4.4 / 落地清单 §3.1）： lifecycle_review TTL 审核状态（pending_review/d
# 主要实现逻辑：先加载依赖与符号，定义 17 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `create_tables`。
# 目的：独立建表；幂等。调用方显式调用才建，不调用对老库零影响。
# 输入：`conn`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.executescript`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def create_tables(conn) -> None:
    """独立建表；幂等。调用方显式调用才建，不调用对老库零影响。"""
    conn.executescript(KB_SCHEMA)
    conn.commit()


# ---------------- kb_staging ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_item`。
# 目的：暂存条目，幂等键 (project, content_hash)。重复返回既有 id（不覆盖原文）。 无来源不入库：source_url 为空/空白直接拒写；本地采集无 URL 时用明确占位 来源标识（如 local://...），禁止空串入库。
# 输入：`conn`、关键字参数 `project`（str）、关键字参数 `source_url`（str）、关键字参数 `content_hash`（str）、关键字参数 `clean_text`（str）、关键字参数 `state`（str），默认 `'staging'`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `str(source_url or '').strip`、`str`、`ValueError`、`time.time`、`conn.execute`、`conn.commit`、`conn.execute('SELECT id FROM kb_staging WHERE project=? AND content_hash=?', (project, content_hash)).fetchone`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_staging_state`。
# 目的：设置目标状态或配置值
# 输入：`conn`、`item_id`（int）、`state`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_staging_state(conn, item_id: int, state: str) -> None:
    conn.execute("UPDATE kb_staging SET state=? WHERE id=?", (state, item_id))
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `staging_by_hash`。
# 目的：实现 `staging_by_hash` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、`project`（str）、`content_hash`（str）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `conn.execute('SELECT * FROM kb_staging WHERE project=? AND content_hash=?', (project, content_hash)).fetchone`、`conn.execute`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def staging_by_hash(conn, project: str, content_hash: str):
    row = conn.execute(
        "SELECT * FROM kb_staging WHERE project=? AND content_hash=?",
        (project, content_hash)).fetchone()
    return dict(row) if row else None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_staging`。
# 目的：实现 `list_staging` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `project`（str | None），默认 `None`、关键字参数 `state`（str | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `params.append`、`dict`、`conn.execute(sql, params).fetchall`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_asdict`。
# 目的：封装内部步骤 `_asdict`，限制实现细节的可见范围
# 输入：`obj`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `isinstance`、`hasattr`、`asdict`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `write_provenance`。
# 目的：溯源绑定（确定性操作）：无来源不入库——缺 content_sha256 直接拒写。
# 输入：`conn`、关键字参数 `entry`、关键字参数 `source`、关键字参数 `project`（str）、关键字参数 `node_id`（str | None）、关键字参数 `verdict`（str | None）、关键字参数 `reviewer`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `_asdict`、`s.get`、`e.get`、`ValueError`、`str(source_url or '').strip`、`str`、`time.time`、`conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_provenance`。
# 目的：实现 `list_provenance` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `project`（str | None），默认 `None`、关键字参数 `entry_id`（str | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `params.append`、`dict`、`conn.execute(sql + ' ORDER BY id', params).fetchall`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_provenance(conn, *, project: str | None = None,
                    entry_id: str | None = None) -> list[dict]:
    sql, params = "SELECT * FROM kb_provenance WHERE 1=1", []
    if project is not None:
        sql += " AND project=?"; params.append(project)
    if entry_id is not None:
        sql += " AND entry_id=?"; params.append(entry_id)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", params).fetchall()]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `mark_provenance_stale`。
# 目的：库侧无删除 API：淘汰=标 stale（非物理删除）。
# 输入：`conn`、关键字参数 `entry_id`（str）、关键字参数 `reviewer`（str），默认 `'system'`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def mark_provenance_stale(conn, *, entry_id: str, reviewer: str = "system") -> int:
    """库侧无删除 API：淘汰=标 stale（非物理删除）。"""
    cur = conn.execute(
        "UPDATE kb_provenance SET node_state='stale' WHERE entry_id=?", (entry_id,))
    conn.commit()
    return cur.rowcount


# ---------------- lifecycle_review ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `upsert_lifecycle_review`。
# 目的：实现 `upsert_lifecycle_review` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `mem_id`（int）、关键字参数 `state`（str）、关键字参数 `verdict`（str | None），默认 `None`、关键字参数 `judge_conf`（float | None），默认 `None`、关键字参数 `reviewer`（str | None），默认 `None`、关键字参数 `last_access_at`（float | None），默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `time.time`、`conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `latest_lifecycle_review`。
# 目的：实现 `latest_lifecycle_review` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、`mem_id`（int）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `conn.execute('SELECT * FROM lifecycle_review WHERE mem_id=? ORDER BY id DESC LIMIT 1', (mem_id,)).fetchone`、`conn.execute`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def latest_lifecycle_review(conn, mem_id: int):
    row = conn.execute(
        "SELECT * FROM lifecycle_review WHERE mem_id=? ORDER BY id DESC LIMIT 1",
        (mem_id,)).fetchone()
    return dict(row) if row else None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_lifecycle_reviews`。
# 目的：实现 `list_lifecycle_reviews` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `state`（str | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `conn.execute('SELECT * FROM lifecycle_review ORDER BY id').fetchall`、`conn.execute`、`conn.execute('SELECT * FROM lifecycle_review WHERE state=? ORDER BY id', (state,)).fetchall`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_lifecycle_reviews(conn, *, state: str | None = None) -> list[dict]:
    if state is None:
        rows = conn.execute("SELECT * FROM lifecycle_review ORDER BY id").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM lifecycle_review WHERE state=? ORDER BY id", (state,)).fetchall()
    return [dict(r) for r in rows]


# ---------------- tombstone ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `write_tombstone`。
# 目的：写入目标结构或持久化载体
# 输入：`conn`、关键字参数 `mem_id`（int）、关键字参数 `action`（str）、关键字参数 `reason`（str），默认 `''`、关键字参数 `project_node_id`（str | None），默认 `None`、关键字参数 `reviewer`（str），默认 `'system'`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `ValueError`、`conn.execute`、`time.time`、`conn.commit`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_tombstones`。
# 目的：实现 `list_tombstones` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `mem_id`（int | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `conn.execute('SELECT * FROM tombstone ORDER BY id').fetchall`、`conn.execute`、`conn.execute('SELECT * FROM tombstone WHERE mem_id=? ORDER BY id', (mem_id,)).fetchall`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_tombstones(conn, *, mem_id: int | None = None) -> list[dict]:
    if mem_id is None:
        rows = conn.execute("SELECT * FROM tombstone ORDER BY id").fetchall()
    else:
        rows = conn.execute("SELECT * FROM tombstone WHERE mem_id=? ORDER BY id", (mem_id,)).fetchall()
    return [dict(r) for r in rows]


# ---------------- status 变更（仅改 memories 的 TEXT 列取值，不改表结构）----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_memory_status`。
# 目的：status ∈ active/compressed/deleted（+ 现有 superseded/archived）。
# 输入：`conn`、`mem_id`（int）、`status`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `ValueError`、`conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_memory_status(conn, mem_id: int, status: str) -> None:
    """status ∈ active/compressed/deleted（+ 现有 superseded/archived）。"""
    if status not in ("active", "compressed", "deleted", "superseded", "archived"):
        raise ValueError(f"未知 status: {status}")
    conn.execute("UPDATE memories SET status=? WHERE id=?", (status, mem_id))
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `get_memory`。
# 目的：获取并返回指定对象、配置或派生值
# 输入：`conn`、`mem_id`（int）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `conn.execute('SELECT * FROM memories WHERE id=?', (mem_id,)).fetchone`、`conn.execute`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def get_memory(conn, mem_id: int):
    row = conn.execute("SELECT * FROM memories WHERE id=?", (mem_id,)).fetchone()
    return dict(row) if row else None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `kb_stats`。
# 目的：只读统计，供 verify_extensions 使用。
# 输入：`conn`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def kb_stats(conn) -> dict:
    """只读统计，供 verify_extensions 使用。"""
    out = {}
    for table in ("lifecycle_review", "kb_staging", "kb_provenance", "tombstone"):
        try:
            out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except Exception:
            out[table] = -1  # 表未创建
    return out
