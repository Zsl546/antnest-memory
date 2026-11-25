"""A4 · RRF 马太效应 —— 强化（融合后纯函数重排，默认恒等，设计 §4）。

纯加法：不碰 fusion.py/brain.py/config.py；处理 recall 返回值，重排发生在召回后、
token 预算裁剪前（由 hardened_runtime 代理调用）。默认 strategy='rrf' 恒等。

不伪造信号：缺 last_access 时新鲜度因子取 1.0（中性）；feedback_fn 全 0 时
feedback 策略恒等且 meta.used_real_signal=False，不伪造"准确性提升"。

零污染：纯函数、零 DB 写；now_fn 注入。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .hardening_config import clock

STRATEGIES = ("rrf", "freshness", "longtail", "feedback")
_DAY = 86400.0


@dataclass
class FusionStrategyConfig:
    strategy: str = "rrf"
    freshness_weight: float = 0.3
    longtail_weight: float = 0.2
    feedback_weight: float = 0.4
    half_life_days: float = 30.0


def rerank(results: list[dict], *, cfg: FusionStrategyConfig | None = None,
           now_fn=None, feedback_fn=None) -> tuple[list[dict], dict]:
    """返回 (new_results, meta)；保留 base_score，按新分稳定降序。"""
    cfg = cfg or FusionStrategyConfig()
    strategy = cfg.strategy if cfg.strategy in STRATEGIES else "rrf"
    meta = {"strategy": strategy, "changed": False, "used_real_signal": False}
    if strategy == "rrf" or not results:
        return [dict(r) for r in results], meta

    now = float(clock(now_fn)())
    out = [dict(r) for r in results]
    n = len(out)
    orig_scores: dict[int, float] = {}
    for i, r in enumerate(out):
        base = float(r.get("score", 0.0))
        orig_scores[id(r)] = base
        r["base_score"] = base
        if strategy == "freshness":
            la = r.get("last_access")
            if isinstance(la, (int, float)):
                age = max(0.0, (now - float(la)) / _DAY)
                factor = 1.0 + float(cfg.freshness_weight) * math.exp(
                    -age / max(1e-9, float(cfg.half_life_days)))
                meta["used_real_signal"] = True
            else:
                factor = 1.0  # 影子条目/缺字段 → 中性，不误罚
            r["score"] = base * factor
        elif strategy == "longtail":
            # 越靠后（rank 越大）提振越强；纯结构信号，不算"真实语义信号"
            factor = 1.0 + float(cfg.longtail_weight) * (1.0 - i / max(1, n))
            r["score"] = base * factor
        elif strategy == "feedback":
            fb = 0.0
            if callable(feedback_fn):
                try:
                    fb = float(feedback_fn(r))
                except Exception:
                    fb = 0.0
            if abs(fb) > 1e-12:
                meta["used_real_signal"] = True
            r["score"] = base * (1.0 + float(cfg.feedback_weight) * fb)

    # 稳定排序：同分保原序（Python sorted 稳定，key 只取 score）
    order_before = [id(r) for r in out]
    out.sort(key=lambda r: float(r.get("score", 0.0)), reverse=True)
    order_changed = order_before != [id(r) for r in out]
    score_changed = any(
        abs(float(r.get("score", 0.0)) - orig_scores[id(r)]) > 1e-12 for r in out)
    meta["changed"] = bool(order_changed or score_changed)
    return out, meta
