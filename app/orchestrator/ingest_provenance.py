"""用户资料入库·来源溯源（Q4）——独立表 ingest_provenance，纯加法模块。

设计依据：`02-design/用户资料入库功能-设计-R1修订.md` §3.4 / D5 / C4。

归属决策（R1 明确）：
  - 不放 store.py（不改既有 SCHEMA）；不并入 store_kb.KB_SCHEMA（其 kb_provenance
    语义为项目库 web 溯源，强制 content_sha256 + source_url、node_id 为项目节点，
    无法记通用记忆 mem_id）。
  - 与 store_kb.py 同范式但完全独立，零触碰既有文件；连接复用 brain.store.conn。
  - 不设 UNIQUE：append-only 审计链——同一原记忆被多次命中时保留多条，完整留痕。
  - 所有写函数接收显式 conn 与显式 at，不调用 time.time()，便于固定时钟复现。

零内容语义判断：本模块只做确定性 DDL / INSERT / SELECT（结构校验与格式转换），
不涉及对内容含义的理解、匹配、分类——那由脑主链 brain.remember 负责。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：用户资料入库·来源溯源（Q4）——独立表 ingest_provenance，纯加法模块。 设计依据：`02-design/用户资料入库功能-设计-R1修订.md` §3.4 / D5 / C4。 归属决策（R1 明确）： - 不放 store.py（不改既有 SCHEMA）；不并入 store_kb.KB_SCHEMA（其 kb_provenance 语义为项目库 web 溯源，强制 content_sha256 + source_url、node_id 为项目节点， 无法
# 主要实现逻辑：先加载依赖与符号，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import sqlite3
from typing import Any

# 独立 DDL 常量；与 store.SCHEMA、store_kb.KB_SCHEMA 三者互不合并。
INGEST_PROV_SCHEMA = """
CREATE TABLE IF NOT EXISTS ingest_provenance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id       INTEGER NOT NULL,             -- 对应 memories.id；duplicate 时为被合并的原记忆 id
    source       TEXT NOT NULL DEFAULT 'user', -- 来源：user（默认）/ 未来扩展
    project      TEXT NOT NULL DEFAULT '',      -- 归属 slug（标注用，不切库）
    kb_node_id   TEXT,                          -- 项目库落点 node_id（同步成功时填，否则 NULL）
    sync_status  TEXT NOT NULL DEFAULT 'skipped', -- stored|duplicate|deferred|failed|skipped
    at           REAL NOT NULL                  -- now_fn()，固定时钟可测
);
CREATE INDEX IF NOT EXISTS idx_ingest_prov_mem ON ingest_provenance(mem_id);
CREATE INDEX IF NOT EXISTS idx_ingest_prov_proj ON ingest_provenance(project);
"""

_TABLE = "ingest_provenance"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `create_tables`。
# 目的：幂等建表（IF NOT EXISTS），不触碰任何既有表结构。
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.executescript`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def create_tables(conn: sqlite3.Connection) -> None:
    """幂等建表（IF NOT EXISTS），不触碰任何既有表结构。"""
    conn.executescript(INGEST_PROV_SCHEMA)
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `write`。
# 目的：追加一条溯源记录，返回新行 id。at 由调用方注入，模块内不读时钟。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `mem_id`（int）、关键字参数 `source`（str）、关键字参数 `project`（str）、关键字参数 `kb_node_id`（str | None）、关键字参数 `sync_status`（str）、关键字参数 `at`（float）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`int`、`float`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def write(conn: sqlite3.Connection, *, mem_id: int, source: str, project: str,
          kb_node_id: str | None, sync_status: str, at: float) -> int:
    """追加一条溯源记录，返回新行 id。at 由调用方注入，模块内不读时钟。"""
    cur = conn.execute(
        """INSERT INTO ingest_provenance
           (mem_id, source, project, kb_node_id, sync_status, at)
           VALUES (?,?,?,?,?,?)""",
        (int(mem_id), source, project, kb_node_id, sync_status, float(at)))
    conn.commit()
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_rows`。
# 目的：封装内部步骤 `_rows`，限制实现细节的可见范围
# 输入：`conn`（sqlite3.Connection）、`where`（str）、`params`（tuple[Any, ...]）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `conn.execute`、`dict`、`cur.fetchall`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _rows(conn: sqlite3.Connection, where: str, params: tuple[Any, ...]) -> list[dict]:
    cur = conn.execute(
        f"SELECT id, mem_id, source, project, kb_node_id, sync_status, at "
        f"FROM {_TABLE} WHERE {where} ORDER BY id", params)
    return [dict(r) for r in cur.fetchall()]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_by_mem_id`。
# 目的：只读：按记忆 id 聚合审计（append-only，可能多条）。
# 输入：`conn`（sqlite3.Connection）、`mem_id`（int）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `_rows`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_by_mem_id(conn: sqlite3.Connection, mem_id: int) -> list[dict]:
    """只读：按记忆 id 聚合审计（append-only，可能多条）。"""
    return _rows(conn, "mem_id=?", (int(mem_id),))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_by_project`。
# 目的：只读：按归属 slug 查询审计链。
# 输入：`conn`（sqlite3.Connection）、`project`（str）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `_rows`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_by_project(conn: sqlite3.Connection, project: str) -> list[dict]:
    """只读：按归属 slug 查询审计链。"""
    return _rows(conn, "project=?", (str(project),))
