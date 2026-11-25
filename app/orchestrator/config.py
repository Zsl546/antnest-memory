"""统一配置：所有降噪阈值集中在此，便于审计与调参。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict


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


@dataclass
class DedupConfig:
    """语义去重：同一事实只保留一条，杜绝重复记忆污染。"""
    exact_hash: str = "sha256"
    simhash_bits: int = 64
    hamming_threshold: int = 5         # 汉明距离<=5 视为近似重复
    jaccard_threshold: float = 0.6     # token Jaccard>=0.6 视为近似重复（中文短句更稳健）
    simhash_token: str = "bigram"      # 中文 bigram 分词


@dataclass
class DecayConfig:
    """陈旧衰减：旧记忆自动降权/归档，防止污染当前检索。"""
    half_life_days: float = 30.0       # 半衰期
    access_boost: float = 0.15         # 每次命中提升
    archive_below: float = 0.05        # 低于此权重归档
    lambda_: float = field(init=False)

    def __post_init__(self):
        import math
        self.lambda_ = math.log(2) / self.half_life_days


@dataclass
class FusionConfig:
    """检索融合：多源结果去重+重排，避免多工具结果互相打架。"""
    rrf_k: int = 60                    # RRF 常数
    score_threshold: float = 0.05      # 低分噪音召回过滤
    token_budget: int = 1800           # 注入 Codex 的 token 预算
    max_results: int = 12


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

    def degraded(self) -> bool:
        """是否处于本地降级模式（无任何外部引擎）。"""
        return not (self.enable_hindsight or self.enable_lore or self.enable_mos)

    def to_dict(self):
        return asdict(self)
