"""检索融合与陈旧衰减：多源召回去重重排 + 旧记忆降权归档。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：检索融合与陈旧衰减：多源召回去重重排 + 旧记忆降权归档。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import math
import time
from collections import defaultdict

from .config import Config, DecayConfig, FusionConfig


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `temporal_weight`。
# 目的：时间衰减 × 访问加成。越旧、越少被访问的记忆权重越低。
# 输入：`row`（dict）、`decay`（DecayConfig）、`now`（float）。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `max`、`row.get`、`math.exp`、`math.log1p`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def temporal_weight(row: dict, decay: DecayConfig, now: float) -> float:
    """时间衰减 × 访问加成。越旧、越少被访问的记忆权重越低。"""
    age_days = max(0.0, (now - row["last_access"]) / 86400.0)
    base = row.get("importance", 1.0) * math.exp(-decay.lambda_ * age_days)
    boost = 1.0 + decay.access_boost * math.log1p(row.get("access_count", 0))
    return base * boost


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `rrf_fuse`。
# 目的：Reciprocal Rank Fusion：多引擎召回排名融合，不依赖各源分数尺度。
# 输入：`rankings`（dict[str, list[int]]）、`cfg`（FusionConfig）、`score_provider`，默认 `None`。
# 输出：返回类型声明为 `list[tuple[int, float]]`。
# 副作用：函数体直接调用 `defaultdict`、`rankings.items`、`enumerate`、`list`、`score_provider`、`sorted`、`fused.items`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
