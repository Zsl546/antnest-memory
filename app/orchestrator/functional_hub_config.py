"""功能脑影子层配置（纯加法，2026-11-25）。

设计红线（严格遵守，不改任何哈希锁定文件）：
  - 不修改 hub_config.py 的 ENVIRONMENTS / HubConfig / ENV_PROFILE。
    现有 5 环境脑的 count==5 断言因此完全不受影响。
  - FunctionalHubConfig 是 HubConfig 的子类，仅扩展 environments 与 claims，
    供 Cortex(hub_cfg=...) 显式注入；不注入时系统行为与现在逐字一致。
  - 四个功能脑开关键默认全关（False）。开关关闭时 enabled_environments()
    返回空元组，影子层零呈递、零 DB 句柄、零副作用。
  - 新库只写派生/自有内容，不复制主库 182 条事实；空起、integrity ok。

四脑职责：
  working    工作记忆（任务锚点，7 天过期，TTL 由主库生命周期机制管辖）
  affect     情绪显著性（A1 反馈分；mem_feedback 当前为 0，无信号留空）
  metacog    元认知（A5/A6 统计 + 真实 judge 审计）
  consolidate 离线巩固（仅离线，不进 fan-out；调度未定义前保持关闭）

用法：
    from orchestrator.functional_hub_config import FunctionalHubConfig, load_config
    cfg = load_config()                       # 默认全关
    cortex = Cortex(hub_cfg=cfg)              # 显式注入才生效
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .hub_config import ENVIRONMENTS, MEM_TYPES, HubConfig

# 四个功能脑的 env 标识（与 ~/.neuro-brain/envs/{env}.db 一一对应）
FUNCTIONAL_ENVS = ("working", "affect", "metacog", "consolidate")

# 离线巩固脑不进呈递（fan-out）
ONLINE_FUNCTIONAL_ENVS = ("working", "affect", "metacog")

# 功能脑画像：认领的记忆类型（决定 claims() 是否放行呈递）
FUNCTIONAL_PROFILE: dict[str, set[str]] = {
    "working":     {"fact", "temporal", "summary"},
    "affect":      {"feedback", "preference", "experience"},
    "metacog":     {"experience", "summary", "feedback"},
    "consolidate": set(MEM_TYPES),   # 离线，不进 fan-out；认领全部仅为完整性
}

_DEFAULT_CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "functional_hubs.yaml")


@dataclass
class FunctionalHubConfig(HubConfig):
    """HubConfig 的纯加法子类：默认仍是 5 环境 + 全部功能脑开关关闭。

    enable_* 默认 False。只有显式打开且 load_config 读到开启时，
    environments 才扩展为「现有 5 + 已开启的在线功能脑」。
    consolidate 永不进入 environments（仅离线）。
    """
    enable_working: bool = False
    enable_affect: bool = False
    enable_metacog: bool = False
    enable_consolidate: bool = False   # 仅记录意图；不进 environments/fan-out
    # db_root/environments 继承父类；environments 默认 ENVIRONMENTS（5）

    def __post_init__(self) -> None:
        # 只在开关显式打开时追加，保持默认态逐字等价 HubConfig
        on = [e for e, flag in (
            ("working", self.enable_working),
            ("affect", self.enable_affect),
            ("metacog", self.enable_metacog),
        ) if flag]
        if on and self.environments == ENVIRONMENTS:
            self.environments = ENVIRONMENTS + tuple(on)

    def claims(self, env: str, mem_type: str) -> bool:
        if env in FUNCTIONAL_PROFILE:
            return mem_type in FUNCTIONAL_PROFILE[env]
        return super().claims(env, mem_type)

    def functional_status(self) -> dict:
        """可观测：四脑开关状态 + 库是否落盘 + 是否进呈递。只读，不建库。"""
        out: dict = {}
        for env in FUNCTIONAL_ENVS:
            path = self.db_path_for(env)
            out[env] = {
                "enabled": bool(getattr(self, "enable_" + env, False)),
                "in_fanout": env in self.environments,
                "db_exists": os.path.exists(path),
            }
        return out


def load_config(config_path: str | None = None) -> FunctionalHubConfig:
    """读取 config/functional_hubs.yaml；文件缺失/解析异常 → 全关默认（与未安装一致）。

    布尔值按 1/true/yes/on 判定；未知键忽略。任何异常一律安全降级为全关。
    """
    cfg = FunctionalHubConfig()
    path = config_path or _DEFAULT_CONFIG
    try:
        import yaml
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        if not isinstance(d, dict):
            return cfg
        for key in ("enable_working", "enable_affect", "enable_metacog",
                    "enable_consolidate"):
            if key in d:
                setattr(cfg, key, str(d[key]).strip().lower() in ("1", "true", "yes", "on"))
        if "db_root" in d and d["db_root"]:
            cfg.db_root = str(d["db_root"])
    except Exception:
        return FunctionalHubConfig()
    return cfg
