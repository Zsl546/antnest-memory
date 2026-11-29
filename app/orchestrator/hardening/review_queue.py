"""A5 · judge 降级堆积 —— 根治（容量上限 + 老化淘汰 + 归档可恢复，设计 §5）。

纯加法：`ReviewQueueGuard` 由 SnapshotCortex（S1 新类）可选持有；未注入时
`_need_human` 行为与今天逐字一致。被淘汰条目完整写入 review_queue_archive
（非静默丢弃），可人工 restore。

零污染：conn / now_fn 注入；只写自己的归档表。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A5 · judge 降级堆积 —— 根治（容量上限 + 老化淘汰 + 归档可恢复，设计 §5）。 纯加法：`ReviewQueueGuard` 由 SnapshotCortex（S1 新类）可选持有；未注入时 `_need_human` 行为与今天逐字一致。被淘汰条目完整写入 review_queue_archive （非静默丢弃），可人工 restore。 零污染：conn / now_fn 注入；只写自己的归档表。
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ReviewQueueConfig`。
# 目的：定义 `ReviewQueueConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ReviewQueueConfig:
    max_pending: int = 5000
    max_age_days: float = 30.0
    archive_enabled: bool = True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ReviewQueueGuard`。
# 目的：定义 `ReviewQueueGuard` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `ReviewQueueConfig`、`clock`、`hstore.create_tables`、`self.conn.execute`、`json.dumps`、`float`、`self.now_fn`、`isinstance` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class ReviewQueueGuard:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`conn`（sqlite3.Connection）、`cfg`（ReviewQueueConfig | None），默认 `None`、`now_fn`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `ReviewQueueConfig`、`clock`、`hstore.create_tables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, conn: sqlite3.Connection, cfg: ReviewQueueConfig | None = None,
                 now_fn=None):
        self.conn = conn
        self.cfg = cfg or ReviewQueueConfig()
        self.now_fn = clock(now_fn)
        hstore.create_tables(conn)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_archive`。
    # 目的：封装内部步骤 `_archive`，限制实现细节的可见范围
    # 输入：实例自身、`entry`（dict）、`reason`（str）、`queue`（str）。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self.conn.execute`、`json.dumps`、`float`、`self.now_fn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _archive(self, entry: dict, reason: str, queue: str) -> None:
        self.conn.execute(
            "INSERT INTO review_queue_archive(queue,payload,eviction_reason,at) "
            "VALUES (?,?,?,?)",
            (queue, json.dumps(entry, ensure_ascii=False, default=str),
             reason, float(self.now_fn())))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `enforce`。
    # 目的：1) 老化 at<now-max_age_days → 归档(age)；2) 容量超限 → FIFO 最老归档(capacity)。
    # 输入：实例自身、`entries`（list[dict]）、关键字参数 `reason`（str），默认 `'enqueue'`。
    # 输出：返回类型声明为 `tuple[list[dict], dict]`。
    # 副作用：函数体直接调用 `float`、`self.now_fn`、`isinstance`、`e.get`、`archived_age.append`、`kept.append`、`max`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `restore`。
    # 目的：人工恢复入口：返回归档条目 payload（不自动回队，需调用方显式处理）。
    # 输入：实例自身、`archive_id`（int）。
    # 输出：返回类型声明为 `dict | None`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT payload,eviction_reason FROM review_queue_archive WHERE id=?', (int(archive_id),)).fetchone`、`self.conn.execute`、`int`、`json.loads`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stats`。
    # 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT COUNT(*) FROM review_queue_archive').fetchone`、`self.conn.execute`、`self.conn.execute('SELECT eviction_reason, COUNT(*) c FROM review_queue_archive GROUP BY eviction_reason').fetchall`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stats(self) -> dict:
        total = self.conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
        rows = self.conn.execute(
            "SELECT eviction_reason, COUNT(*) c FROM review_queue_archive GROUP BY eviction_reason"
        ).fetchall()
        return {"archived_total": total,
                "by_reason": {r["eviction_reason"]: r["c"] for r in rows},
                "max_pending": self.cfg.max_pending,
                "max_age_days": self.cfg.max_age_days}
