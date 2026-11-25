"""环境大脑配置（批次6）：5 环境 + 1 总大脑，纯新增不改 config.py。

隔离设计（遵循设计文档 3.7 / 第六部分）：
  - 5 个环境大脑各有独立 DB 路径（物理隔离），通过 env 环境变量切换 NEURO_DB_PATH。
  - 总大脑 Cortex 不持有任何环境 DB 句柄，只处理内存态数据。
  - global 环境为只读广播源。

环境清单：chat（聊天）/ decision（决策）/ exec（执行）/ collect（信息收集）/ global（共享）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

ENVIRONMENTS = ("chat", "decision", "exec", "collect", "global")

# 与 config.DecayRouterWeights.route_map 的 10 类记忆类型逐项对齐。
# 【档0修复】原写法 set(ENVIRONMENTS) 存的是环境名而非记忆类型，
# 导致 claims('global','fact')=False；因 cycle_a 默认排除 global 而长期潜伏。
MEM_TYPES: frozenset[str] = frozenset({
    "fact", "experience", "decision", "entity", "temporal",
    "preference", "skill", "summary", "reference", "feedback",
})

# 环境画像：每类环境"认领"哪些记忆类型（用于循环A呈递与循环B提炼的相关性判断）
ENV_PROFILE: dict[str, set[str]] = {
    "chat":     {"fact", "preference", "feedback", "temporal", "summary"},
    "decision": {"decision", "entity", "fact", "summary"},
    "exec":     {"skill", "fact", "feedback", "entity"},
    "collect":  {"fact", "entity", "temporal", "reference", "summary"},
    "global":   set(MEM_TYPES),  # 只读广播源，认领全部记忆类型
}


@dataclass
class HubConfig:
    db_root: str = field(default_factory=lambda: os.getenv(
        "NEURO_HUB_DB_ROOT", os.path.expanduser("~/.neuro-brain/envs")))
    environments: tuple[str, ...] = ENVIRONMENTS

    def db_path_for(self, env: str) -> str:
        return os.path.join(self.db_root, f"{env}.db")

    def claims(self, env: str, mem_type: str) -> bool:
        """环境画像认领判断：该环境是否认领这类记忆。"""
        return mem_type in ENV_PROFILE.get(env, set())
