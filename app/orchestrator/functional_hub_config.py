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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：功能脑影子层配置（纯加法，2026-11-25）。 设计红线（严格遵守，不改任何哈希锁定文件）： - 不修改 hub_config.py 的 ENVIRONMENTS / HubConfig / ENV_PROFILE。 现有 5 环境脑的 count==5 断言因此完全不受影响。 - FunctionalHubConfig 是 HubConfig 的子类，仅扩展 environments 与 claims， 供 Cortex(hub_cfg=...) 显式注入；不注入时系统
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FunctionalHubConfig`。
# 目的：HubConfig 的纯加法子类：默认仍是 5 环境 + 全部功能脑开关关闭。 enable_* 默认 False。只有显式打开且 load_config 读到开启时， environments 才扩展为「现有 5 + 已开启的在线功能脑」。 consolidate 永不进入 environments（仅离线）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `tuple`、`super().claims`、`super`、`self.db_path_for`、`bool`、`getattr`、`os.path.exists`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__post_init__`。
    # 目的：封装内部步骤 `__post_init__`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `tuple`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __post_init__(self) -> None:
        # 只在开关显式打开时追加，保持默认态逐字等价 HubConfig
        on = [e for e, flag in (
            ("working", self.enable_working),
            ("affect", self.enable_affect),
            ("metacog", self.enable_metacog),
        ) if flag]
        if on and self.environments == ENVIRONMENTS:
            self.environments = ENVIRONMENTS + tuple(on)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `claims`。
    # 目的：实现 `claims` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`env`（str）、`mem_type`（str）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `super().claims`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def claims(self, env: str, mem_type: str) -> bool:
        if env in FUNCTIONAL_PROFILE:
            return mem_type in FUNCTIONAL_PROFILE[env]
        return super().claims(env, mem_type)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `functional_status`。
    # 目的：可观测：四脑开关状态 + 库是否落盘 + 是否进呈递。只读，不建库。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.db_path_for`、`bool`、`getattr`、`os.path.exists`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_config`。
# 目的：读取 config/functional_hubs.yaml；文件缺失/解析异常 → 全关默认（与未安装一致）。 布尔值按 1/true/yes/on 判定；未知键忽略。任何异常一律安全降级为全关。
# 输入：`config_path`（str | None），默认 `None`。
# 输出：返回类型声明为 `FunctionalHubConfig`。
# 副作用：函数体直接调用 `FunctionalHubConfig`、`open`、`yaml.safe_load`、`isinstance`、`setattr`、`str(d[key]).strip().lower`、`str(d[key]).strip`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # YAML 的值在 dataclass 初始化之后写入，必须重算在线环境集合。
    cfg.__post_init__()
    return cfg
