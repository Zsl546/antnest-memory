"""扩展调度配置（纯加法）：读取 config/extensions.yaml，默认全关。

任何读取/解析异常一律返回全关默认配置，保证"不打开时系统行为与现在完全一致"。
语义判断仍在 judge 层，本模块只读声明式开关与参数（确定性配置解析）。
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

_DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "extensions.yaml")


@dataclass
class ExtensionRunnerConfig:
    # 总开关 + 逐步开关：全部默认 false
    enable_extension: bool = False
    enable_collect: bool = False
    enable_clean: bool = False
    enable_gate_dedup: bool = False
    enable_stage: bool = False
    enable_lifecycle: bool = False
    enable_curation: bool = False
    enable_verify: bool = False
    # backend / judge 选择
    backend: str = "local"                # local | mcp
    judge: str = "none"                   # none | llm
    judge_model: str = "deepseek-chat"
    judge_base_url: str = "https://api.deepseek.com"
    judge_timeout: float = 10.0
    judge_max_tokens: int = 16
    judge_min_confidence: float = 0.6
    # 调度周期（秒）
    tick_interval_seconds: float = 3600.0
    # 流水线参数
    collect_seeds: list = field(default_factory=list)
    project: str = "default-project"
    staging_state: str = "staging"
    reviewer: str = "system_tick"
    db_path: str = ""
    verify_query: str = ""
    verify_targets_a: list = field(default_factory=list)
    verify_targets_b: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def load_config(config_path: str | None = None) -> ExtensionRunnerConfig:
    """读取配置；文件缺失/格式错误 → 全关默认（不影响现有行为）。"""
    cfg = ExtensionRunnerConfig()
    path = config_path or _DEFAULT_PATH
    try:
        import yaml
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        for key, value in d.items():
            if key == "version" or not hasattr(cfg, key):
                continue
            current = getattr(cfg, key)
            if isinstance(current, bool):
                setattr(cfg, key, str(value).strip().lower() in ("1", "true", "yes", "on"))
            elif isinstance(current, float):
                setattr(cfg, key, float(value))
            elif isinstance(current, int):
                setattr(cfg, key, int(value))
            elif isinstance(current, list):
                setattr(cfg, key, list(value or []))
            else:
                setattr(cfg, key, str(value))
    except Exception:
        return ExtensionRunnerConfig()
    return cfg
