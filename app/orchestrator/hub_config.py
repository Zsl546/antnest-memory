"""环境大脑配置（批次6）：5 环境 + 1 总大脑，纯新增不改 config.py。

隔离设计（遵循设计文档 3.7 / 第六部分）：
  - 5 个环境大脑各有独立 DB 路径（物理隔离），通过 env 环境变量切换 NEURO_DB_PATH。
  - 总大脑 Cortex 不持有任何环境 DB 句柄，只处理内存态数据。
  - global 环境为只读广播源。

环境清单：chat（聊天）/ decision（决策）/ exec（执行）/ collect（信息收集）/ global（共享）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：环境大脑配置（批次6）：5 环境 + 1 总大脑，纯新增不改 config.py。 隔离设计（遵循设计文档 3.7 / 第六部分）： - 5 个环境大脑各有独立 DB 路径（物理隔离），通过 env 环境变量切换 NEURO_DB_PATH。 - 总大脑 Cortex 不持有任何环境 DB 句柄，只处理内存态数据。 - global 环境为只读广播源。 环境清单：chat（聊天）/ decision（决策）/ exec（执行）/ collect（信息收集）/ global（共
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `HubConfig`。
# 目的：定义 `HubConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`os.getenv`、`os.path.expanduser`、`os.path.join`、`ENV_PROFILE.get`、`set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class HubConfig:
    db_root: str = field(default_factory=lambda: os.getenv(
        "NEURO_HUB_DB_ROOT", os.path.expanduser("~/.neuro-brain/envs")))
    environments: tuple[str, ...] = ENVIRONMENTS

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `db_path_for`。
    # 目的：实现 `db_path_for` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`env`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def db_path_for(self, env: str) -> str:
        return os.path.join(self.db_root, f"{env}.db")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `claims`。
    # 目的：环境画像认领判断：该环境是否认领这类记忆。
    # 输入：实例自身、`env`（str）、`mem_type`（str）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `ENV_PROFILE.get`、`set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def claims(self, env: str, mem_type: str) -> bool:
        """环境画像认领判断：该环境是否认领这类记忆。"""
        return mem_type in ENV_PROFILE.get(env, set())
