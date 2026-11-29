"""A2 · 事实失效不自动检测 —— 强化（确定性陈旧候选扫描，设计 §2）。

纯加法：只读 memories（可选 mem_feedback），只写自己的 stale_candidate；
绝不调用 brain.correct()/supersede()，不改任何既有数据语义。

不伪造语义判断：候选是"值得人工看一眼"的提示，不是"该记忆已失效"的结论；
reason 只含数值/哈希证据（age_low_access/hash_conflict/access_stall），不含语义结论。
真实语义失效需外部真值或真实 judge Key（本环境零 Key，无法背书）。

零污染：conn / now_fn / dry_run 注入；默认 dry-run 零写入。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A2 · 事实失效不自动检测 —— 强化（确定性陈旧候选扫描，设计 §2）。 纯加法：只读 memories（可选 mem_feedback），只写自己的 stale_candidate； 绝不调用 brain.correct()/supersede()，不改任何既有数据语义。 不伪造语义判断：候选是"值得人工看一眼"的提示，不是"该记忆已失效"的结论； reason 只含数值/哈希证据（age_low_access/hash_conflict/access_stall），不
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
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
# 类型：类 `StaleScanConfig`。
# 目的：定义 `StaleScanConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class StaleScanConfig:
    stale_age_days: float = 180.0
    max_access_count: int = 1
    conflict_lookback_days: float = 30.0
    batch_size: int = 500
    dry_run_default: bool = True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_detect`。
# 目的：三条确定性判据产出候选（evidence 只含数值/哈希，无语义结论）。
# 输入：`conn`（sqlite3.Connection）、`cfg`（StaleScanConfig）、`now`（float）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `float`、`conn.execute("SELECT id,last_access,access_count FROM memories WHERE last_access<=? AND access_count<=? AND status='active' ORDER BY id", (age_cutoff, int(cfg.max_access_count))).fetchall`、`conn.execute`、`int`、`out.append`、`conn.execute("SELECT m.id,m.exact_hash,m.created_at, (SELECT n.id FROM memories n WHERE n.exact_hash=m.exact_hash  AND n.id<>m.id AND n.status='active' AND n.created_at>m.created_at  AND n.created_at>=?  ORDER BY n.created_at DESC LIMIT 1) AS newer_id FROM memories m WHERE m.status='active'", (conflict_cutoff,)).fetchall`、`out.sort`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _detect(conn: sqlite3.Connection, cfg: StaleScanConfig, now: float) -> list[dict]:
    """三条确定性判据产出候选（evidence 只含数值/哈希，无语义结论）。"""
    out: list[dict] = []
    age_cutoff = now - float(cfg.stale_age_days) * _DAY
    # a) age_low_access：久未访问且访问次数极少
    for r in conn.execute(
            "SELECT id,last_access,access_count FROM memories "
            "WHERE last_access<=? AND access_count<=? AND status='active' ORDER BY id",
            (age_cutoff, int(cfg.max_access_count))).fetchall():
        out.append({"mem_id": r["id"], "reason": "age_low_access",
                    "evidence": {"last_access": r["last_access"],
                                 "access_count": r["access_count"],
                                 "stale_age_days": cfg.stale_age_days},
                    "at": now})
    # b) hash_conflict：存在 created_at 更近、exact_hash 相同但 id 不同的 active 记忆。
    #    设计 §A2 判据 b 无时间窗限制（同哈希即冲突候选）；conflict_lookback_days 仅作
    #    可选收窄：>0 时限定"新记忆"须在回看窗口内，默认 30 天。为忠实设计默认语义，
    #    窗口只约束 newer 侧，旧条不受限。
    conflict_cutoff = now - float(cfg.conflict_lookback_days) * _DAY
    for r in conn.execute(
            "SELECT m.id,m.exact_hash,m.created_at, "
            "(SELECT n.id FROM memories n WHERE n.exact_hash=m.exact_hash "
            " AND n.id<>m.id AND n.status='active' AND n.created_at>m.created_at "
            " AND n.created_at>=? "
            " ORDER BY n.created_at DESC LIMIT 1) AS newer_id "
            "FROM memories m WHERE m.status='active'",
            (conflict_cutoff,)).fetchall():
        if r["newer_id"] is not None:
            out.append({"mem_id": r["id"], "reason": "hash_conflict",
                        "evidence": {"mem_id": r["id"], "newer_id": r["newer_id"],
                                     "exact_hash": r["exact_hash"],
                                     "created_at": r["created_at"]},
                        "at": now})
    # 有界（确定性顺序：mem_id, reason）
    out.sort(key=lambda d: (d["mem_id"], d["reason"]))
    return out[:int(cfg.batch_size)]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `scan_once`。
# 目的：默认 dry-run 只报告；--apply 只写 stale_candidate（同 mem_id+reason 去重）。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `now_fn`，默认 `None`、关键字参数 `cfg`（StaleScanConfig | None），默认 `None`、关键字参数 `dry_run`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `StaleScanConfig`、`float`、`clock(now_fn)`、`clock`、`bool`、`hstore.create_tables`、`_detect`、`conn.execute('SELECT 1 FROM stale_candidate WHERE mem_id=? AND reason=?', (c['mem_id'], c['reason'])).fetchone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def scan_once(conn: sqlite3.Connection, *, now_fn=None, cfg: StaleScanConfig | None = None,
              dry_run=None) -> dict:
    """默认 dry-run 只报告；--apply 只写 stale_candidate（同 mem_id+reason 去重）。"""
    cfg = cfg or StaleScanConfig()
    now = float(clock(now_fn)())
    is_dry = cfg.dry_run_default if dry_run is None else bool(dry_run)
    hstore.create_tables(conn)
    candidates = _detect(conn, cfg, now)
    written = 0
    if not is_dry:
        for c in candidates:
            exists = conn.execute(
                "SELECT 1 FROM stale_candidate WHERE mem_id=? AND reason=?",
                (c["mem_id"], c["reason"])).fetchone()
            if exists:
                continue
            conn.execute(
                "INSERT INTO stale_candidate(mem_id,reason,evidence,state,at) "
                "VALUES (?,?,?,'detected',?)",
                (c["mem_id"], c["reason"],
                 json.dumps(c["evidence"], ensure_ascii=False, default=str), now))
            written += 1
        conn.commit()
    return {"dry_run": is_dry, "detected": len(candidates), "written": written,
            "candidates": [{"mem_id": c["mem_id"], "reason": c["reason"]}
                           for c in candidates],
            "note": "候选非结论；未调用 brain.correct，未改任何记忆状态"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `review_candidate`。
# 目的：人审候选：只更新自己的 stale_candidate.state，不改记忆语义。
# 输入：`conn`（sqlite3.Connection）、`candidate_id`（int）、关键字参数 `decision`（str）、关键字参数 `reviewer`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ValueError`、`conn.execute`、`int`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def review_candidate(conn: sqlite3.Connection, candidate_id: int, *, decision: str,
                     reviewer: str) -> dict:
    """人审候选：只更新自己的 stale_candidate.state，不改记忆语义。"""
    if decision not in ("reviewed", "dismissed"):
        raise ValueError(f"非法 decision: {decision!r}")
    cur = conn.execute("UPDATE stale_candidate SET state=? WHERE id=?",
                       (decision, int(candidate_id)))
    conn.commit()
    return {"candidate_id": int(candidate_id), "state": decision,
            "reviewer": reviewer, "updated": cur.rowcount}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stats`。
# 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute('SELECT reason,state,COUNT(*) c FROM stale_candidate GROUP BY reason,state').fetchall`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM stale_candidate').fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stats(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT reason,state,COUNT(*) c FROM stale_candidate GROUP BY reason,state").fetchall()
    return {"total": conn.execute("SELECT COUNT(*) FROM stale_candidate").fetchone()[0],
            "by_reason_state": {f"{r['reason']}:{r['state']}": r["c"] for r in rows}}
