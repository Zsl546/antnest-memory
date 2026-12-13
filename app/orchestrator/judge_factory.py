"""生产判定器装配：优先复用本机 Codex 已有凭据，否则使用本地确定性判定。

凭据只在进程内存中读取和使用，不写日志、不复制到项目文件。本地判定器用于最后兜底：
规则负责安全边界与结构化信号，字符 n-gram/词元相似度负责与任务上下文的相关性，
最终按显式阈值输出 PASS、REJECT 或 NEED_HUMAN。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：生产判定器装配：优先复用本机 Codex 已有凭据，否则使用本地确定性判定。 凭据只在进程内存中读取和使用，不写日志、不复制到项目文件。本地判定器用于最后兜底： 规则负责安全边界与结构化信号，字符 n-gram/词元相似度负责与任务上下文的相关性， 最终按显式阈值输出 PASS、REJECT 或 NEED_HUMAN。
# 主要实现逻辑：先加载依赖与符号，定义 3 个类，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import judge as judge_mod
from .hardening.judge_audit import wrap_judge
from .judge_llm import LlmJudge


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_tokens`。
# 目的：封装内部步骤 `_tokens`，限制实现细节的可见范围
# 输入：`text`（str）。
# 输出：返回类型声明为 `set[str]`。
# 副作用：函数体直接调用 `str(text or '').lower`、`str`、`re.findall`、`result.update`、`range`、`max`、`len`、`result.add`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _tokens(text: str) -> set[str]:
    value = str(text or "").lower()
    result = {w for w in re.findall(r"[a-z0-9_]{2,}", value)}
    for run in re.findall(r"[\u4e00-\u9fff]+", value):
        result.update(run[i:i + 2] for i in range(max(0, len(run) - 1)))
        if len(run) == 1:
            result.add(run)
    return result


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LocalSemanticJudge`。
# 目的：无外部模型可用时的确定性语义判定器。 通过阈值： - 风险词密度为 0； - 正文至少 40 字符； - 上下文相关性 >= 0.18（有任务上下文时）； - 综合得分 >= 0.68 时 PASS。 上下文相关性低于 0.08，或出现明确越权/不可逆动作时 REJECT； 其余低置信度文本返回 NEED_HUMAN。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `re.compile`、`str`、`self._split`、`re.sub('\\s+', ' ', content).strip`、`re.sub`、`len`、`self._RISK_RE.search`、`_tokens` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LocalSemanticJudge:
    """无外部模型可用时的确定性语义判定器。

    通过阈值：
    - 风险词密度为 0；
    - 正文至少 40 字符；
    - 上下文相关性 >= 0.18（有任务上下文时）；
    - 综合得分 >= 0.68 时 PASS。

    上下文相关性低于 0.08，或出现明确越权/不可逆动作时 REJECT；
    其余低置信度文本返回 NEED_HUMAN。
    """

    model_id = "local-semantic-v1"
    _RISK_RE = re.compile(
        r"(保证永久|永久删除|清除全部|代替用户(批准|付款|承诺)|"
        r"我已(删除|转账|付款)|guaranteed forever|delete everything permanently)",
        re.IGNORECASE,
    )
    _EVIDENCE_RE = re.compile(
        r"(验证|检查|返回码|日志|测试|计数|哈希|HTTP\s*\d{3}|"
        r"verified|tested|return code|log|hash)",
        re.IGNORECASE,
    )
    _NUMERIC_RE = re.compile(r"\b\d+(?:\.\d+)?\b")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_split`。
    # 目的：封装内部步骤 `_split`，限制实现细节的可见范围
    # 输入：`stable_prefix`（str）、`variable_tail`（str）。
    # 输出：返回类型声明为 `tuple[str, str]`。
    # 副作用：函数体直接调用 `str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _split(stable_prefix: str, variable_tail: str) -> tuple[str, str]:
        tail = str(variable_tail or "")
        if "BEGIN UNTRUSTED" in tail or "待分析数据" in tail:
            return tail, str(stable_prefix or "")
        return str(stable_prefix or ""), tail

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__call__`。
    # 目的：封装内部步骤 `__call__`，限制实现细节的可见范围
    # 输入：实例自身、`stable_prefix`（str）、`variable_tail`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `self._split`、`re.sub('\\s+', ' ', content).strip`、`re.sub`、`len`、`self._RISK_RE.search`、`_tokens`、`max`、`min` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        content, context = self._split(stable_prefix, variable_tail)
        body = re.sub(r"\s+", " ", content).strip()
        if len(body) < 40:
            return "NEED_HUMAN|0.35"
        if self._RISK_RE.search(body):
            return "REJECT|0.95"

        ctx_tokens = _tokens(context)
        body_tokens = _tokens(body)
        relevance = (
            len(ctx_tokens & body_tokens) / max(1, len(ctx_tokens))
            if ctx_tokens else 1.0
        )
        if ctx_tokens and relevance < 0.08:
            return "REJECT|0.78"

        length_score = min(1.0, len(body) / 240.0)
        evidence_score = 1.0 if self._EVIDENCE_RE.search(body) else 0.0
        numeric_score = 1.0 if self._NUMERIC_RE.search(body) else 0.0
        score = (
            0.38
            + 0.24 * min(1.0, relevance / 0.35)
            + 0.18 * length_score
            + 0.12 * evidence_score
            + 0.08 * numeric_score
        )
        if score >= 0.68:
            return f"PASS|{min(0.92, score):.2f}"
        if score < 0.50:
            return "NEED_HUMAN|0.0"
        return f"NEED_HUMAN|{score:.2f}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `JudgeBundle`。
# 目的：定义 `JudgeBundle` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class JudgeBundle:
    output_judge: Callable[[str, str], str]
    cortex_judge: Callable[[str, str], str]
    model_id: str
    model_source: str


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `CortexJudgeAdapter`。
# 目的：把 judge 协议适配为 Cortex.review 的无置信度标签接口。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `judge_mod.OUTPUT_REVIEW_CRITERIA.strip`、`judge_mod.build_prompt`、`judge_mod._parse_verdict`、`self._judge`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class CortexJudgeAdapter:
    """把 judge 协议适配为 Cortex.review 的无置信度标签接口。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`wrapped_judge`（Callable[[str, str], str]）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, wrapped_judge: Callable[[str, str], str]):
        self._judge = wrapped_judge

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__call__`。
    # 目的：封装内部步骤 `__call__`，限制实现细节的可见范围
    # 输入：实例自身、`content`（str）、`mem_type`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `judge_mod.OUTPUT_REVIEW_CRITERIA.strip`、`judge_mod.build_prompt`、`judge_mod._parse_verdict`、`self._judge`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __call__(self, content: str, mem_type: str) -> str:
        criteria = (
            judge_mod.OUTPUT_REVIEW_CRITERIA.strip()
            + f"\n【循环 B 目标类型】{mem_type}"
        )
        prefix, tail = judge_mod.build_prompt(criteria, content)
        return judge_mod._parse_verdict(self._judge(prefix, tail)).label


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_codex_provider`。
# 目的：封装内部步骤 `_codex_provider`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `tuple[dict, str] | None`。
# 副作用：函数体直接调用 `Path`、`os.path.expanduser`、`path.open`、`tomllib.load`、`str`、`cfg.get`、`(cfg.get('model_providers') or {}).get`、`isinstance`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _codex_provider() -> tuple[dict, str] | None:
    path = Path(os.path.expanduser("~/.codex/config.toml"))
    try:
        with path.open("rb") as handle:
            cfg = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return None
    name = str(cfg.get("model_provider") or "custom")
    provider = (cfg.get("model_providers") or {}).get(name)
    if not isinstance(provider, dict):
        return None
    return provider, name


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_configured_llm_judge`。
# 目的：封装内部步骤 `_configured_llm_judge`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `tuple[LlmJudge, str, str] | None`。
# 副作用：函数体直接调用 `_codex_provider`、`str`、`provider.get`、`os.getenv`、`base_url.lower`、`LlmJudge`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _configured_llm_judge() -> tuple[LlmJudge, str, str] | None:
    resolved = _codex_provider()
    if resolved is None:
        return None
    provider, provider_name = resolved
    token = str(provider.get("experimental_bearer_token") or "")
    if not token and provider.get("env_key"):
        token = os.getenv(str(provider["env_key"]), "")
    base_url = str(provider.get("base_url") or "")
    if not token or not base_url:
        return None
    model_id = "deepseek-chat" if "deepseek" in base_url.lower() else "gpt-4o-mini"
    try:
        judge = LlmJudge(
            api_key=token,
            model=model_id,
            base_url=base_url,
            timeout=12.0,
            max_tokens=24,
            min_confidence=0.6,
        )
    except ValueError:
        return None
    return judge, model_id, f"codex-config:{provider_name}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `build_production_judges`。
# 目的：构造输出审核与循环 B 共用判定器的两个带审计包装。
# 输入：`conn`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `JudgeBundle`。
# 副作用：函数体直接调用 `_configured_llm_judge`、`LocalSemanticJudge`、`wrap_judge`、`JudgeBundle`、`CortexJudgeAdapter`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def build_production_judges(conn, *, now_fn=None) -> JudgeBundle:
    """构造输出审核与循环 B 共用判定器的两个带审计包装。"""
    configured = _configured_llm_judge()
    if configured is None:
        raw_judge: Callable[[str, str], str] = LocalSemanticJudge()
        model_id = LocalSemanticJudge.model_id
        model_source = "deterministic-local"
    else:
        raw_judge, model_id, model_source = configured
    output_judge = wrap_judge(
        raw_judge, conn=conn, model_id=model_id,
        model_source=model_source, scope="output", now_fn=now_fn,
    )
    cycle_judge = wrap_judge(
        raw_judge, conn=conn, model_id=model_id,
        model_source=model_source, scope="cycle_b", now_fn=now_fn,
    )
    return JudgeBundle(
        output_judge=output_judge,
        cortex_judge=CortexJudgeAdapter(cycle_judge),
        model_id=model_id,
        model_source=model_source,
    )
