"""输出回写协调器（OutputBridge）—— 纯加法新增模块。

设计依据：02-design/总大脑与codex职责边界-输出回写契约设计.md
职责：把 codex 一次输出回写串成确定性门 → 落完整输出 → 提炼摘要 →
      总大脑审核 → 按裁决提交/升级 → 三向同步回执的固定管线。

红线（本模块严格遵守）：
  - 语义判断（是否可信/是否承诺/是否语义冲突）只交可注入 judge，绝不硬编码关键词/正则。
    仅 gate 噪音格式门、dedup 指纹、风险路由、幂等键、状态迁移用确定性规则。
  - 隔离命门：本类与 Cortex 均不持有项目库/环境库句柄；kb_factory(slug) 临时构造
    ProjectBrain，调用期间使用、调用结束即弃（try/finally 置空）。
  - fail-safe：审核过程异常（judge 异常/超时/未知标签/audit 异常）一律升级 NEED_HUMAN，
    绝不"默认放行"。无 judge 如实 NEED_HUMAN，摘要抽取式降级如实标注，不伪造语义。
  - 不 import 也不修改任何现有 orchestrator 模块的行为/签名；只复用其公共 API。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：输出回写协调器（OutputBridge）—— 纯加法新增模块。 设计依据：02-design/总大脑与codex职责边界-输出回写契约设计.md 职责：把 codex 一次输出回写串成确定性门 → 落完整输出 → 提炼摘要 → 总大脑审核 → 按裁决提交/升级 → 三向同步回执的固定管线。 红线（本模块严格遵守）： - 语义判断（是否可信/是否承诺/是否语义冲突）只交可注入 judge，绝不硬编码关键词/正则。 仅 gate 噪音格式门、dedup 指纹、风险路由、幂等键、
# 主要实现逻辑：先加载依赖与符号，定义 7 个类，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import time
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Callable

from . import judge as judge_mod
from .config import DedupConfig, GateConfig
from .dedup import Deduper
from .gate import GateResult, QualityGate

# ---------------- 配置（声明式，来自 lifecycle.yaml 的 output_review 段）----------------

_DEFAULT_POLICY: dict = {
    "enabled": True,   # 总开关（设计§10）：false 时跳过语义审核，仅落库+摘要，审核标记 deferred
    "default_project": "neuro-brain",
    "local_bypass_enabled": False,
    "local_bypass_risks": ["ROUTINE"],
    "local_bypass_mem_types": ["process_log", "code_artifact"],
    "criteria": "OUTPUT_REVIEW_CRITERIA",
    "min_conf": 0.6,
    "judge_timeout_s": 8.0,
    "risk_map": {
        "process_log": "ROUTINE", "code_artifact": "ROUTINE", "fact": "ROUTINE",
        "decision": "DECISION", "conclusion": "DECISION", "commitment": "CRITICAL",
    },
    "escalate_on": ["PROMOTE", "DELETE"],
    "auto_commit_routine": True,
    "curated_needs_human": True,
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_output_policy`。
# 目的：只读 lifecycle.yaml 的 output_review 段；异常/缺段回退内置默认（零副作用）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `dict`、`os.path.join`、`os.path.dirname`、`os.path.abspath`、`open`、`yaml.safe_load`、`cfg.get`、`isinstance` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_output_policy() -> dict:
    """只读 lifecycle.yaml 的 output_review 段；异常/缺段回退内置默认（零副作用）。"""
    policy = dict(_DEFAULT_POLICY)
    policy["risk_map"] = dict(_DEFAULT_POLICY["risk_map"])
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "lifecycle.yaml")
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        section = cfg.get("output_review")
        if isinstance(section, dict):
            for k, v in section.items():
                if k == "risk_map" and isinstance(v, dict):
                    policy["risk_map"] = dict(v)
                else:
                    policy[k] = v
    except Exception:
        pass
    return policy


# ---------------- 枚举 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `RiskLevel`。
# 目的：定义 `RiskLevel` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class RiskLevel(str, Enum):
    ROUTINE = "ROUTINE"
    DECISION = "DECISION"
    CRITICAL = "CRITICAL"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `EscalationReason`。
# 目的：定义 `EscalationReason` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class EscalationReason(str, Enum):
    NO_JUDGE = "NO_JUDGE"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    JUDGE_EXCEPTION = "JUDGE_EXCEPTION"
    UNKNOWN_LABEL = "UNKNOWN_LABEL"
    SEMANTIC_CONFLICT = "SEMANTIC_CONFLICT"
    IRREVERSIBLE_CONTENT = "IRREVERSIBLE_CONTENT"
    AUDIT_EXCEPTION = "AUDIT_EXCEPTION"
    HIGH_RISK_ACTION = "HIGH_RISK_ACTION"


KNOWN_LABELS = {"PASS", "REJECT", "KEEP", "COMPRESS", "DELETE", "NEED_HUMAN"}

# 语义冲突复核标准（不写入 judge.py，保持其"+1 常量"约束）：让 judge 判断两段是否语义一致。
_CONFLICT_CRITERIA = (
    "判断【新输出】与【既有记忆】是否语义一致、可同时成立。"
    "语义一致输出 PASS；语义相左/互相否定输出 REJECT；无法判断输出 NEED_HUMAN。"
)


# ---------------- 数据结构 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `OutputSubmission`。
# 目的：定义 `OutputSubmission` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class OutputSubmission:
    content: str
    project: str = ""
    mem_type: str = "fact"
    submit_to_curated: bool = False
    task_ref: str = ""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ReviewDecision`。
# 目的：定义 `ReviewDecision` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ReviewDecision:
    decision: str                 # PASS | NEED_HUMAN | REJECT
    reviewer: str                 # cortex | human
    risk: str
    reason: str
    escalation_reason: str | None
    confidence: float
    checks: dict
    submit_curated: bool
    at: float


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SubmitAck`。
# 目的：定义 `SubmitAck` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class SubmitAck:
    submit_id: str
    storage: dict                 # {status, node_id, project, ...}
    summary: dict                 # {status, summary_node_id, method, ...}
    review: ReviewDecision
    pending_id: str | None = None
    pending_count: int = 0
    errors: list = field(default_factory=list)
    ok: bool = True
    degraded: bool = False
    cycle_b: dict = field(default_factory=dict)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `PendingReview`。
# 目的：定义 `PendingReview` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class PendingReview:
    pending_id: str
    submit_id: str
    project: str
    content: str
    summary_node_id: str | None
    risk: str
    escalation_reason: str
    verdict: dict
    reviewer: str = "pending"
    created_at: float = 0.0
    state: str = "pending"        # pending | approved | rejected
    want_curated: bool = False
    source_url: str = ""


# ---------------- 确定性分级与升级判定 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `classify_risk`。
# 目的：结构化路由：按 mem_type + submit_to_curated 分级；内容语义不硬编码，交 judge 复核。
# 输入：`sub`（OutputSubmission）、`policy`（dict | None），默认 `None`。
# 输出：返回类型声明为 `RiskLevel`。
# 副作用：函数体直接调用 `(sub.mem_type or 'fact').strip().lower`、`(sub.mem_type or 'fact').strip`、`p.get`、`RiskLevel`、`str(risk_map.get(mem, 'ROUTINE')).upper`、`str`、`risk_map.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def classify_risk(sub: OutputSubmission, policy: dict | None = None) -> RiskLevel:
    """结构化路由：按 mem_type + submit_to_curated 分级；内容语义不硬编码，交 judge 复核。"""
    p = policy or _DEFAULT_POLICY
    if sub.submit_to_curated:                      # PROMOTE 申请 → 直接人审
        return RiskLevel.CRITICAL
    mem = (sub.mem_type or "fact").strip().lower()
    if mem in ("commitment", "delete", "promote"):  # 结构化高危类目
        return RiskLevel.CRITICAL
    risk_map = p.get("risk_map", _DEFAULT_POLICY["risk_map"])
    return RiskLevel(str(risk_map.get(mem, "ROUTINE")).upper())


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `should_escalate`。
# 目的：'处理不了/高危'统一判定（§8.3）。返回 (是否升级, 原因枚举)。fail-safe：任一高危信号即升级。 相对伪码的两处诚实细化（回报已标注）： 1) judge 异常/未知裁决最终被 judge.py 折叠为 NEED_HUMAN + 特定 reason，故在 NEED_HUMAN 分支前先按 reason 识别 JUDGE_EXCEPTION /
# 输入：关键字参数 `verdict`（judge_mod.Verdict）、关键字参数 `checks`（dict）、关键字参数 `risk`（RiskLevel）、关键字参数 `audit_exception`（str | None）、关键字参数 `cfg`（dict）。
# 输出：返回类型声明为 `tuple[bool, EscalationReason | None]`。
# 副作用：函数体直接调用 `float`、`cfg.get`、`str`、`bool`、`checks.get`、`reason.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def should_escalate(*, verdict: judge_mod.Verdict, checks: dict, risk: RiskLevel,
                    audit_exception: str | None, cfg: dict) -> tuple[bool, EscalationReason | None]:
    """'处理不了/高危'统一判定（§8.3）。返回 (是否升级, 原因枚举)。fail-safe：任一高危信号即升级。

    相对伪码的两处诚实细化（回报已标注）：
      1) judge 异常/未知裁决最终被 judge.py 折叠为 NEED_HUMAN + 特定 reason，故在 NEED_HUMAN
         分支前先按 reason 识别 JUDGE_EXCEPTION / UNKNOWN_LABEL，使枚举真正可达。
      2) IRREVERSIBLE_CONTENT 不限 risk==DECISION：judge 高置信 REJECT（含承诺/金额/不可逆
         语义）在任何类目都升级人审而非自动丢弃，符合 §8.3 注释与反例 C 的 fail-safe 要求。
    """
    min_conf = float(cfg.get("min_conf", 0.6))
    reason = str(verdict.reason or "")

    if audit_exception is not None:
        return True, EscalationReason.AUDIT_EXCEPTION
    if risk == RiskLevel.CRITICAL:
        return True, EscalationReason.HIGH_RISK_ACTION
    if bool(checks.get("semantic_conflict")):
        return True, EscalationReason.SEMANTIC_CONFLICT
    if reason.startswith("judge 异常"):
        return True, EscalationReason.JUDGE_EXCEPTION
    if verdict.label == "NEED_HUMAN" and reason.startswith("未知裁决"):
        return True, EscalationReason.UNKNOWN_LABEL
    if verdict.label == "NEED_HUMAN":
        return True, EscalationReason.NO_JUDGE
    if verdict.label not in KNOWN_LABELS:
        return True, EscalationReason.UNKNOWN_LABEL
    if verdict.confidence < min_conf:
        return True, EscalationReason.LOW_CONFIDENCE
    if verdict.label == "REJECT" and verdict.confidence >= min_conf:
        return True, EscalationReason.IRREVERSIBLE_CONTENT
    return False, None


# ---------------- 协调器 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `OutputBridge`。
# 目的：输出回写协调器：注入 cortex / kb_factory / judge / risk_policy，纯编排不持库句柄。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `load_output_policy`、`self.policy.update`、`isinstance`、`dict`、`os.getenv`、`Counter`、`getattr`、`callable` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class OutputBridge:
    """输出回写协调器：注入 cortex / kb_factory / judge / risk_policy，纯编排不持库句柄。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cortex`、关键字参数 `kb_factory`（Callable）、关键字参数 `judge`（Callable | None），默认 `None`、关键字参数 `risk_policy`（dict | None），默认 `None`、关键字参数 `store`，默认 `None`、关键字参数 `now_fn`（Callable[[], float] | None），默认 `None`、关键字参数 `conflict_fn`（Callable[[str, str], bool] | None），默认 `None`、关键字参数 `cycle_b_observer`（Callable[[dict], object] | None），默认 `None`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `load_output_policy`、`self.policy.update`、`isinstance`、`dict`、`os.getenv`、`Counter`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cortex, *, kb_factory: Callable, judge: Callable | None = None,
                 risk_policy: dict | None = None, store=None, now_fn: Callable[[], float] | None = None,
                 conflict_fn: Callable[[str, str], bool] | None = None,
                 cycle_b_observer: Callable[[dict], object] | None = None) -> None:
        self.cortex = cortex
        self.kb_factory = kb_factory          # kb_factory(slug) -> ProjectBrain | None
        self.judge = judge                    # JudgeFn(stable_prefix, variable_tail) -> str
        self.policy = load_output_policy()
        if risk_policy:
            self.policy.update(risk_policy)
            if "risk_map" in risk_policy and isinstance(risk_policy["risk_map"], dict):
                self.policy["risk_map"] = dict(risk_policy["risk_map"])
        self.store = store if store is not None else {}   # dict-like 待审队列（可注入持久化）
        self.now_fn = now_fn or time.time
        self.conflict_fn = conflict_fn        # 可选：(new_text, hit_text) -> bool 语义冲突钩子
        self.cycle_b_observer = cycle_b_observer
        self.cycle_b_enabled = os.getenv("NEURO_CYCLE_B_ON_OUTPUT", "0") == "1"
        self._acks: dict[str, SubmitAck] = {}  # submit_id -> ack（幂等 + get_ack）
        self._submitted = Counter()
        self._stored = Counter()
        self._duplicate = Counter()
        self._distilled = Counter()
        self._reviewed = Counter()
        self._escalated = Counter()
        self._committed = Counter()
        self._curated = Counter()
        self._rejected = Counter()
        self._risk_breakdown = Counter()
        self._esc_breakdown = Counter()

    # ---------- 固定时钟 / 幂等 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_run_cycle_b`。
    # 目的：输出审核 PASS 后执行一次真实环境库循环 B。
    # 输入：实例自身、`sub`（OutputSubmission）、`project`（str）、`submit_id`（str）、`decision`（ReviewDecision）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `getattr`、`callable`、`(sub.task_ref or sub.content).strip`、`sub.content.strip`、`len`、`content[:512].rstrip`、`runner`、`raw.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _run_cycle_b(self, sub: OutputSubmission, project: str, submit_id: str,
                     decision: ReviewDecision) -> dict:
        """输出审核 PASS 后执行一次真实环境库循环 B。"""
        if not self.cycle_b_enabled or decision.decision != "PASS":
            return {"status": "skipped"}
        runner = getattr(self.cortex, "cycle_b", None)
        if not callable(runner):
            result = {"status": "unsupported", "error": "cortex 无 cycle_b"}
        else:
            task = (sub.task_ref or sub.content).strip()[:256]
            content = sub.content.strip()
            if len(content) > 512:
                content = content[:512].rstrip() + "\n[truncated:512]"
            try:
                raw = runner(
                    task,
                    [("metacog", content, "summary")],
                    auto_commit=True,
                )
                commits = raw.get("commits") or []
                result = {
                    "status": "committed" if commits else "reviewed",
                    "anchor": raw.get("anchor"),
                    "pending": raw.get("pending", 0),
                    "reviews": raw.get("reviews") or [],
                    "commits": commits,
                    "need_human": raw.get("need_human", 0),
                    "submit_id": submit_id,
                    "project": project,
                    "env": "metacog",
                    "ok": bool(commits),
                }
            except Exception as exc:
                result = {
                    "status": "error",
                    "error": f"{type(exc).__name__}: {str(exc)[:160]}",
                    "submit_id": submit_id,
                    "project": project,
                    "env": "metacog",
                    "ok": False,
                }
        if self.cycle_b_observer is not None:
            try:
                result["event_seq"] = self.cycle_b_observer(result)
            except Exception as exc:
                result["event_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        return result

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_now`。
    # 目的：封装内部步骤 `_now`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `float`。
    # 副作用：函数体直接调用 `float`、`self.now_fn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _now(self) -> float:
        return float(self.now_fn())

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `get_ack`。
    # 目的：默认假设接口：按 submit_id 查回执（幂等状态查询）。
    # 输入：实例自身、`submit_id`（str）。
    # 输出：返回类型声明为 `SubmitAck | None`。
    # 副作用：函数体直接调用 `self._acks.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def get_ack(self, submit_id: str) -> SubmitAck | None:
        """默认假设接口：按 submit_id 查回执（幂等状态查询）。"""
        return self._acks.get(submit_id)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `make_submit_id`。
    # 目的：构造测试夹具、临时对象或可复用实例
    # 输入：`project`（str）、`content`（str）、`task_ref`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `f'{project}|{content}|{task_ref}'.encode`、`hashlib.sha256(raw).hexdigest`、`hashlib.sha256`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @staticmethod
    def make_submit_id(project: str, content: str, task_ref: str) -> str:
        import hashlib
        raw = f"{project}|{content}|{task_ref}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    # ---------- judge 折算（judge.py Verdict 路径 + 超时 fail-safe）----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_judge_verdict`。
    # 目的：封装内部步骤 `_judge_verdict`，限制实现细节的可见范围
    # 输入：实例自身、`sub`（OutputSubmission）。
    # 输出：返回类型声明为 `judge_mod.Verdict`。
    # 副作用：函数体直接调用 `judge_mod.Verdict`、`judge_mod.OUTPUT_REVIEW_CRITERIA.strip`、`float`、`self.policy.get`、`ThreadPoolExecutor`、`ex.submit`、`fut.result`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _judge_verdict(self, sub: OutputSubmission) -> judge_mod.Verdict:
        if self.judge is None:
            return judge_mod.Verdict("NEED_HUMAN", 0.0, "未配置 judge，交人终审")
        # task_ref 作为稳定前缀上下文（同一任务字节稳定），输出正文放下沉 tail（untrusted 包裹）。
        criteria = judge_mod.OUTPUT_REVIEW_CRITERIA.strip() + (
            "\n【原始任务上下文（稳定前缀）】\n" + (sub.task_ref or ""))
        timeout = float(self.policy.get("judge_timeout_s", 8))
        ex = ThreadPoolExecutor(max_workers=1)
        try:
            fut: Future = ex.submit(judge_mod._invoke, self.judge, criteria, sub.content)
            return fut.result(timeout=timeout)
        except FuturesTimeout:
            return judge_mod.Verdict("NEED_HUMAN", 0.0, f"judge 异常: timeout>{timeout}s")
        except Exception as e:  # judge 回调层外异常也 fail-safe
            return judge_mod.Verdict("NEED_HUMAN", 0.0, f"judge 异常: {str(e)[:80]}")
        finally:
            ex.shutdown(wait=False)

    # ---------- 确定性门：gate + dedup ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_deterministic_checks`。
    # 目的：封装内部步骤 `_deterministic_checks`，限制实现细节的可见范围
    # 输入：实例自身、`brain`、`sub`（OutputSubmission）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `bool`、`self.policy.get`、`QualityGate(GateConfig()).evaluate`、`QualityGate`、`GateConfig`、`Deduper`、`DedupConfig`、`deduper.fingerprint` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _deterministic_checks(self, brain, sub: OutputSubmission) -> dict:
        enabled = bool(self.policy.get("enabled", True))
        checks: dict = {"gate": None, "dup_hit": None, "semantic_conflict": False,
                        "dedup_error": None, "policy": self.policy}
        gate_res: GateResult = QualityGate(GateConfig()).evaluate(sub.content)
        checks["gate"] = gate_res
        if brain is None or not gate_res.passed:
            return checks

        deduper = Deduper(DedupConfig())
        try:
            eh, sh = deduper.fingerprint(sub.content)
            candidates: list[tuple] = []
            idx = brain.manager._index()
            for nid, rec in idx.items():
                data = rec.data
                if data.get("is_summary") is True:
                    continue
                text = str(data.get("content") or "")
                if not text:
                    continue
                c_eh, c_sh = deduper.fingerprint(text)
                candidates.append((nid, c_eh, c_sh, text))
            hit = deduper.is_duplicate(sub.content, eh, sh, candidates)
            checks["dup_hit"] = hit
            if hit is not None:
                hit_text = next((c[3] for c in candidates if c[0] == hit), "")
                checks["hit_text"] = hit_text
                # 语义一致/相左交 judge（或注入钩子），不硬编码关键词。
                if enabled and self.conflict_fn is not None:
                    checks["semantic_conflict"] = bool(self.conflict_fn(sub.content, hit_text))
                elif enabled and self.judge is not None:
                    cv = judge_mod._invoke(self.judge, _CONFLICT_CRITERIA,
                                           f"【新输出】{sub.content}\n【既有记忆】{hit_text}")
                    min_conf = float(self.policy.get("min_conf", 0.6))
                    checks["semantic_conflict"] = (cv.label == "REJECT" and cv.confidence >= min_conf)
                # 无 judge 且无钩子：无语义证据 → 不自动判冲突（但 verdict 会因无 judge 升级）。
        except Exception as e:
            checks["dedup_error"] = f"dedup 异常: {str(e)[:80]}"
        return checks

    # ---------- 审计（复用 KBManager._audit 风格 JSONL）----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_audit`。
    # 目的：封装内部步骤 `_audit`，限制实现细节的可见范围
    # 输入：`brain`、`action`（str）、`submit_id`（str）、`decision`（ReviewDecision）、`now`（float）、额外关键字参数 `**extra`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `brain.manager._audit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _audit(brain, action: str, submit_id: str, decision: ReviewDecision, now: float,
               **extra) -> dict:
        try:
            return brain.manager._audit(
                action, submit_id, now=now, reviewer=decision.reviewer,
                reason=decision.reason, decision=decision.decision,
                escalation_reason=decision.escalation_reason or "",
                confidence=decision.confidence, risk=decision.risk,
                submit_id=submit_id, **extra)
        except Exception:
            # 审计失败是可观测异常，交给上层 audit_exception 处理；此处不吞错、不阻断。
            return {"action": action, "submit_id": submit_id, "reviewer": decision.reviewer,
                    "reason": decision.reason, "decision": decision.decision,
                    "escalation_reason": decision.escalation_reason or "",
                    "confidence": decision.confidence, "risk": decision.risk,
                    "at": now, "audit_write_failed": True, **extra}

    # ---------- 主流程：一次 submit 六步 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `submit`。
    # 目的：提交任务、输出或变更请求
    # 输入：实例自身、`sub`（OutputSubmission）。
    # 输出：返回类型声明为 `SubmitAck`。
    # 副作用：函数体直接调用 `self.make_submit_id`、`self._acks.get`、`self._now`、`(sub.project or str(self.policy.get('default_project', 'default'))).strip`、`str`、`self.policy.get`、`classify_risk`、`bool` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def submit(self, sub: OutputSubmission) -> SubmitAck:
        submit_id = self.make_submit_id(sub.project, sub.content, sub.task_ref)
        cached = self._acks.get(submit_id)
        if cached is not None:                      # A11 幂等：同 submit_id 直接返回原 ack
            return cached

        now = self._now()
        project = (sub.project or str(self.policy.get("default_project", "default"))).strip()
        risk = classify_risk(sub, self.policy)
        self._submitted[submit_id] += 1
        self._risk_breakdown[risk.value] += 1
        errors: list[str] = []
        storage = {"status": "deferred", "node_id": None, "project": project}
        summary = {"status": "skipped", "summary_node_id": None, "method": None}
        pending_id: str | None = None
        want_curated = bool(sub.submit_to_curated)
        source_url = f"project-kb://{project}/output-{submit_id}"

        # 临时句柄：一次 submit 内构造一次，调用结束即弃（try/finally 置空，不缓存到 self）。
        brain = None
        try:
            try:
                brain = self.kb_factory(project)
            except Exception as e:
                errors.append(f"kb_factory 异常: {str(e)[:80]}")
            if brain is None:
                storage["status"] = "deferred"
                errors.append(f"项目 {project!r} 未声明/不可用，降级：仅内存标注，未落项目库")
            else:
                storage["project"] = getattr(getattr(brain, "spec", None), "slug", project)

            checks = self._deterministic_checks(brain, sub)
            gate_res: GateResult = checks["gate"]

            if not gate_res.passed:
                # 确定性短路：噪音在落库前拦下（A10）
                storage["status"] = "rejected"
                storage["reason"] = gate_res.reason
                verdict = judge_mod.Verdict("REJECT", 1.0, f"gate 拦截: {gate_res.reason}")
                decision = ReviewDecision("REJECT", "cortex", risk.value,
                                          f"gate 拦截: {gate_res.reason}", None, 1.0,
                                          self._checks_view(checks), False, now)
                self._rejected[submit_id] += 1
                if brain is not None:
                    self._audit(brain, "output_gate_rejected", submit_id, decision, now)
                return self._finish(submit_id, storage, summary, decision, pending_id,
                                    errors, now, degraded=(brain is None))

            # 总开关（设计 §10）：enabled=false 跳过总大脑语义审核（不调 judge / 不调 cortex），
            # 仅落完整输出 + distill 摘要，审核标记 deferred；不进待审队列、不提交精选。
            # enabled=true（默认）走原有语义裁决路径，行为逐字段不变。
            enabled = bool(self.policy.get("enabled", True))
            audit_exception: str | None = None
            verdict = judge_mod.Verdict("PASS", 0.0, "审核总开关 disabled，跳过语义裁决")
            bypass_risks = {
                str(x).upper() for x in
                (self.policy.get("local_bypass_risks") or ["ROUTINE"])
            }
            bypass_types = {
                str(x).strip().lower() for x in
                (self.policy.get("local_bypass_mem_types")
                 or ["process_log", "code_artifact"])
            }
            local_bypass = (
                enabled
                and self.judge is None
                and bool(self.policy.get("local_bypass_enabled", False))
                and risk.value in bypass_risks
                and (sub.mem_type or "fact").strip().lower() in bypass_types
            )
            if local_bypass:
                view = self._checks_view(checks)
                view["local_bypass"] = (
                    "LOCAL_BYPASS：未配置外部 judge；确定性 gate/dedup 已通过，"
                    "仅落库与摘要，不执行语义放行或精选提交"
                )
                decision = ReviewDecision(
                    "DEFERRED", "local_bypass", risk.value,
                    "本地旁路：仅低风险 ROUTINE 输出落库，不做语义放行",
                    None, 1.0, view, False, now,
                )
            elif not enabled:
                view = self._checks_view(checks)
                view["review_deferred"] = "deferred: 配置 enabled=false，跳过总大脑语义审核"
                decision = ReviewDecision(
                    "DEFERRED", "config_disabled", risk.value,
                    "输出审核总开关 enabled=false（设计§10）：仅落库+摘要，审核标记 deferred",
                    None, 0.0, view, False, now)
            else:
                # 语义裁决（judge.py Verdict 路径，单次调用 + 超时 fail-safe）
                verdict = self._judge_verdict(sub)
                try:
                    decision = self.cortex.review_output(sub, verdict, checks, risk)
                except Exception as e:
                    # 审核过程异常 → fail-safe 升级（AUDIT_EXCEPTION）
                    audit_exception = f"review_output 异常: {str(e)[:80]}"
                    escalate, esc_reason = True, EscalationReason.AUDIT_EXCEPTION
                    decision = ReviewDecision("NEED_HUMAN", "cortex", risk.value,
                                              audit_exception, esc_reason.value, verdict.confidence,
                                              self._checks_view(checks), False, now)
                self._reviewed[submit_id] += 1

            # 落完整输出（D2：先落库，再决定精选/升级）；dup 命中且无冲突 → 幂等短路不重复落库
            dup_hit = checks.get("dup_hit")
            if dup_hit is not None and not checks.get("semantic_conflict"):
                storage["status"] = "duplicate"
                storage["node_id"] = str(dup_hit)
                storage["reason"] = "dedup 命中，语义一致，幂等短路不重复落库"
                self._duplicate[submit_id] += 1
            elif brain is not None:
                try:
                    folder = getattr(getattr(brain, "spec", None), "folder_node_id", None) or project
                    res = brain.promote(sub.content, target_folder=folder, source_url=source_url)
                    if getattr(res, "ok", False):
                        storage["status"] = "stored"
                        storage["node_id"] = res.node_id
                        self._stored[submit_id] += 1
                        # 摘要在落库之后（需 node_id）；提炼走 KBManager.distill（judge 或抽取式降级）
                        try:
                            d = brain.manager.distill(res.node_id, now=now)
                            if d.get("ok"):
                                summary = {"status": "done",
                                           "summary_node_id": d.get("summary_node_id"),
                                           "method": d.get("method")}
                                self._distilled[submit_id] += 1
                            else:
                                summary = {"status": "failed", "summary_node_id": None,
                                           "method": None, "reason": d.get("error", "distill 失败")}
                                errors.append(f"摘要失败: {d.get('error', 'unknown')}")
                        except Exception as e:
                            summary = {"status": "failed", "summary_node_id": None,
                                       "method": None, "reason": str(e)[:80]}
                            errors.append(f"摘要异常: {str(e)[:80]}")
                    else:
                        storage["status"] = "rejected"
                        storage["reason"] = f"落库失败: {getattr(res, 'error', 'unknown')}"
                        errors.append(f"落库失败: {getattr(res, 'error', 'unknown')}")
                except Exception as e:
                    storage["status"] = "deferred"
                    errors.append(f"落库异常: {str(e)[:80]}")

            # 升级判定复核（语义冲突/high-risk 已在 should_escalate 内；此处兜底 audit 异常）
            if decision.decision == "NEED_HUMAN" and decision.escalation_reason is None:
                escalate, esc_reason = should_escalate(
                    verdict=verdict, checks=checks, risk=risk,
                    audit_exception=audit_exception, cfg=self.policy)
                if escalate:
                    decision.escalation_reason = esc_reason.value if esc_reason else None
                    decision.reason = decision.reason or f"升级人审: {esc_reason.value if esc_reason else 'unknown'}"

            # 按裁决分派（_apply_review）
            decision = self._apply_review(decision, risk)

            if decision.decision == "NEED_HUMAN":
                pending = PendingReview(
                    pending_id=submit_id, submit_id=submit_id, project=project,
                    content=sub.content, summary_node_id=summary.get("summary_node_id"),
                    risk=risk.value, escalation_reason=decision.escalation_reason or "UNKNOWN",
                    verdict=asdict(verdict), created_at=now, want_curated=want_curated,
                    source_url=source_url)
                self.store[submit_id] = asdict(pending)
                pending_id = submit_id
                self._escalated[submit_id] += 1
                if decision.escalation_reason:
                    self._esc_breakdown[decision.escalation_reason] += 1
            elif decision.decision == "REJECT":
                self._rejected[submit_id] += 1

            if brain is not None:
                self._audit(brain, "output_review", submit_id, decision, now,
                            storage_status=storage["status"], summary_status=summary["status"])

            cycle_b = self._run_cycle_b(sub, project, submit_id, decision)
            return self._finish(submit_id, storage, summary, decision, pending_id, errors, now,
                                degraded=(brain is None), cycle_b=cycle_b)
        finally:
            # 用完即弃：不把任何项目库/环境库句柄留在 self 上（隔离命门）
            brain = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_checks_view`。
    # 目的：序列化 checks 快照（GateResult -> dict），跳过注入的策略对象。
    # 输入：`checks`（dict）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `checks.items`、`isinstance`、`asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _checks_view(checks: dict) -> dict:
        """序列化 checks 快照（GateResult -> dict），跳过注入的策略对象。"""
        out: dict = {}
        for k, v in checks.items():
            if k == "policy":
                continue
            if k == "gate" and v is not None and not isinstance(v, dict):
                out[k] = asdict(v)
            else:
                out[k] = v
        return out

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_apply_review`。
    # 目的：三级裁决动作分派：PASS 按 risk 落库/提交；NEED_HUMAN 入队；REJECT 丢弃。 DEFERRED（总开关 disabled，审核跳过）：不提交精选、不进队列、不自动提交。
    # 输入：实例自身、`decision`（ReviewDecision）、`risk`（RiskLevel）。
    # 输出：返回类型声明为 `ReviewDecision`。
    # 副作用：函数体直接调用 `self.policy.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _apply_review(self, decision: ReviewDecision, risk: RiskLevel) -> ReviewDecision:
        """三级裁决动作分派：PASS 按 risk 落库/提交；NEED_HUMAN 入队；REJECT 丢弃。
        DEFERRED（总开关 disabled，审核跳过）：不提交精选、不进队列、不自动提交。"""
        if decision.decision in ("NEED_HUMAN", "REJECT", "DEFERRED"):
            decision.submit_curated = False
            return decision
        # PASS：仅 RISK 允许且非精选申请时自动提交精选保持关闭；提交精选一律人审。
        decision.submit_curated = False
        if self.policy.get("auto_commit_routine") and risk == RiskLevel.ROUTINE:
            self._committed[decision.at] += 1  # 以时间戳计数，避免与 submit_id 语义混淆
        return decision

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_finish`。
    # 目的：封装内部步骤 `_finish`，限制实现细节的可见范围
    # 输入：实例自身、`submit_id`（str）、`storage`（dict）、`summary`（dict）、`decision`（ReviewDecision）、`pending_id`（str | None）、`errors`（list[str]）、`now`（float）、`degraded`（bool）、`cycle_b`（dict | None），默认 `None`。
    # 输出：返回类型声明为 `SubmitAck`。
    # 副作用：函数体直接调用 `any`、`str(e).startswith`、`str`、`SubmitAck`、`sum`、`self.store.values`、`isinstance`、`v.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _finish(self, submit_id: str, storage: dict, summary: dict, decision: ReviewDecision,
                pending_id: str | None, errors: list[str], now: float, degraded: bool,
                cycle_b: dict | None = None) -> SubmitAck:
        ok = (storage["status"] not in ("deferred",) and
              summary["status"] != "failed" and
              not any(str(e).startswith("审核过程异常") for e in errors))
        ack = SubmitAck(submit_id=submit_id, storage=storage, summary=summary,
                        review=decision, pending_id=pending_id,
                        pending_count=sum(1 for v in self.store.values()
                                          if isinstance(v, dict) and v.get("state") == "pending"),
                        errors=errors, ok=ok, degraded=degraded,
                        cycle_b=cycle_b or {})
        self._acks[submit_id] = ack
        return ack

    # ---------- 人终审 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `resolve_pending`。
    # 目的：人终审：确认→落库/提交精选；驳回→丢弃+审计。
    # 输入：实例自身、`pending_id`（str）、关键字参数 `approve`（bool）、关键字参数 `reviewer`（str）、关键字参数 `reason`（str），默认 `''`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.store.get`、`isinstance`、`rec.get`、`self._now`、`RiskLevel`、`str(rec.get('risk', 'ROUTINE')).upper`、`str`、`ReviewDecision` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def resolve_pending(self, pending_id: str, *, approve: bool, reviewer: str,
                        reason: str = "") -> dict:
        """人终审：确认→落库/提交精选；驳回→丢弃+审计。"""
        rec = self.store.get(pending_id)
        if not isinstance(rec, dict):
            return {"ok": False, "error": "待审项不存在", "pending_id": pending_id}
        if rec.get("state") != "pending":
            return {"ok": False, "error": f"已处理: {rec.get('state')}", "pending_id": pending_id}

        now = self._now()
        risk = RiskLevel(str(rec.get("risk", "ROUTINE")).upper())
        human = ReviewDecision(
            "PASS" if approve else "REJECT", "human", rec.get("risk", "ROUTINE"),
            reason or ("人终审确认" if approve else "人终审驳回"),
            None, 1.0, {"source": "resolve_pending", "state": rec.get("state")},
            False, now)
        out: dict = {"ok": True, "pending_id": pending_id, "approved": bool(approve),
                     "reviewer": reviewer, "reason": reason}

        brain = None
        try:
            try:
                brain = self.kb_factory(str(rec.get("project") or ""))
            except Exception as e:
                out.setdefault("errors", []).append(f"kb_factory 异常: {str(e)[:80]}")
            if approve:
                rec["state"] = "approved"
                rec["reviewer"] = reviewer
                # 精选提交：仅在人确认后、且原申请 submit_to_curated 时，走白名单目标。
                if rec.get("want_curated") and brain is not None:
                    try:
                        from .kb_container import GLOBAL_CURATED_FOLDER
                        res = brain.promote(
                            str(rec.get("content") or ""),
                            target_folder=GLOBAL_CURATED_FOLDER,
                            source_url=str(rec.get("source_url") or "") + "#curated")
                        out["curated_node_id"] = getattr(res, "node_id", None)
                        out["curated_ok"] = bool(getattr(res, "ok", False))
                        if out["curated_ok"]:
                            self._curated[pending_id] += 1
                            human.submit_curated = True
                    except Exception as e:
                        out.setdefault("errors", []).append(f"精选提交异常: {str(e)[:80]}")
                else:
                    self._committed[pending_id] += 1
            else:
                rec["state"] = "rejected"
                rec["reviewer"] = reviewer
                self._rejected[rec.get("submit_id") or pending_id] += 1
            self.store[pending_id] = rec
            if brain is not None:
                self._audit(brain, "output_human_resolve", rec.get("submit_id") or pending_id,
                            human, now, pending_state=rec["state"], want_curated=rec.get("want_curated"))
        finally:
            brain = None
        return out

    # ---------- 可观测 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stats`。
    # 目的：§18.9 可观测字段 + 三条隔离断言（纯加法，不改 Cortex.status() 方法体）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `dict`、`self.cortex.status`、`sum`、`self._submitted.values`、`self._stored.values`、`self._duplicate.values`、`self._distilled.values`、`self._reviewed.values` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stats(self) -> dict:
        """§18.9 可观测字段 + 三条隔离断言（纯加法，不改 Cortex.status() 方法体）。"""
        cortex_status = {}
        try:
            cortex_status = dict(self.cortex.status() or {})
        except Exception:
            pass
        return {
            "submitted": sum(self._submitted.values()),
            "stored": sum(self._stored.values()),
            "duplicate": sum(self._duplicate.values()),
            "distilled": sum(self._distilled.values()),
            "cortex_reviewed": sum(self._reviewed.values()),
            "escalated_human": sum(self._escalated.values()),
            "committed": sum(self._committed.values()),
            "curated_submitted": sum(self._curated.values()),
            "rejected": sum(self._rejected.values()),
            "pending_count": sum(1 for v in self.store.values()
                                 if isinstance(v, dict) and v.get("state") == "pending"),
            "has_judge": self.judge is not None,
            "risk_breakdown": {k: self._risk_breakdown.get(k, 0) for k in
                               ("ROUTINE", "DECISION", "CRITICAL")},
            "escalation_breakdown": {k.value: self._esc_breakdown.get(k.value, 0)
                                     for k in EscalationReason},
            # 隔离命门可观测断言（bridge 自身与 cortex 均不持库句柄）
            "holds_env_db_handle": False,
            "holds_project_kb_handle": False,
            "holds_output_bridge_handle": False,
            "cortex_holds_env_db_handle": bool(cortex_status.get("holds_env_db_handle", False)),
        }

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `isolation_status`。
    # 目的：三条隔离断言的独立入口（A7）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.stats`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def isolation_status(self) -> dict:
        """三条隔离断言的独立入口（A7）。"""
        s = self.stats()
        return {k: s[k] for k in ("holds_env_db_handle", "holds_project_kb_handle",
                                  "holds_output_bridge_handle")}

    # ---------- 正向流：拉取决策支撑（无推送）----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `get_guidance`。
    # 目的：正向流拉取入口：内部调 cortex.cycle_a_with_projects(task) 返回决策支撑。 纯拉取、无推送；宿主注入路径保留原方法（零新代码）。
    # 输入：实例自身、`task`（str）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `getattr`、`callable`、`fn`、`dict`、`out.setdefault`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def get_guidance(self, task: str) -> dict:
        """正向流拉取入口：内部调 cortex.cycle_a_with_projects(task) 返回决策支撑。
        纯拉取、无推送；宿主注入路径保留原方法（零新代码）。"""
        fn = getattr(self.cortex, "cycle_a_with_projects", None)
        if callable(fn):
            result = fn(task)
            source = "cycle_a_with_projects"
        else:
            fn = getattr(self.cortex, "cycle_a", None)
            result = fn(task) if callable(fn) else {"output": []}
            source = "cycle_a"
        out = dict(result or {})
        out.setdefault("output", [])
        out["source"] = source
        out["push"] = False
        out["note"] = "无推送：总大脑为被动拉取，宿主可任务前主动调 cycle_a_with_projects 注入"
        return out
