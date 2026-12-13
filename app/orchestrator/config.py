"""统一配置：所有降噪阈值集中在此，便于审计与调参。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：统一配置：所有降噪阈值集中在此，便于审计与调参。
# 主要实现逻辑：先加载依赖与符号，定义 6 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `GateConfig`。
# 目的：写入门控：噪音第一道防线。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class GateConfig:
    """写入门控：噪音第一道防线。"""
    min_chars: int = 8                 # 过短视为噪音
    max_chars: int = 8000              # 过长截断进入外化层
    min_info_density: float = 0.18     # 信息密度下限（唯一字符/总字符）
    block_patterns: tuple = (          # 纯噪音正则（编译在 gate 内）
        r"^\s*https?://\S+\s*$",       # 裸链接
        r"^[\W_]+$",                   # 纯符号
        r"^(嗯+|哦+|好的+|收到+|ok+|test|测试|hello|hi)[\s!！。]*$",
        r"^\s*[\[{].*[\]}]\s*$",       # 纯 JSON/括号残留
    )
    stopword_ratio_max: float = 0.55   # 停用词占比上限


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DedupConfig`。
# 目的：语义去重：同一事实只保留一条，杜绝重复记忆污染。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DedupConfig:
    """语义去重：同一事实只保留一条，杜绝重复记忆污染。"""
    exact_hash: str = "sha256"
    simhash_bits: int = 64
    hamming_threshold: int = 5         # 汉明距离<=5 视为近似重复
    jaccard_threshold: float = 0.6     # token Jaccard>=0.6 视为近似重复（中文短句更稳健）
    simhash_token: str = "bigram"      # 中文 bigram 分词


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DecayConfig`。
# 目的：陈旧衰减：旧记忆自动降权/归档，防止污染当前检索。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`math.log`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DecayConfig:
    """陈旧衰减：旧记忆自动降权/归档，防止污染当前检索。"""
    half_life_days: float = 30.0       # 半衰期
    access_boost: float = 0.15         # 每次命中提升
    archive_below: float = 0.05        # 低于此权重归档
    lambda_: float = field(init=False)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__post_init__`。
    # 目的：封装内部步骤 `__post_init__`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `math.log`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __post_init__(self):
        import math
        self.lambda_ = math.log(2) / self.half_life_days


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FusionConfig`。
# 目的：检索融合：多源结果去重+重排，避免多工具结果互相打架。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FusionConfig:
    """检索融合：多源结果去重+重排，避免多工具结果互相打架。"""
    rrf_k: int = 60                    # RRF 常数
    score_threshold: float = 0.22      # 最终低分噪音门槛（相关性仍是第一优先级）
    min_relevance: float = 0.20        # 词项覆盖率最低门槛，低于此值不进入融合
    simhash_candidate: float = 0.86    # SimHash 仅作为近似改写的候选辅助信号
    external_min_relevance: float = 0.24  # 外部引擎文本必须与本查询存在主题重合
    token_budget: int = 1800           # 注入 Codex 的 token 预算
    max_results: int = 12


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DecayRouterWeights`。
# 目的：分层路由：不同记忆类型投向不同层，功能边界清晰、不重复写。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DecayRouterWeights:
    """分层路由：不同记忆类型投向不同层，功能边界清晰、不重复写。"""
    # 每类记忆允许写入的层（避免同一内容写满 5 个系统产生重叠噪音）
    route_map: dict = field(default_factory=lambda: {
        "fact":        ["hindsight", "lore"],
        "experience":  ["hindsight"],
        "decision":    ["hindsight", "lore_kb"],
        "entity":      ["lore"],
        "temporal":    ["lore"],
        "preference":  ["hindsight", "mos"],
        "skill":       ["mos", "hindsight"],
        "summary":     ["lore_kb"],
        "reference":   ["lore_kb"],
        "feedback":    ["hindsight"],
    })


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Config`。
# 目的：定义 `Config` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`os.getenv`、`os.path.expanduser`、`asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class Config:
    db_path: str = field(default_factory=lambda: os.getenv(
        "NEURO_DB_PATH",
        os.path.expanduser("~/.neuro-brain/memory.db")))
    vault_path: str = field(default_factory=lambda: os.getenv(
        "NEURO_VAULT_PATH",
        os.path.expanduser("~/.neuro-brain/obsidian-vault")))
    # 各引擎开关：无 Key 时全部 false，系统仍可本地运行（降级模式）
    enable_hindsight: bool = field(default_factory=lambda: os.getenv("NEURO_ENABLE_HINDSIGHT", "0") == "1")
    enable_lore: bool = field(default_factory=lambda: os.getenv("NEURO_ENABLE_LORE", "0") == "1")
    enable_mos: bool = field(default_factory=lambda: os.getenv("NEURO_ENABLE_MOS", "0") == "1")
    hindsight_url: str = field(default_factory=lambda: os.getenv("HINDSIGHT_URL", "http://localhost:8888"))
    lore_url: str = field(default_factory=lambda: os.getenv("LORE_API_URL", "http://localhost:8765"))
    lore_api_key: str = field(default_factory=lambda: os.getenv("LORE_API_KEY", ""))
    mos_url: str = field(default_factory=lambda: os.getenv("MOS_API_URL", "http://localhost:8001"))

    gate: GateConfig = field(default_factory=GateConfig)
    dedup: DedupConfig = field(default_factory=DedupConfig)
    decay: DecayConfig = field(default_factory=DecayConfig)
    fusion: FusionConfig = field(default_factory=FusionConfig)
    router: DecayRouterWeights = field(default_factory=DecayRouterWeights)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `degraded`。
    # 目的：是否处于本地降级模式（无任何外部引擎）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def degraded(self) -> bool:
        """是否处于本地降级模式（无任何外部引擎）。"""
        return not (self.enable_hindsight or self.enable_lore or self.enable_mos)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `to_dict`。
    # 目的：实现 `to_dict` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def to_dict(self):
        return asdict(self)
