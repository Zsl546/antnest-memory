"""真实 LLM 判定器适配器（纯加法；语义判断由 LLM 原生完成，本模块不做规则裁决）。

契约：JudgeFn = Callable[[str, str], str]，(stable_prefix, variable_tail) -> "PASS|0.9"。
  - stable_prefix 由 judge.build_prompt 生成，本模块字节级原样放进 system message；
    variable_tail 原样放进 user message。换片段只改尾部 → 前缀缓存不失效。
  - 标准库 urllib 调 OpenAI 兼容 chat completions（默认 DeepSeek）。
  - 无 DEEPSEEK_API_KEY → 构造即抛 ValueError（明确失败，不静默）；
    低置信度 / 超时 / 异常 / 输出无法解析 → NEED_HUMAN|0.0（安全降级，不崩溃）。
  - 正则仅用于解析模型输出的"标签|置信度"格式，绝不冒充语义判定。
  - 真实 DeepSeek 未测（本环境无 Key）；协议与降级链由本地 mock 端点验证。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：真实 LLM 判定器适配器（纯加法；语义判断由 LLM 原生完成，本模块不做规则裁决）。 契约：JudgeFn = Callable[[str, str], str]，(stable_prefix, variable_tail) -> "PASS|0.9"。 - stable_prefix 由 judge.build_prompt 生成，本模块字节级原样放进 system message； variable_tail 原样放进 user message。换片段只改尾部 → 前
# 主要实现逻辑：先加载依赖与符号，定义 3 个类，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
import re
import warnings

from .judge import JudgeFn

_LABELS = {"PASS", "REJECT", "KEEP", "COMPRESS", "DELETE", "NEED_HUMAN"}
_VERDICT_RE = re.compile(
    r"\b(PASS|REJECT|KEEP|COMPRESS|DELETE|NEED_HUMAN)\b\s*[|:：]\s*(0(?:\.\d+)?|1(?:\.0+)?)\b",
    re.IGNORECASE,
)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_extract_verdict`。
# 目的：只做输出格式解析（标签|置信度），不做任何内容语义判断。
# 输入：`content`。
# 输出：返回类型声明为 `tuple[str, float, str] | None`。
# 副作用：函数体直接调用 `_VERDICT_RE.search`、`str`、`m.group(1).upper`、`m.group`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _extract_verdict(content) -> tuple[str, float, str] | None:
    """只做输出格式解析（标签|置信度），不做任何内容语义判断。"""
    m = _VERDICT_RE.search(str(content or ""))
    if not m:
        return None
    label, raw_conf = m.group(1).upper(), m.group(2)
    conf = float(raw_conf)
    if label not in _LABELS or not (0.0 <= conf <= 1.0):
        return None
    return label, conf, raw_conf


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_endpoint`。
# 目的：封装内部步骤 `_endpoint`，限制实现细节的可见范围
# 输入：`base_url`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `str(base_url or '').rstrip`、`str`、`base.endswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _endpoint(base_url: str) -> str:
    # 官方 DeepSeek 端点为 https://api.deepseek.com/chat/completions（无 /v1）。
    # 主理人 2026-11-22 联网核实官方 curl 示例后修正：默认不再拼 /v1。
    base = str(base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base  # 已是完整端点，原样返回（兼容自定义）
    if base.endswith("/v1"):
        return base + "/chat/completions"  # 用户显式带 /v1 的 OpenAI 兼容端点
    return base + "/chat/completions"  # 官方默认：https://api.deepseek.com + /chat/completions


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LlmJudge`。
# 目的：真实 LLM 判定器；凭证只从环境变量读取，不落代码/配置。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `os.getenv`、`str(key or '').strip`、`str`、`ValueError`、`float`、`int`、`json.dumps(payload, ensure_ascii=False).encode`、`json.dumps` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LlmJudge:
    """真实 LLM 判定器；凭证只从环境变量读取，不落代码/配置。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、关键字参数 `api_key`（str | None），默认 `None`、关键字参数 `model`（str），默认 `'deepseek-flash'`、关键字参数 `base_url`（str），默认 `'https://api.deepseek.com'`、关键字参数 `timeout`（float），默认 `10.0`、关键字参数 `max_tokens`（int），默认 `16`、关键字参数 `min_confidence`（float），默认 `0.6`、关键字参数 `opener`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `os.getenv`、`str(key or '').strip`、`str`、`ValueError`、`float`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, *, api_key: str | None = None, model: str = "deepseek-flash",
                 base_url: str = "https://api.deepseek.com", timeout: float = 10.0,
                 max_tokens: int = 16, min_confidence: float = 0.6, opener=None):
        key = api_key if api_key is not None else os.getenv("DEEPSEEK_API_KEY")
        if not str(key or "").strip():
            raise ValueError(
                "LlmJudge 缺少 DEEPSEEK_API_KEY：请设置环境变量 DEEPSEEK_API_KEY；"
                "无 Key 请改用 HumanJudge（NEED_HUMAN），绝不静默调用。")
        self.api_key = str(key)
        self.model = model or "deepseek-flash"
        self.base_url = base_url or "https://api.deepseek.com"
        self.timeout = float(timeout)
        self.max_tokens = int(max_tokens)
        self.min_confidence = float(min_confidence)
        self.opener = opener  # 可注入 opener（mock 测试禁代理用）；生产 None = 标准 urllib
        self.last_error: str | None = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__call__`。
    # 目的：封装内部步骤 `__call__`，限制实现细节的可见范围
    # 输入：实例自身、`stable_prefix`（str）、`variable_tail`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `json.dumps(payload, ensure_ascii=False).encode`、`json.dumps`、`urllib.request.Request`、`_endpoint`、`urllib.request.build_opener`、`op.open`、`resp.read().decode`、`resp.read` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        self.last_error = None
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": stable_prefix},   # 字节级原样，前缀稳定
                {"role": "user", "content": variable_tail},      # 可变部分只在尾部
            ],
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        try:
            import urllib.request
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                _endpoint(self.base_url), data=body, method="POST",
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer " + self.api_key})
            op = self.opener or urllib.request.build_opener()
            with op.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
            obj = json.loads(raw)
            content = obj["choices"][0]["message"]["content"]
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {str(e)[:120]}"
            return "NEED_HUMAN|0.0"

        verdict = _extract_verdict(content)
        if verdict is None:
            self.last_error = "LLM 输出无法解析为 标签|置信度"
            return "NEED_HUMAN|0.0"
        label, conf, raw_conf = verdict
        if conf < self.min_confidence:
            self.last_error = f"低置信度 {conf:.2f} < {self.min_confidence:.2f}"
            return "NEED_HUMAN|0.0"
        return f"{label}|{raw_conf}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `HumanJudge`。
# 目的：无 Key / judge=none 的安全默认：一律转人工，绝不冒充语义裁决。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class HumanJudge:
    """无 Key / judge=none 的安全默认：一律转人工，绝不冒充语义裁决。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__call__`。
    # 目的：封装内部步骤 `__call__`，限制实现细节的可见范围
    # 输入：实例自身、`stable_prefix`（str）、`variable_tail`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        return "NEED_HUMAN|0.0"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LocalBypassJudge`。
# 目的：本地旁路：不调用外部模型，仅用于低风险预处理链。 该判定不承担高危动作放行：DELETE / PROMOTE 仍由 judge.gate 强制人审。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LocalBypassJudge:
    """本地旁路：不调用外部模型，仅用于低风险预处理链。

    该判定不承担高危动作放行：DELETE / PROMOTE 仍由 judge.gate 强制人审。
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__call__`。
    # 目的：封装内部步骤 `__call__`，限制实现细节的可见范围
    # 输入：实例自身、`stable_prefix`（str）、`variable_tail`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        return "PASS|1.0"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_cfg_get`。
# 目的：封装内部步骤 `_cfg_get`，限制实现细节的可见范围
# 输入：`config`、`key`（str）、`default`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `isinstance`、`config.get`、`getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _cfg_get(config, key: str, default):
    value = config.get(key, default) if isinstance(config, dict) else getattr(config, key, default)
    return default if value is None else value


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_judge`。
# 目的：按 extensions.yaml 的 judge 选择返回判定器。 judge=none/human → HumanJudge；judge=local_bypass → LocalBypassJudge； judge=llm 无 Key → 明确 warning + HumanJudge（安全降级）。
# 输入：`config`。
# 输出：返回类型声明为 `JudgeFn`。
# 副作用：函数体直接调用 `str(_cfg_get(config, 'judge', 'none') or 'none').lower`、`str`、`_cfg_get`、`HumanJudge`、`LocalBypassJudge`、`ValueError`、`LlmJudge`、`float` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_judge(config) -> JudgeFn:
    """按 extensions.yaml 的 judge 选择返回判定器。

    judge=none/human → HumanJudge；judge=local_bypass → LocalBypassJudge；
    judge=llm 无 Key → 明确 warning + HumanJudge（安全降级）。
    """
    kind = str(_cfg_get(config, "judge", "none") or "none").lower()
    if kind in ("none", "human"):
        return HumanJudge()
    if kind in ("local_bypass", "local"):
        return LocalBypassJudge()
    if kind != "llm":
        raise ValueError(f"未知 judge 选择: {kind}（仅 none|human|local_bypass|llm）")
    try:
        return LlmJudge(
            model=str(_cfg_get(config, "judge_model", "deepseek-flash")),
            base_url=str(_cfg_get(config, "judge_base_url", "https://api.deepseek.com")),
            timeout=float(_cfg_get(config, "judge_timeout", 10.0)),
            max_tokens=int(_cfg_get(config, "judge_max_tokens", 16)),
            min_confidence=float(_cfg_get(config, "judge_min_confidence", 0.6)),
        )
    except ValueError as e:
        warnings.warn(f"[judge] LLM 不可用（{e}），降级 HumanJudge", RuntimeWarning)
        return HumanJudge()
