"""扩展调度配置（纯加法）：读取 config/extensions.yaml，默认全关。

任何读取/解析异常一律返回全关默认配置，保证"不打开时系统行为与现在完全一致"。
语义判断仍在 judge 层，本模块只读声明式开关与参数（确定性配置解析）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：扩展调度配置（纯加法）：读取 config/extensions.yaml，默认全关。 任何读取/解析异常一律返回全关默认配置，保证"不打开时系统行为与现在完全一致"。 语义判断仍在 judge 层，本模块只读声明式开关与参数（确定性配置解析）。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

_DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "extensions.yaml")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ExtensionRunnerConfig`。
# 目的：定义 `ExtensionRunnerConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `to_dict`。
    # 目的：实现 `to_dict` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def to_dict(self) -> dict:
        return asdict(self)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_config`。
# 目的：读取配置；文件缺失/格式错误 → 全关默认（不影响现有行为）。
# 输入：`config_path`（str | None），默认 `None`。
# 输出：返回类型声明为 `ExtensionRunnerConfig`。
# 副作用：函数体直接调用 `ExtensionRunnerConfig`、`open`、`yaml.safe_load`、`d.items`、`hasattr`、`getattr`、`isinstance`、`setattr` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
