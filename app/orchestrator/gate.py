"""写入质量门控：噪音第二道防线，拦下无价值内容进入长期记忆。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：写入质量门控：噪音第二道防线，拦下无价值内容进入长期记忆。
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import GateConfig

STOPWORDS = set("""
的 了 和 是 在 我 你 他 她 它 这 那 有 就 不 也 都 而 及 与 或 一个 一些 什么 怎么
the a an and or but is are was were be been to of in on at for with it this that
""".split())


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `GateResult`。
# 目的：定义 `GateResult` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class GateResult:
    passed: bool
    score: float
    reason: str


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `QualityGate`。
# 目的：定义 `QualityGate` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `re.compile`、`text.strip`、`len`、`GateResult`、`p.match`、`set`、`re.findall`、`t.lower` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class QualityGate:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（GateConfig）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `re.compile`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg: GateConfig):
        self.cfg = cfg
        self._patterns = [re.compile(p, re.I) for p in cfg.block_patterns]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `evaluate`。
    # 目的：实现 `evaluate` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`text`（str）。
    # 输出：返回类型声明为 `GateResult`。
    # 副作用：函数体直接调用 `text.strip`、`len`、`GateResult`、`p.match`、`set`、`re.findall`、`t.lower`、`sum` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def evaluate(self, text: str) -> GateResult:
        t = text.strip()
        n = len(t)
        if n < self.cfg.min_chars:
            return GateResult(False, 0.0, f"过短({n}<{self.cfg.min_chars})")
        for p in self._patterns:
            if p.match(t):
                return GateResult(False, 0.0, f"命中噪音模式 {p.pattern}")
        # 信息密度：唯一字符占比
        density = len(set(t)) / n
        if density < self.cfg.min_info_density:
            return GateResult(False, density, f"信息密度低({density:.2f})")
        # 停用词占比
        words = re.findall(r"[\u4e00-\u9fff]|[a-zA-Z]+", t.lower())
        if words:
            sw = sum(1 for w in words if w in STOPWORDS) / len(words)
            if sw > self.cfg.stopword_ratio_max:
                return GateResult(False, 1 - sw, f"停用词占比高({sw:.2f})")
        # 综合评分：密度 + 长度饱满度 + 结构信号（数字/标点）
        structure = min(1.0, (len(re.findall(r"\d", t)) + t.count("，") + t.count(",")) / max(1, n) * 5)
        score = min(1.0, 0.5 * density + 0.3 * min(1.0, n / 60) + 0.2 * structure)
        return GateResult(True, round(score, 4), "通过")
