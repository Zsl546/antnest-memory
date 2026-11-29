"""强化存储单一入口（设计 §0.4 / §3 / S1/A1/A2/A5/A6/S6）。

7 张新表全部 `CREATE TABLE IF NOT EXISTS`，独立 DDL 常量，绝不并入
store.SCHEMA / store_kb.KB_SCHEMA / ingest_prov_prov_schema。

零污染纪律：
  - 只接受调用方注入的 conn；本模块不读 NEURO_DB_PATH、不写死任何路径、不调时钟。
  - `op_state` 统一存水位/游标/自适应审计；get/set 均可注入时钟。
  - `assert_no_prod_pollution()` 供测试断言生产目录哈希前后不变。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：强化存储单一入口（设计 §0.4 / §3 / S1/A1/A2/A5/A6/S6）。 7 张新表全部 `CREATE TABLE IF NOT EXISTS`，独立 DDL 常量，绝不并入 store.SCHEMA / store_kb.KB_SCHEMA / ingest_prov_prov_schema。 零污染纪律： - 只接受调用方注入的 conn；本模块不读 NEURO_DB_PATH、不写死任何路径、不调时钟。 - `op_state` 统一存水位/游标/自适应
# 主要实现逻辑：先加载依赖与符号，定义 8 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import os
import sqlite3
from typing import Any

HARDENING_SCHEMA = """
-- S1 WAL 事件日志
CREATE TABLE IF NOT EXISTS cortex_event_log (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    kind     TEXT NOT NULL,
    payload  TEXT NOT NULL,
    at       REAL NOT NULL,
    note     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_cortex_event_kind ON cortex_event_log(kind);

-- 基础设施：水位/游标/自适应审计
CREATE TABLE IF NOT EXISTS op_state (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at REAL NOT NULL
);

-- A1 反馈
CREATE TABLE IF NOT EXISTS mem_feedback (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id   INTEGER NOT NULL,
    signal   TEXT NOT NULL,
    source   TEXT NOT NULL DEFAULT 'codex',
    weight   REAL NOT NULL DEFAULT 1.0,
    at       REAL NOT NULL,
    meta     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_feedback_mem ON mem_feedback(mem_id);

-- A2 陈旧候选
CREATE TABLE IF NOT EXISTS stale_candidate (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id   INTEGER NOT NULL,
    reason   TEXT NOT NULL,
    evidence TEXT NOT NULL,
    state    TEXT NOT NULL DEFAULT 'detected',
    at       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stale_mem ON stale_candidate(mem_id);

-- A6 judge 判定审计
CREATE TABLE IF NOT EXISTS judge_audit_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    scope          TEXT NOT NULL,
    subject_id     TEXT NOT NULL,
    label          TEXT NOT NULL,
    confidence     REAL NOT NULL,
    reason         TEXT NOT NULL,
    model_id       TEXT NOT NULL,
    model_source   TEXT NOT NULL DEFAULT '',
    judge_present  INTEGER NOT NULL,
    at             REAL NOT NULL,
    meta           TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_judge_audit_subject ON judge_audit_log(subject_id);
CREATE INDEX IF NOT EXISTS idx_judge_audit_model ON judge_audit_log(model_id);

-- A5 人审队列归档
CREATE TABLE IF NOT EXISTS review_queue_archive (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    queue            TEXT NOT NULL DEFAULT 'need_human',
    payload          TEXT NOT NULL,
    eviction_reason  TEXT NOT NULL,
    at               REAL NOT NULL
);

-- S6 provenance GC 审计
CREATE TABLE IF NOT EXISTS provenance_gc_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    prov_id  INTEGER NOT NULL,
    mem_id   INTEGER NOT NULL,
    action   TEXT NOT NULL,
    at       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prov_gc_mem ON provenance_gc_log(mem_id);
"""

TABLES = (
    "cortex_event_log", "op_state", "mem_feedback", "stale_candidate",
    "judge_audit_log", "review_queue_archive", "provenance_gc_log",
)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `create_tables`。
# 目的：幂等建齐 7 张新表；不触碰任何既有表。
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.executescript`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def create_tables(conn: sqlite3.Connection) -> None:
    """幂等建齐 7 张新表；不触碰任何既有表。"""
    conn.executescript(HARDENING_SCHEMA)
    conn.commit()


# ---------------- op_state（水位/游标/自适应审计）----------------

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
# 类型：函数 `op_get_float`。
# 目的：实现 `op_get_float` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`key`（str）。
# 输出：返回类型声明为 `float | None`。
# 副作用：函数体直接调用 `op_get`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def op_get_float(conn: sqlite3.Connection, key: str) -> float | None:
    v = op_get(conn, key)
    if v is None:
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `op_set`。
# 目的：写水位；时钟由调用方注入（now_fn()），缺省退化到字段原值不自造时间。
# 输入：`conn`（sqlite3.Connection）、`key`（str）、`value`（Any）、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `callable`、`float`、`now_fn`、`conn.execute`、`str`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def op_set(conn: sqlite3.Connection, key: str, value: Any, *, now_fn=None) -> None:
    """写水位；时钟由调用方注入（now_fn()），缺省退化到字段原值不自造时间。"""
    now = float(now_fn()) if callable(now_fn) else 0.0
    conn.execute(
        "INSERT INTO op_state(key,value,updated_at) VALUES (?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (str(key), None if value is None else str(value), now))
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `op_delete`。
# 目的：实现 `op_delete` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`key`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def op_delete(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM op_state WHERE key=?", (str(key),))
    conn.commit()


# ---------------- 零污染辅助（测试用）----------------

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
# 类型：函数 `prod_dirs_snapshot`。
# 目的：拍下生产目录哈希快照。默认 data/ 与 ~/.neuro-brain。
# 输入：`paths`（tuple[str, ...] | None），默认 `None`。
# 输出：返回类型声明为 `dict[str, str | None]`。
# 副作用：函数体直接调用 `os.path.dirname`、`os.path.abspath`、`os.path.join`、`os.path.expanduser`、`_dir_hash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_dirs_snapshot(paths: tuple[str, ...] | None = None) -> dict[str, str | None]:
    """拍下生产目录哈希快照。默认 data/ 与 ~/.neuro-brain。"""
    if paths is None:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        paths = (os.path.join(root, "data"), os.path.expanduser("~/.neuro-brain"))
    return {p: _dir_hash(p) for p in paths}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `assert_no_prod_pollution`。
# 目的：断言生产目录哈希快照前后不变；变化即 AssertionError（含具体路径）。
# 输入：`before`（dict[str, str | None]）、关键字参数 `paths`（tuple[str, ...] | None），默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `prod_dirs_snapshot`、`before.items`、`after.get`、`AssertionError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def assert_no_prod_pollution(before: dict[str, str | None],
                             *, paths: tuple[str, ...] | None = None) -> None:
    """断言生产目录哈希快照前后不变；变化即 AssertionError（含具体路径）。"""
    after = prod_dirs_snapshot(paths)
    for path, h in before.items():
        if after.get(path) != h:
            raise AssertionError(f"生产目录被污染: {path} {h} -> {after.get(path)}")
