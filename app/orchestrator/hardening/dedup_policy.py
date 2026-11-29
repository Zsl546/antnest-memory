"""A3 · 去重阈值固化 —— 根治于补强路径（配置化 + 可选有界自适应，设计 §3）。

纯加法：不碰 config.py / dedup.py / brain.py。`effective_dedup_config()` 返回
**新的** DedupConfig，不改 base；adaptive_enabled=False 时逐字段等于 base
（默认阈值 0.6/5 不变，主路径行为逐字一致）。

自适应（可选、启发式、默认关）：仅消费 A1 反馈统计（反馈稀疏不触发），所有调整
clamp 到 [min,max]，cooldown 写 op_state 限频。无反馈时退化为静态配置值。

诚实边界：自适应非"被证明的最优阈值"，须长周期观察；静态覆盖属调参，须过回归。

零污染：conn / now_fn 注入；只写 op_state，不改 config.py 文件。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A3 · 去重阈值固化 —— 根治于补强路径（配置化 + 可选有界自适应，设计 §3）。 纯加法：不碰 config.py / dedup.py / brain.py。`effective_dedup_config()` 返回 **新的** DedupConfig，不改 base；adaptive_enabled=False 时逐字段等于 base （默认阈值 0.6/5 不变，主路径行为逐字一致）。 自适应（可选、启发式、默认关）：仅消费 A1 反馈统计（反馈稀疏不触发），
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

from dataclasses import dataclass

from ..config import DedupConfig
from . import hardening_store as hstore
from .hardening_config import clock, load_config

_COOLDOWN_KEY = "dedup.adaptive.last_at"
_STATE_JACCARD = "dedup.adaptive.jaccard"
_STATE_HAMMING = "dedup.adaptive.hamming"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DedupPolicyConfig`。
# 目的：定义 `DedupPolicyConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_policy`。
# 目的：从 HardeningConfig（缺省加载全局）构造策略配置。
# 输入：`cfg`，默认 `None`。
# 输出：返回类型声明为 `DedupPolicyConfig`。
# 副作用：函数体直接调用 `load_config`、`DedupPolicyConfig`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_policy(cfg=None) -> DedupPolicyConfig:
    """从 HardeningConfig（缺省加载全局）构造策略配置。"""
    hc = cfg if cfg is not None else load_config()
    d = hc.dedup
    return DedupPolicyConfig(
        jaccard_threshold=d.jaccard_threshold,
        hamming_threshold=d.hamming_threshold,
        adaptive_enabled=d.adaptive_enabled)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_clamp`。
# 目的：封装内部步骤 `_clamp`，限制实现细节的可见范围
# 输入：`v`、`lo`、`hi`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `max`、`min`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `effective_dedup_config`。
# 目的：返回新 DedupConfig（不改 base）；静态覆盖 + 可选反馈驱动有界自适应。
# 输入：`base`（DedupConfig）、`policy`（DedupPolicyConfig）、关键字参数 `feedback_stats`（dict | None），默认 `None`、关键字参数 `conn`，默认 `None`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `DedupConfig`。
# 副作用：函数体直接调用 `DedupConfig`、`hstore.op_get_float`、`_clamp`、`int`、`stats.get`、`clock`、`float`、`now_fn` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
