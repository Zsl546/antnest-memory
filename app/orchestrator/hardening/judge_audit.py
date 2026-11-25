"""A6 · 模型更换标准漂移 —— 强化（判定理由+置信度+模型标识持久化审计，设计 §6）。

纯加法：不碰 judge.py/output_bridge.py/mcp_server.py；wrap_judge 只包装注入的
judge 回调，返回值字节不变，不改任何裁决逻辑；新表独立。

不伪造语义判断：审计记录的是模型返回的判定元数据（经 judge._parse_verdict 解析），
不是对判定正确性的背书；无 judge 时诚实记 model_id='none'/judge_present=0；
model_id 由配置/调用方提供，不填记 'unknown'，不自动识别身份。

零污染：conn / now_fn 注入；subject_id 用正文稳定哈希 sha256(tail)[:16]。
"""
from __future__ import annotations

import hashlib
import sqlite3

from .. import judge as judge_mod
from . import hardening_store as hstore
from .hardening_config import clock


def _subject(tail: str) -> str:
    return hashlib.sha256(str(tail).encode("utf-8")).hexdigest()[:16]


def _write_audit(conn, *, scope, subject_id, label, confidence, reason,
                 model_id, model_source, judge_present, at, meta=None) -> int:
    hstore.create_tables(conn)
    import json
    cur = conn.execute(
        "INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
        "model_id,model_source,judge_present,at,meta) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (scope, subject_id, label, float(confidence), str(reason)[:500],
         str(model_id), str(model_source), int(judge_present), float(at),
         json.dumps(meta or {}, ensure_ascii=False, default=str)))
    conn.commit()
    return int(cur.lastrowid)


def wrap_judge(judge, *, conn: sqlite3.Connection, model_id: str,
               model_source: str = "injected", scope: str = "output",
               now_fn=None):
    """返回包装后的 judge(prefix, tail)->str：字节不变返回给调用方，旁路写审计。"""
    now_fn = clock(now_fn)
    mid = str(model_id) if model_id else "unknown"

    def wrapped(prefix: str, tail: str) -> str:
        at = float(now_fn())
        sid = _subject(tail)
        try:
            raw = judge(prefix, tail)  # 原返回值，字节不变
        except Exception as e:
            # 诚实记失败审计；异常仍向上传播（fail-safe，不吞错、不默认放行）
            _write_audit(conn, scope=scope, subject_id=sid, label="NEED_HUMAN",
                         confidence=0.0, reason=f"judge 异常: {type(e).__name__}: {str(e)[:200]}",
                         model_id=mid, model_source=model_source,
                         judge_present=1, at=at, meta={"exception": True})
            raise
        try:
            v = judge_mod._parse_verdict(raw)
            label, conf, reason = v.label, v.confidence, v.reason or "judge 裁决"
        except Exception:
            label, conf, reason = "NEED_HUMAN", 0.0, "judge 裁决（解析失败）"
        _write_audit(conn, scope=scope, subject_id=sid, label=label,
                     confidence=conf, reason=reason, model_id=mid,
                     model_source=model_source, judge_present=1, at=at)
        return raw  # 字节不变

    return wrapped


def audit_no_judge(conn: sqlite3.Connection, *, subject_id: str,
                   scope: str = "output", reason: str = "未配置 judge",
                   now_fn=None) -> int:
    """零 Key 时诚实记 model_id='none'/judge_present=0/label='NEED_HUMAN'。"""
    return _write_audit(conn, scope=scope, subject_id=str(subject_id),
                        label="NEED_HUMAN", confidence=0.0, reason=reason,
                        model_id="none", model_source="none", judge_present=0,
                        at=float(clock(now_fn)()))


def stats_by_model(conn: sqlite3.Connection, *, since: float | None = None) -> list[dict]:
    """按 model_id 聚合 label 分布与平均置信度 → 标准漂移可观测基线。"""
    where, params = ("", ())
    if since is not None:
        where, params = "WHERE at>=?", (float(since),)
    rows = conn.execute(
        f"SELECT model_id,label,COUNT(*) c,AVG(confidence) avg_conf,"
        f"SUM(judge_present) jp FROM judge_audit_log {where} "
        "GROUP BY model_id,label ORDER BY model_id,label", params).fetchall()
    by_model: dict[str, dict] = {}
    for r in rows:
        m = by_model.setdefault(r["model_id"], {"model_id": r["model_id"],
                                                "labels": {}, "avg_confidence": 0.0,
                                                "judge_present_sum": 0, "total": 0})
        m["labels"][r["label"]] = r["c"]
        m["judge_present_sum"] += r["jp"] or 0
        m["total"] += r["c"]
    for m in by_model.values():
        conf_rows = conn.execute(
            f"SELECT AVG(confidence) FROM judge_audit_log WHERE model_id=? {('AND at>=?' if since is not None else '')}",
            (m["model_id"],) + ((float(since),) if since is not None else ())).fetchone()
        m["avg_confidence"] = round(float(conf_rows[0] or 0.0), 4)
    return [by_model[k] for k in sorted(by_model)]
