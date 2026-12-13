"""永久记忆存储：SQLite + WAL，落盘即永久。所有工具共享同一份去重数据库。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：永久记忆存储：SQLite + WAL，落盘即永久。所有工具共享同一份去重数据库。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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

-- 类型重分类审计：只记录元数据迁移，不删除或改写记忆正文。
CREATE TABLE IF NOT EXISTS type_reclass_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    mem_id      INTEGER NOT NULL,
    old_type    TEXT NOT NULL,
    new_type    TEXT NOT NULL,
    confidence  REAL NOT NULL,
    classifier  TEXT NOT NULL,
    at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_type_reclass_mem ON type_reclass_log(mem_id, at);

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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `MemoryStore`。
# 目的：定义 `MemoryStore` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `os.makedirs`、`os.path.dirname`、`threading.RLock`、`sqlite3.connect`、`self.conn.execute`、`self.conn.executescript`、`self.conn.commit`、`self.locked` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class MemoryStore:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（Config）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `os.makedirs`、`os.path.dirname`、`threading.RLock`、`sqlite3.connect`、`self.conn.execute`、`self.conn.executescript`、`self.conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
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
            # trigram 是第二个派生索引，专门支持中文连续文本的包含检索。
            # 它仍以 memories 为外部内容源，不复制或改写业务数据。
            self.conn.executescript("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts_trigram
                USING fts5(content, content='memories', content_rowid='id', tokenize='trigram');
                CREATE TRIGGER IF NOT EXISTS memories_ai_tri AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts_trigram(rowid, content) VALUES (new.id, new.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_ad_tri AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts_trigram(memories_fts_trigram, rowid, content)
                    VALUES('delete', old.id, old.content);
                END;
                CREATE TRIGGER IF NOT EXISTS memories_au_tri AFTER UPDATE ON memories BEGIN
                    INSERT INTO memories_fts_trigram(memories_fts_trigram, rowid, content)
                    VALUES('delete', old.id, old.content);
                    INSERT INTO memories_fts_trigram(rowid, content) VALUES (new.id, new.content);
                END;
            """)
            # 旧库可能在 FTS 建立前已有记录；重建派生索引让全部历史记忆可检索。
            self.conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
            self.conn.execute(
                "INSERT INTO memories_fts_trigram(memories_fts_trigram) VALUES('rebuild')")
            self.conn.commit()
            self.has_fts = True
            self.has_fts_trigram = True
        except Exception:
            # trigram 不可用时不能连带关闭基础 FTS；逐项验证并重建。
            self.has_fts = self._rebuild_single_fts("memories_fts")
            self.has_fts_trigram = self._rebuild_single_fts("memories_fts_trigram")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_rebuild_single_fts`。
    # 目的：验证并重建单个派生 FTS 表。 语言与运行环境：Python 3.11 + SQLite FTS5。 输入：仅允许 memories_fts 或 memories_fts_trigram。 输出：该索引是否可用。 副作用：只重建 FTS 派生索引并提交，不触碰 memories 正表。 关键实现：表名来自固定白名单，不接受外部任意 SQL 标识符。
    # 输入：实例自身、`table`（str）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `self.conn.execute`、`self.conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _rebuild_single_fts(self, table: str) -> bool:
        """验证并重建单个派生 FTS 表。

        语言与运行环境：Python 3.11 + SQLite FTS5。
        输入：仅允许 memories_fts 或 memories_fts_trigram。
        输出：该索引是否可用。
        副作用：只重建 FTS 派生索引并提交，不触碰 memories 正表。
        关键实现：表名来自固定白名单，不接受外部任意 SQL 标识符。
        """
        if table not in {"memories_fts", "memories_fts_trigram"}:
            return False
        try:
            self.conn.execute(f"INSERT INTO {table}({table}) VALUES('rebuild')")
            self.conn.commit()
            return True
        except Exception:
            return False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `locked`。
    # 目的：[R2·V2] 所有 DB 访问的唯一入口；RLock 可重入，脑层临界区可嵌套调 store 方法。
    # 输入：实例自身。
    # 输出：通过生成器逐项产出结果。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @contextmanager
    def locked(self):
        """[R2·V2] 所有 DB 访问的唯一入口；RLock 可重入，脑层临界区可嵌套调 store 方法。"""
        with self._lock:
            yield self.conn

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `insert`。
    # 目的：实现 `insert` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `exact_hash`、关键字参数 `simhash`、关键字参数 `content`、关键字参数 `mem_type`、关键字参数 `layers`、关键字参数 `quality`、关键字参数 `importance`，默认 `1.0`、关键字参数 `meta`，默认 `None`。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `self.locked`、`time.time`、`conn.execute`、`str`、`json.dumps`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `insert_if_absent`。
    # 目的：[R2·V3] 原子插入：命中 exact_hash UNIQUE 返回 ('duplicate', 已存在id)，绝不抛 UNIQUE 异常。
    # 输入：实例自身、关键字参数 `exact_hash`、关键字参数 `simhash`、关键字参数 `content`、关键字参数 `mem_type`、关键字参数 `layers`、关键字参数 `quality`、关键字参数 `importance`，默认 `1.0`、关键字参数 `meta`，默认 `None`。
    # 输出：返回类型声明为 `tuple[str, int | None]`。
    # 副作用：函数体直接调用 `self.locked`、`time.time`、`conn.execute`、`str`、`json.dumps`、`conn.commit`、`conn.execute('SELECT id FROM memories WHERE exact_hash=?', (exact_hash,)).fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `exists`。
    # 目的：[R2·V7] 存在性校验（不限 status），供 correct() 前置校验复用。
    # 输入：实例自身、`mid`（int）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute('SELECT 1 FROM memories WHERE id=?', (mid,)).fetchone`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def exists(self, mid: int) -> bool:
        """[R2·V7] 存在性校验（不限 status），供 correct() 前置校验复用。"""
        with self.locked() as conn:
            return conn.execute("SELECT 1 FROM memories WHERE id=?", (mid,)).fetchone() is not None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `all_fingerprints`。
    # 目的：实现 `all_fingerprints` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`status`，默认 `'active'`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`int`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def all_fingerprints(self, status="active"):
        with self.locked() as conn:
            return [(r["id"], r["exact_hash"], int(r["simhash"]), r["content"])
                    for r in conn.execute(
                        "SELECT id, exact_hash, simhash, content FROM memories WHERE status=?", (status,))]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `get`。
    # 目的：获取并返回指定对象、配置或派生值
    # 输入：实例自身、`mid`（int）。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute('SELECT * FROM memories WHERE id=?', (mid,)).fetchone`、`conn.execute`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def get(self, mid: int):
        with self.locked() as conn:
            r = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
            return dict(r) if r else None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `supersede`。
    # 目的：新证据修正旧事实：标记 superseded，保留审计链，绝不物理删除。
    # 输入：实例自身、`old_id`（int）、`new_id`（int）、`reason`，默认 `''`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`time.time`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def supersede(self, old_id: int, new_id: int, reason=""):
        """新证据修正旧事实：标记 superseded，保留审计链，绝不物理删除。"""
        with self.locked() as conn:
            conn.execute("UPDATE memories SET status='superseded', superseded_by=? WHERE id=?",
                         (new_id, old_id))
            conn.execute("INSERT INTO supersede_log(old_id,new_id,reason,at) VALUES (?,?,?,?)",
                         (old_id, new_id, reason, time.time()))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `reclassify_type`。
    # 目的：更新活动记忆的类型并写独立审计记录。 语言与运行环境：Python 3.11 + SQLite。 输入：记忆 id、新类型、置信度和分类器标识。 输出：类型实际发生变化时为 True。 副作用：只更新 memories.mem_type 并插入 type_reclass_log； 不修改正文、时间、状态或其他业务字段。 关键实现：旧类型在同一条事务内读取并记
    # 输入：实例自身、`mid`（int）、`new_type`（str）、关键字参数 `confidence`（float），默认 `0.0`、关键字参数 `classifier`（str），默认 `'deterministic_rules'`。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `ValueError`、`self.locked`、`conn.execute("SELECT mem_type FROM memories WHERE id=? AND status='active'", (int(mid),)).fetchone`、`conn.execute`、`int`、`str`、`float`、`time.time` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def reclassify_type(self, mid: int, new_type: str, *,
                        confidence: float = 0.0,
                        classifier: str = "deterministic_rules") -> bool:
        """更新活动记忆的类型并写独立审计记录。

        语言与运行环境：Python 3.11 + SQLite。
        输入：记忆 id、新类型、置信度和分类器标识。
        输出：类型实际发生变化时为 True。
        副作用：只更新 memories.mem_type 并插入 type_reclass_log；
                不修改正文、时间、状态或其他业务字段。
        关键实现：旧类型在同一条事务内读取并记录，调用方回滚或异常时
                正文与类型不会出现半更新状态。
        """
        allowed = {"fact", "decision", "preference", "skill", "entity",
                   "temporal", "summary", "feedback"}
        if new_type not in allowed:
            raise ValueError(f"unsupported mem_type: {new_type}")
        with self.locked() as conn:
            row = conn.execute(
                "SELECT mem_type FROM memories WHERE id=? AND status='active'",
                (int(mid),)).fetchone()
            if row is None or str(row["mem_type"]) == new_type:
                return False
            old_type = str(row["mem_type"])
            conn.execute("UPDATE memories SET mem_type=? WHERE id=?",
                         (new_type, int(mid)))
            conn.execute(
                "INSERT INTO type_reclass_log(mem_id,old_type,new_type,"
                "confidence,classifier,at) VALUES (?,?,?,?,?,?)",
                (int(mid), old_type, new_type, float(confidence),
                 str(classifier), time.time()))
            conn.commit()
            return True

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `touch`。
    # 目的：实现 `touch` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`mid`（int）、`query`（str），默认 `''`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`time.time`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def touch(self, mid: int, query: str = ""):
        with self.locked() as conn:
            conn.execute("UPDATE memories SET last_access=?, access_count=access_count+1 WHERE id=?",
                         (time.time(), mid))
            conn.execute("INSERT INTO access_log(mem_id,query,at) VALUES (?,?,?)",
                         (mid, query, time.time()))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `archive`。
    # 目的：实现 `archive` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`mid`（int）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def archive(self, mid: int):
        with self.locked() as conn:
            conn.execute("UPDATE memories SET status='archived' WHERE id=?", (mid,))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `active_rows`。
    # 目的：实现 `active_rows` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`dict`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def active_rows(self):
        with self.locked() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM memories WHERE status='active'")]

    # ---- [批次3] 幽灵记忆过滤：只读返回已被否定的内容，供读回比对 ----
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `superseded_contents`。
    # 目的：实现 `superseded_contents` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `list[str]`。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def superseded_contents(self) -> list[str]:
        with self.locked() as conn:
            return [r["content"] for r in conn.execute(
                "SELECT content FROM memories WHERE status='superseded'")]

    # ---- [批次4] 日志保留窗口 + FTS 检索：纯新增 ----
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `fts_search`。
    # 目的：FTS5 全文检索命中 id；不可用时返回空（由调用方回退原路径）。
    # 输入：实例自身、`query`（str）、`limit`（int），默认 `20`。
    # 输出：返回类型声明为 `list[int]`。
    # 副作用：函数体直接调用 `getattr`、`self.locked`、`conn.execute('SELECT rowid FROM memories_fts WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?', (query, limit)).fetchall`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def fts_search(self, query: str, limit: int = 20,
                   *, table: str = "memories_fts") -> list[int]:
        """FTS5 全文检索命中 id；不可用时返回空（由调用方回退原路径）。

        ``table`` 只允许两个固定派生表名，避免外部输入进入 SQL 标识符。
        """
        available = (getattr(self, "has_fts", False) if table == "memories_fts"
                     else getattr(self, "has_fts_trigram", False))
        if not available or table not in {"memories_fts", "memories_fts_trigram"}:
            return []
        with self.locked() as conn:
            try:
                rows = conn.execute(
                    f"SELECT rowid FROM {table} WHERE {table} MATCH ? ORDER BY rank LIMIT ?",
                    (query, limit)).fetchall()
                return [r["rowid"] for r in rows]
            except Exception:
                return []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `fts_search_terms`。
    # 目的：把查询词安全拼成 FTS 的 OR 表达式并检索。 输入：已拆分的词项、返回上限和固定派生表名。 输出：按 FTS rank 排序的记忆 id。 副作用：只读派生索引。 关键实现：双引号转义后逐项作为短语，防止调用方文本被解释为 NEAR、列过滤或其他 FTS 运算符。
    # 输入：实例自身、`terms`（list[str]）、`limit`（int），默认 `20`、关键字参数 `table`（str），默认 `'memories_fts'`。
    # 输出：返回类型声明为 `list[int]`。
    # 副作用：函数体直接调用 `str(term).replace('"', '""').strip`、`str(term).replace`、`str`、`cleaned.append`、`self.fts_search`、`' OR '.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def fts_search_terms(self, terms: list[str], limit: int = 20,
                         *, table: str = "memories_fts") -> list[int]:
        """把查询词安全拼成 FTS 的 OR 表达式并检索。

        输入：已拆分的词项、返回上限和固定派生表名。
        输出：按 FTS rank 排序的记忆 id。
        副作用：只读派生索引。
        关键实现：双引号转义后逐项作为短语，防止调用方文本被解释为
        NEAR、列过滤或其他 FTS 运算符。
        """
        cleaned = []
        for term in terms:
            text = str(term).replace('"', '""').strip()
            if text:
                cleaned.append(f'"{text}"')
        if not cleaned:
            return []
        return self.fts_search(" OR ".join(cleaned[:32]), limit, table=table)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `prune_logs`。
    # 目的：清理超过保留期的 access_log，防止无限膨胀（supersede_log 是审计链，保留不删）。
    # 输入：实例自身、`keep_days`（float），默认 `90.0`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.locked`、`time.time`、`conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def prune_logs(self, keep_days: float = 90.0) -> dict:
        """清理超过保留期的 access_log，防止无限膨胀（supersede_log 是审计链，保留不删）。"""
        with self.locked() as conn:
            cutoff = time.time() - keep_days * 86400
            cur = conn.execute("DELETE FROM access_log WHERE at < ?", (cutoff,))
            conn.commit()
            return {"deleted_access_log": cur.rowcount, "keep_days": keep_days}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stats`。
    # 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute('SELECT status, COUNT(*) c FROM memories GROUP BY status').fetchall`、`conn.execute`、`conn.execute('SELECT mem_type, COUNT(*) c FROM memories GROUP BY mem_type').fetchall`、`conn.execute('SELECT COUNT(*) FROM memories').fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `outbox_enqueue`。
    # 目的：实现 `outbox_enqueue` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`layer`（str）、`payload`（dict）、`error`（str），默认 `''`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`json.dumps`、`time.time`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def outbox_enqueue(self, layer: str, payload: dict, error: str = ""):
        with self.locked() as conn:
            conn.execute(
                """INSERT INTO outbox(layer,payload,status,attempts,last_error,created_at,next_retry)
                   VALUES (?,?,'pending',0,?,?,?)""",
                (layer, json.dumps(payload, ensure_ascii=False), error[:200],
                 time.time(), time.time()))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `outbox_due`。
    # 目的：实现 `outbox_due` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`limit`（int），默认 `20`、`now`（float | None），默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`time.time`、`dict`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def outbox_due(self, limit: int = 20, now: float | None = None):
        with self.locked() as conn:
            now = now if now is not None else time.time()
            return [dict(r) for r in conn.execute(
                "SELECT * FROM outbox WHERE status='pending' AND next_retry<=? ORDER BY id LIMIT ?",
                (now, limit))]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `outbox_done`。
    # 目的：实现 `outbox_done` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`oid`（int）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def outbox_done(self, oid: int):
        with self.locked() as conn:
            conn.execute("UPDATE outbox SET status='done' WHERE id=?", (oid,))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `outbox_fail`。
    # 目的：实现 `outbox_fail` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`oid`（int）、`error`（str）、`backoff`（float）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute`、`time.time`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def outbox_fail(self, oid: int, error: str, backoff: float):
        with self.locked() as conn:
            conn.execute(
                """UPDATE outbox SET attempts=attempts+1, last_error=?, next_retry=? WHERE id=?""",
                (error[:200], time.time() + backoff, oid))
            conn.commit()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `outbox_stats`。
    # 目的：实现 `outbox_stats` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.locked`、`conn.execute('SELECT status, COUNT(*) c FROM outbox GROUP BY status').fetchall`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def outbox_stats(self):
        with self.locked() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) c FROM outbox GROUP BY status").fetchall()
            return {r["status"]: r["c"] for r in rows}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `close`。
    # 目的：释放资源并执行必要的收尾操作
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.locked`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def close(self):
        with self.locked() as conn:
            conn.close()
