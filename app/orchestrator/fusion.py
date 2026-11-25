"""检索融合与陈旧衰减：多源召回去重重排 + 旧记忆降权归档。"""
from __future__ import annotations

import math
import time
from collections import defaultdict

from .config import Config, DecayConfig, FusionConfig


def temporal_weight(row: dict, decay: DecayConfig, now: float) -> float:
    """时间衰减 × 访问加成。越旧、越少被访问的记忆权重越低。"""
    age_days = max(0.0, (now - row["last_access"]) / 86400.0)
    base = row.get("importance", 1.0) * math.exp(-decay.lambda_ * age_days)
    boost = 1.0 + decay.access_boost * math.log1p(row.get("access_count", 0))
    return base * boost


def rrf_fuse(rankings: dict[str, list[int]], cfg: FusionConfig,
             score_provider=None) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion：多引擎召回排名融合，不依赖各源分数尺度。"""
    fused: dict[int, float] = defaultdict(float)
    for _source, ids in rankings.items():
        for rank, mid in enumerate(ids, start=1):
            fused[mid] += 1.0 / (cfg.rrf_k + rank)
    # 叠加本地语义分与质量分（若提供）
    if score_provider:
        for mid in list(fused):
            local = score_provider(mid)
            fused[mid] = fused[mid] * 0.7 + local * 0.3
    return sorted(fused.items(), key=lambda x: x[1], reverse=True)
