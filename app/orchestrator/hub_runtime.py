"""【档0·通电】让总大脑 Cortex 进入 neuro_recall 主链路（纯加法、零退化、fail-safe）。

设计约束：
  - 主库是 source of truth，返回结构逐字保留；环境脑是主库的按画像投影，
    同一事实只写一处，因此呈递内容与主库重合时不重复注入。
  - 环境脑的**独占**内容（cycle_b COMMIT 产生）才以影子条目附加，
    字段结构与 brain.recall 的 external_* 条目完全一致。
  - 每轮循环 A 落一条 cortex_event_log 观测，使「通电」可从库里验证。
  - A4 融合重排统一在出口执行，feedback_fn 接真实 mem_feedback；
    无反馈信号时保持原字节结构，不注入 base_score。
  - 所有环节异常均 fail-safe 回退，绝不阻塞 Codex 召回。
"""
from __future__ import annotations

import hashlib
import json
import time

from .brain_hub import Cortex
from .config import FusionConfig
from .hub_config import HubConfig

_HUB = HubConfig()
_KIND_CYCLE_A = "cycle_a"


def _observe(brain, env: dict, query: str) -> None:
    """循环 A 可观测：WAL 事件 + 累计计数；异常静默，不影响召回。"""
    try:
        from .hardening import hardening_store as hstore
        with brain.store.locked() as conn:
            hstore.create_tables(conn)
            payload = {
                "query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest()[:16],
                "envs": env.get("envs", []),
                "presented": env.get("presented", 0),
                "verified": env.get("verified", 0),
                "fused_total": env.get("fused_total", 0),
                "output": len(env.get("output", [])),
                "errors": env.get("errors", []),
            }
            conn.execute(
                "INSERT INTO cortex_event_log(kind,payload,at,note) VALUES (?,?,?,?)",
                (_KIND_CYCLE_A,
                 json.dumps(payload, ensure_ascii=False, default=str),
                 time.time(), "poweron:cycle_a"))
            conn.commit()
            try:
                n = int(hstore.op_get(conn, "cortex.cycle_a.count", "0") or 0) + 1
            except (TypeError, ValueError):
                n = 1
            hstore.op_set(conn, "cortex.cycle_a.count", n,
                          now_fn=lambda: time.time())
    except Exception:
        pass


def merge_cortex(query: str, base_hits: list[dict], top_k=None,
                 *, brain=None) -> list[dict]:
    """主库召回 + 循环 A 呈递合并。保持 base_hits 元素结构，异常回退原结果。"""
    # 先取全量融合结果：环境脑含主库投影，若在融合出口就切片，
    # 独占记忆会被重复条目挤出前 12 名。去重后再统一裁到 max_results。
    env = Cortex(hub_cfg=_HUB).cycle_a(query, max_items=0)
    if brain is not None:
        _observe(brain, env, query)
    items = env.get("output") or []
    if not items or not isinstance(base_hits, list):
        return base_hits

    limit = top_k if isinstance(top_k, int) and not isinstance(top_k, bool) \
        and top_k > 0 else FusionConfig().max_results
    seen = {str(h.get("content", "")).strip()
            for h in base_hits if isinstance(h, dict)}
    extra: list[dict] = []
    for it in items:
        # 只注入环境脑自有记忆。环境库里主库投影的内容不是「新事实」，
        # 全量注入会绕过主库召回排序，并把真正的独占记忆挤出预算。
        if not it.get("exclusive"):
            continue
        content = str(it.get("content", "")).strip()
        if not content or content in seen:
            continue
        seen.add(content)
        extra.append({
            "id": None,
            "score": float(it.get("score", 0.0) or 0.0),
            "type": "external_env",
            "layers": ["environment"],
            "content": content,
        })
    if not extra:
        return base_hits
    merged = list(base_hits) + extra
    merged.sort(key=lambda r: float(r.get("score", 0.0) or 0.0), reverse=True)
    return merged[:limit]


def _feedback_fn(brain):
    """A4 feedback 策略的信号源：真实 mem_feedback 时间衰减聚合分。"""
    from .hardening.feedback import summary as fb_summary

    now = time.time()

    def fn(row: dict) -> float:
        mid = row.get("id")
        if not isinstance(mid, int) or isinstance(mid, bool):
            return 0.0
        try:
            with brain.store.locked() as conn:
                return float(fb_summary(conn, mid, half_life_days=30.0,
                                        now=now)["score"])
        except Exception:
            return 0.0

    return fn


def rerank_at_exit(brain, hits: list[dict]) -> list[dict]:
    """A4 重排移到融合出口（Cortex 合并之后、token 裁剪之前）。"""
    rerank = getattr(brain, "rerank", None)
    if not callable(rerank) or not isinstance(hits, list):
        return hits
    try:
        return rerank(hits, feedback_fn=_feedback_fn(brain))
    except Exception:
        return hits


def record_correction_feedback(brain, old_id: int) -> bool:
    """neuro_correct 旁路：显式纠正旧记忆 = 一条真实 not_useful 反馈。"""
    try:
        from .hardening import hardening_store as hstore
        from .hardening.feedback import record
        with brain.store.locked() as conn:
            hstore.create_tables(conn)
            record(conn, mem_id=int(old_id), signal="not_useful",
                   source="neuro_correct", at=time.time(),
                   meta={"reason": "旧记忆被显式纠正"})
        return True
    except Exception:
        return False
