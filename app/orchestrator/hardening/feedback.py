"""A1 · 无反馈闭环 —— 强化（反馈采集 + 时间衰减聚合，设计 §1）。

纯加法：新表 mem_feedback 独立；record() 只 INSERT，summary()/list_by_mem() 只 SELECT；
不改 brain/store/fusion；不自动改写 memories.quality/importance（那会碰既有数据语义）。

不伪造语义判断：无反馈信号时 summary() 返回中性 score=0.0、计数全 0；非法 signal
拒绝（ValueError）不污染聚合；属产品进化方向，效果依赖 codex/人持续标注。

零污染：conn 注入，at 显式传入（模块内不调时钟）。
"""
from __future__ import annotations

import json
import math
import sqlite3

from . import hardening_store as hstore

SIGNAL_WEIGHT = {"useful": 1.0, "accepted": 0.5,
                 "not_useful": -0.8, "harmful": -2.0}
_DAY = 86400.0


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


def stats(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT signal, COUNT(*) c FROM mem_feedback GROUP BY signal").fetchall()
    return {"total": conn.execute("SELECT COUNT(*) FROM mem_feedback").fetchone()[0],
            "by_signal": {r["signal"]: r["c"] for r in rows}}
