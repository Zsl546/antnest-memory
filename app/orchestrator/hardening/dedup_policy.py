"""A3 · 去重阈值固化 —— 根治于补强路径（配置化 + 可选有界自适应，设计 §3）。

纯加法：不碰 config.py / dedup.py / brain.py。`effective_dedup_config()` 返回
**新的** DedupConfig，不改 base；adaptive_enabled=False 时逐字段等于 base
（默认阈值 0.6/5 不变，主路径行为逐字一致）。

自适应（可选、启发式、默认关）：仅消费 A1 反馈统计（反馈稀疏不触发），所有调整
clamp 到 [min,max]，cooldown 写 op_state 限频。无反馈时退化为静态配置值。

诚实边界：自适应非"被证明的最优阈值"，须长周期观察；静态覆盖属调参，须过回归。

零污染：conn / now_fn 注入；只写 op_state，不改 config.py 文件。
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import DedupConfig
from . import hardening_store as hstore
from .hardening_config import clock, load_config

_COOLDOWN_KEY = "dedup.adaptive.last_at"
_STATE_JACCARD = "dedup.adaptive.jaccard"
_STATE_HAMMING = "dedup.adaptive.hamming"


@dataclass
class DedupPolicyConfig:
    jaccard_threshold: float = 0.6
    hamming_threshold: int = 5
    adaptive_enabled: bool = False
    adapt_step: float = 0.05
    jaccard_min: float = 0.45
    jaccard_max: float = 0.80
    hamming_min: int = 3
    hamming_max: int = 8
    adapt_cooldown_hours: float = 24.0


def load_policy(cfg=None) -> DedupPolicyConfig:
    """从 HardeningConfig（缺省加载全局）构造策略配置。"""
    hc = cfg if cfg is not None else load_config()
    d = hc.dedup
    return DedupPolicyConfig(
        jaccard_threshold=d.jaccard_threshold,
        hamming_threshold=d.hamming_threshold,
        adaptive_enabled=d.adaptive_enabled)


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def effective_dedup_config(base: DedupConfig, policy: DedupPolicyConfig,
                           *, feedback_stats: dict | None = None,
                           conn=None, now_fn=None) -> DedupConfig:
    """返回新 DedupConfig（不改 base）；静态覆盖 + 可选反馈驱动有界自适应。"""
    out = DedupConfig(
        exact_hash=base.exact_hash, simhash_bits=base.simhash_bits,
        hamming_threshold=policy.hamming_threshold,
        jaccard_threshold=policy.jaccard_threshold,
        simhash_token=base.simhash_token)
    if not policy.adaptive_enabled or conn is None:
        return out
    # 起点优先取上次自适应后的持久化值（保证 cooldown 内与跨次调用结果稳定），
    # 否则取本次静态覆盖值；二者都 clamp 到配置区间。
    prev_j = hstore.op_get_float(conn, _STATE_JACCARD)
    prev_h = hstore.op_get_float(conn, _STATE_HAMMING)
    j0 = _clamp(prev_j if prev_j is not None else out.jaccard_threshold,
                policy.jaccard_min, policy.jaccard_max)
    h0 = int(_clamp(prev_h if prev_h is not None else out.hamming_threshold,
                    policy.hamming_min, policy.hamming_max))
    if prev_j is not None:
        out.jaccard_threshold, out.hamming_threshold = j0, h0

    stats = feedback_stats or {}
    n_harmful = int(stats.get("n_harmful", 0)) + int(stats.get("n_not_useful", 0))
    n_useful = int(stats.get("n_useful", 0)) + int(stats.get("n_accepted", 0))
    now_fn = clock(now_fn)
    now = float(now_fn())
    last = hstore.op_get_float(conn, _COOLDOWN_KEY)
    in_cooldown = last is not None and (now - last) < float(policy.adapt_cooldown_hours) * 3600.0
    # 反馈稀疏不触发自适应（宁可不动）；cooldown 内也只调整一次（返回上次结果）
    if n_harmful + n_useful < 3 or in_cooldown:
        return out
    step = float(policy.adapt_step)
    if n_harmful > n_useful:
        # 噪音反馈多 → 收紧：提高 jaccard、降低 hamming（少误并）
        out.jaccard_threshold = _clamp(j0 + step,
                                       policy.jaccard_min, policy.jaccard_max)
        out.hamming_threshold = int(_clamp(h0 - 1,
                                           policy.hamming_min, policy.hamming_max))
    elif n_useful > n_harmful:
        # 被反馈为重复的多 → 放宽：降低 jaccard、提高 hamming（少漏并）
        out.jaccard_threshold = _clamp(j0 - step,
                                       policy.jaccard_min, policy.jaccard_max)
        out.hamming_threshold = int(_clamp(h0 + 1,
                                           policy.hamming_min, policy.hamming_max))
    hstore.op_set(conn, _STATE_JACCARD, out.jaccard_threshold, now_fn=now_fn)
    hstore.op_set(conn, _STATE_HAMMING, out.hamming_threshold, now_fn=now_fn)
    hstore.op_set(conn, _COOLDOWN_KEY, now, now_fn=now_fn)
    return out
