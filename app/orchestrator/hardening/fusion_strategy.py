"""A4 · RRF 马太效应 —— 强化（融合后纯函数重排，默认恒等，设计 §4）。

纯加法：不碰 fusion.py/brain.py/config.py；处理 recall 返回值，重排发生在召回后、
token 预算裁剪前（由 hardened_runtime 代理调用）。默认 strategy='rrf' 恒等。

不伪造信号：缺 last_access 时新鲜度因子取 1.0（中性）；feedback_fn 全 0 时
feedback 策略恒等且 meta.used_real_signal=False，不伪造"准确性提升"。

零污染：纯函数、零 DB 写；now_fn 注入。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A4 · RRF 马太效应 —— 强化（融合后纯函数重排，默认恒等，设计 §4）。 纯加法：不碰 fusion.py/brain.py/config.py；处理 recall 返回值，重排发生在召回后、 token 预算裁剪前（由 hardened_runtime 代理调用）。默认 strategy='rrf' 恒等。 不伪造信号：缺 last_access 时新鲜度因子取 1.0（中性）；feedback_fn 全 0 时 feedback 策略恒等且 meta.used_
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import math
from dataclasses import dataclass

from .hardening_config import clock

STRATEGIES = ("rrf", "freshness", "longtail", "feedback")
_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FusionStrategyConfig`。
# 目的：定义 `FusionStrategyConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FusionStrategyConfig:
    strategy: str = "rrf"
    freshness_weight: float = 0.3
    longtail_weight: float = 0.2
    feedback_weight: float = 0.4
    half_life_days: float = 30.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `rerank`。
# 目的：返回 (new_results, meta)；保留 base_score，按新分稳定降序。
# 输入：`results`（list[dict]）、关键字参数 `cfg`（FusionStrategyConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `feedback_fn`，默认 `None`。
# 输出：返回类型声明为 `tuple[list[dict], dict]`。
# 副作用：函数体直接调用 `FusionStrategyConfig`、`dict`、`float`、`clock(now_fn)`、`clock`、`len`、`enumerate`、`r.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
