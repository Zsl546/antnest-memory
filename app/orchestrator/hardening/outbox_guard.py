"""S5 · outbox 堆积 —— 根治（容量上限 + 老化淘汰 + 重放清理，设计 §5）。

纯加法：只用 conn.execute 与既有 outbox 表；不改 store.py DDL，不改
outbox_enqueue/due/done/fail 任何方法。`expired` 是数据级新增状态值
（停止重试但保留 payload 供对账），outbox_due 只认 pending → 自然不再重放。

诚实边界：expired 代表「放弃自动重试」非「已投递成功」，外部引擎恢复后需人工
reconcile 决定是否重投（缓解非根治）。物理删除仅 done/expired，pending 永不删。

零污染：conn / now_fn / drain_fn 注入。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S5 · outbox 堆积 —— 根治（容量上限 + 老化淘汰 + 重放清理，设计 §5）。 纯加法：只用 conn.execute 与既有 outbox 表；不改 store.py DDL，不改 outbox_enqueue/due/done/fail 任何方法。`expired` 是数据级新增状态值 （停止重试但保留 payload 供对账），outbox_due 只认 pending → 自然不再重放。 诚实边界：expired 代表「放弃自动重试」非「已投递成功」，
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .hardening_config import clock

_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `OutboxGuardConfig`。
# 目的：定义 `OutboxGuardConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class OutboxGuardConfig:
    max_pending: int = 10_000
    max_age_days: float = 30.0
    max_attempts: int = 12
    retain_done_days: float = 7.0
    prune_batch: int = 500


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `enforce`。
# 目的：1) 老化 2) 容量(FIFO 淘汰老 pending) 3) 清理(done/expired 有界批次)。 【全开关通电】dry_run=True 时只读预演：统计将发生的三类动作但不写任何行， 供 scheduler.tick 在保留保险栓的前提下真实消费 outbox_guard.enabled。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `cfg`（OutboxGuardConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `dry_run`（bool），默认 `False`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `OutboxGuardConfig`、`float`、`clock(now_fn)`、`clock`、`conn.execute("SELECT COUNT(*) FROM outbox WHERE status='pending' AND (created_at<? OR attempts>=?)", (age_cutoff, int(cfg.max_attempts))).fetchone`、`conn.execute`、`int`、`conn.execute("SELECT id FROM outbox WHERE status='pending' ORDER BY id").fetchall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def enforce(conn: sqlite3.Connection, *, cfg: OutboxGuardConfig | None = None,
            now_fn=None, dry_run: bool = False) -> dict:
    """1) 老化 2) 容量(FIFO 淘汰老 pending) 3) 清理(done/expired 有界批次)。

    【全开关通电】dry_run=True 时只读预演：统计将发生的三类动作但不写任何行，
    供 scheduler.tick 在保留保险栓的前提下真实消费 outbox_guard.enabled。
    """
    cfg = cfg or OutboxGuardConfig()
    now = float(clock(now_fn)())
    age_cutoff = now - float(cfg.max_age_days) * _DAY
    retain_cutoff = now - float(cfg.retain_done_days) * _DAY

    if dry_run:
        would_expire_age = conn.execute(
            "SELECT COUNT(*) FROM outbox WHERE status='pending' AND "
            "(created_at<? OR attempts>=?)",
            (age_cutoff, int(cfg.max_attempts))).fetchone()[0]
        pending_ids = [r[0] for r in conn.execute(
            "SELECT id FROM outbox WHERE status='pending' ORDER BY id").fetchall()]
        would_expire_cap = max(0, len(pending_ids) - int(cfg.max_pending))
        would_prune = conn.execute(
            "SELECT COUNT(*) FROM outbox WHERE id IN ("
            "SELECT id FROM outbox WHERE status IN ('done','expired') AND created_at<? "
            "ORDER BY id LIMIT ?)", (retain_cutoff, int(cfg.prune_batch))).fetchone()[0]
        return {"dry_run": True, "applied": False,
                "expired_by_age": would_expire_age, "expired_by_cap": would_expire_cap,
                "pruned": would_prune, "pending": len(pending_ids)}

    cur = conn.execute(
        "UPDATE outbox SET status='expired' WHERE status='pending' AND "
        "(created_at<? OR attempts>=?)",
        (age_cutoff, int(cfg.max_attempts)))
    expired_by_age = cur.rowcount

    # 容量：按 id 升序（老项优先）标 expired，超出 max_pending 的部分
    pending_ids = [r[0] for r in conn.execute(
        "SELECT id FROM outbox WHERE status='pending' ORDER BY id").fetchall()]
    overflow = max(0, len(pending_ids) - int(cfg.max_pending))
    if overflow:
        conn.executemany("UPDATE outbox SET status='expired' WHERE id=?",
                         [(i,) for i in pending_ids[:overflow]])
    expired_by_cap = overflow

    cur = conn.execute(
        "DELETE FROM outbox WHERE id IN ("
        "SELECT id FROM outbox WHERE status IN ('done','expired') AND created_at<? "
        "ORDER BY id LIMIT ?)", (retain_cutoff, int(cfg.prune_batch)))
    pruned = cur.rowcount
    conn.commit()
    pending = conn.execute(
        "SELECT COUNT(*) FROM outbox WHERE status='pending'").fetchone()[0]
    return {"expired_by_age": expired_by_age, "expired_by_cap": expired_by_cap,
            "pruned": pruned, "pending": pending}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `replay_and_cleanup`。
# 目的：先重放再治理，合成幂等单步，供守护循环/cron 调用。
# 输入：`brain`、关键字参数 `drain_fn`，默认 `None`、关键字参数 `cfg`（OutboxGuardConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `outbox.drain_once`、`drain_fn`、`enforce`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def replay_and_cleanup(brain, *, drain_fn=None, cfg: OutboxGuardConfig | None = None,
                       now_fn=None) -> dict:
    """先重放再治理，合成幂等单步，供守护循环/cron 调用。"""
    if drain_fn is None:
        from .. import outbox  # 延迟导入避免初始化期触碰生产库
        drain_fn = lambda b: outbox.drain_once(b)
    drain = drain_fn(brain)
    guard = enforce(brain.store.conn, cfg=cfg, now_fn=now_fn)
    return {"drain": drain, "guard": guard}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stats`。
# 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute('SELECT status, COUNT(*) c FROM outbox GROUP BY status').fetchall`、`conn.execute`、`d.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stats(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT status, COUNT(*) c FROM outbox GROUP BY status").fetchall()
    d = {r["status"]: r["c"] for r in rows}
    return {"by_status": d, "pending": d.get("pending", 0),
            "expired": d.get("expired", 0), "done": d.get("done", 0),
            "failed": d.get("failed", 0)}
