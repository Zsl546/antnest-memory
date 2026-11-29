"""A1 · 无反馈闭环 —— 强化（反馈采集 + 时间衰减聚合，设计 §1）。

纯加法：新表 mem_feedback 独立；record() 只 INSERT，summary()/list_by_mem() 只 SELECT；
不改 brain/store/fusion；不自动改写 memories.quality/importance（那会碰既有数据语义）。

不伪造语义判断：无反馈信号时 summary() 返回中性 score=0.0、计数全 0；非法 signal
拒绝（ValueError）不污染聚合；属产品进化方向，效果依赖 codex/人持续标注。

零污染：conn 注入，at 显式传入（模块内不调时钟）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A1 · 无反馈闭环 —— 强化（反馈采集 + 时间衰减聚合，设计 §1）。 纯加法：新表 mem_feedback 独立；record() 只 INSERT，summary()/list_by_mem() 只 SELECT； 不改 brain/store/fusion；不自动改写 memories.quality/importance（那会碰既有数据语义）。 不伪造语义判断：无反馈信号时 summary() 返回中性 score=0.0、计数全 0；非法 signal 拒绝
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import math
import sqlite3

from . import hardening_store as hstore

SIGNAL_WEIGHT = {"useful": 1.0, "accepted": 0.5,
                 "not_useful": -0.8, "harmful": -2.0}
_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `record`。
# 目的：写一条反馈；非法 signal 拒绝（ValueError），不污染聚合。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `mem_id`（int）、关键字参数 `signal`（str）、关键字参数 `source`（str），默认 `'codex'`、关键字参数 `weight`（float），默认 `1.0`、关键字参数 `at`（float）、关键字参数 `meta`（dict | None），默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `ValueError`、`sorted`、`hstore.create_tables`、`conn.execute`、`int`、`str`、`float`、`json.dumps` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def record(conn: sqlite3.Connection, *, mem_id: int, signal: str, source: str = "codex",
           weight: float = 1.0, at: float, meta: dict | None = None) -> int:
    """写一条反馈；非法 signal 拒绝（ValueError），不污染聚合。"""
    if signal not in SIGNAL_WEIGHT:
        raise ValueError(f"非法 signal: {signal!r}，合法={sorted(SIGNAL_WEIGHT)}")
    hstore.create_tables(conn)
    cur = conn.execute(
        "INSERT INTO mem_feedback(mem_id,signal,source,weight,at,meta) VALUES (?,?,?,?,?,?)",
        (int(mem_id), signal, str(source), float(weight), float(at),
         json.dumps(meta or {}, ensure_ascii=False, default=str)))
    conn.commit()
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `summary`。
# 目的：时间衰减加权分：Σ(signal_weight * exp(-λ*age_days) * weight)，clamp[-5,5]。
# 输入：`conn`（sqlite3.Connection）、`mem_id`（int）、关键字参数 `half_life_days`（float），默认 `30.0`、关键字参数 `now`（float）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `math.log`、`max`、`float`、`conn.execute('SELECT signal,weight,at FROM mem_feedback WHERE mem_id=?', (int(mem_id),)).fetchall`、`conn.execute`、`int`、`SIGNAL_WEIGHT.get`、`math.exp` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def summary(conn: sqlite3.Connection, mem_id: int, *, half_life_days: float = 30.0,
            now: float) -> dict:
    """时间衰减加权分：Σ(signal_weight * exp(-λ*age_days) * weight)，clamp[-5,5]。"""
    lam = math.log(2.0) / max(1e-9, float(half_life_days))
    rows = conn.execute(
        "SELECT signal,weight,at FROM mem_feedback WHERE mem_id=?", (int(mem_id),)).fetchall()
    score = 0.0
    n_useful = n_not_useful = n_harmful = n_accepted = 0
    last_at = None
    for r in rows:
        sig = r["signal"]
        base = SIGNAL_WEIGHT.get(sig, 0.0)
        age_days = max(0.0, (float(now) - float(r["at"])) / _DAY)
        score += base * math.exp(-lam * age_days) * float(r["weight"])
        if sig == "useful":
            n_useful += 1
        elif sig == "accepted":
            n_accepted += 1
        elif sig == "not_useful":
            n_not_useful += 1
        elif sig == "harmful":
            n_harmful += 1
        last_at = float(r["at"]) if last_at is None else max(last_at, float(r["at"]))
    return {"score": round(max(-5.0, min(5.0, score)), 6),
            "n_useful": n_useful, "n_not_useful": n_not_useful,
            "n_harmful": n_harmful, "n_accepted": n_accepted,
            "last_at": last_at}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `list_by_mem`。
# 目的：实现 `list_by_mem` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）、`mem_id`（int）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `conn.execute('SELECT id,mem_id,signal,source,weight,at,meta FROM mem_feedback WHERE mem_id=? ORDER BY id', (int(mem_id),)).fetchall`、`conn.execute`、`int`、`dict`、`json.loads`、`out.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def list_by_mem(conn: sqlite3.Connection, mem_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT id,mem_id,signal,source,weight,at,meta FROM mem_feedback "
        "WHERE mem_id=? ORDER BY id", (int(mem_id),)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["meta"] = json.loads(d["meta"])
        except (ValueError, TypeError):
            d["meta"] = {}
        out.append(d)
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stats`。
# 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute('SELECT signal, COUNT(*) c FROM mem_feedback GROUP BY signal').fetchall`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM mem_feedback').fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stats(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT signal, COUNT(*) c FROM mem_feedback GROUP BY signal").fetchall()
    return {"total": conn.execute("SELECT COUNT(*) FROM mem_feedback").fetchone()[0],
            "by_signal": {r["signal"]: r["c"] for r in rows}}
