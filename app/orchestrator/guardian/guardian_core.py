"""守护检测引擎（R1 设计 §2.4 / §3 / §8）。

GuardianHub 是唯一权威观察者 / 幂等入口：
  - enter_call/exit_call：contextvars 贯穿同一次逻辑调用的 call_id；
  - observe：call_id 幂等 ledger（有界 LRU）+ 环形缓冲 + 可选落库 + 同步检测；
  - 四类检测：error(E1-E3)、block(B1-B5)、loop(L1-L5)、信号监听；
  - 误报抑制七条防线（§3.6）逐一落地；
  - 后台线程生命周期（§3.7）：仅 start_threads() 创建，daemon + 单一 stop_event。

铁律：观测代码任何异常全吞，只标 observer_degraded；绝不改变业务返回/异常；
绝不写生产表；L2/L3 无审计数据时如实标 insufficient_signal，不伪造判定。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：守护检测引擎（R1 设计 §2.4 / §3 / §8）。 GuardianHub 是唯一权威观察者 / 幂等入口： - enter_call/exit_call：contextvars 贯穿同一次逻辑调用的 call_id； - observe：call_id 幂等 ledger（有界 LRU）+ 环形缓冲 + 可选落库 + 同步检测； - 四类检测：error(E1-E3)、block(B1-B5)、loop(L1-L5)、信号监听； - 误报抑制七条防线（§3.6）逐一
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import collections
import contextvars
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from typing import Any

from . import guardian_store as gstore
from .guardian_config import GuardianConfig, clock

# 既有 7 工具（用于 unknown_tool 判定与 L1/L5 白名单补全）
KNOWN_BUSINESS_TOOLS = frozenset({
    "neuro_remember", "neuro_recall", "neuro_correct", "neuro_status",
    "neuro_submit_output", "neuro_get_guidance", "neuro_ingest",
})

_call_id_ctx = contextvars.ContextVar("guardian_call_id", default=None)

# 脱敏正则（确定性操作，非语义理解）：密钥 / Bearer / 凭据赋值 / 长 hex
_REDACT_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]+"), "<redacted-sk>"),
    (re.compile(r"Bearer\s+\S+", re.IGNORECASE), "Bearer <redacted>"),
    (re.compile(r"\b(token|password|secret|api[_-]?key)\s*[:=]\s*\S+", re.IGNORECASE),
     r"\1=<redacted>"),
    (re.compile(r"\b[0-9a-fA-F]{32,}\b"), "<redacted-hex>"),
)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `redact`。
# 目的：脱敏：只用于错误详情，args 原文永不入观测（只存 digest + bytes）。
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `str`、`pattern.sub`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def redact(text: str) -> str:
    """脱敏：只用于错误详情，args 原文永不入观测（只存 digest + bytes）。"""
    out = str(text)
    for pattern, repl in _REDACT_PATTERNS:
        out = pattern.sub(repl, out)
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `canonical_args`。
# 目的：实现 `canonical_args` 对应的单一职责，供模块内或外部调用
# 输入：`args`（Any）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def canonical_args(args: Any) -> str:
    return json.dumps(args if args is not None else {}, sort_keys=True,
                      ensure_ascii=False, default=str)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_digest`。
# 目的：封装内部步骤 `_digest`，限制实现细节的可见范围
# 输入：`text`（str）、`n`（int），默认 `16`。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _digest(text: str, n: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:n]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `GuardianHub`。
# 目的：唯一观察者实例。所有方法对业务异常免疫（内部 self-heal / fail-safe）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `GuardianConfig`、`clock`、`collections.OrderedDict`、`collections.deque`、`max`、`int`、`set`、`threading.RLock` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class GuardianHub:
    """唯一观察者实例。所有方法对业务异常免疫（内部 self-heal / fail-safe）。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（GuardianConfig | None），默认 `None`、关键字参数 `conn`（sqlite3.Connection | None），默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `brain`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `GuardianConfig`、`clock`、`collections.OrderedDict`、`collections.deque`、`max`、`int`、`set`、`threading.RLock` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg: GuardianConfig | None = None, *,
                 conn: sqlite3.Connection | None = None, now_fn=None, brain=None):
        self.cfg = cfg if cfg is not None else GuardianConfig()
        self.conn = conn
        self.now_fn = clock(now_fn)
        self.brain = brain

        # ---- 幂等 / 仲裁（§2.4）----
        self._seq = 0
        self._seen: collections.OrderedDict[int, float] = collections.OrderedDict()
        self.seen_max = 256
        self.runtime_observer_active = False

        # ---- 状态 ----
        self.install = "inert"            # inert | active | fail_safe
        self._observer_degraded = False
        self._persistence = "sqlite" if conn is not None else "memory_only"
        self._obs: collections.deque[dict] = collections.deque(
            maxlen=max(1, int(self.cfg.observer.max_call_log)))
        self._incidents: list[dict] = []
        self._signals: dict[str, Any] = {
            "calls_total": 0, "calls_error": 0, "p95_latency_ms": 0,
            "degraded_mode": True, "outbox_pending": 0, "outbox_oldest_age_s": 0,
            "need_human": 0, "pending": 0, "heartbeat_age_s": 0,
            "persistence": self._persistence, "probe": {},
            "last_error": "",
        }
        self._audit_available = {"redistill": False, "need_human": False}
        self._audit_stats: dict[str, dict] = {
            "redistill": {"recent": 0, "total": 0, "last_at": None, "window_s": 0},
            "need_human": {"recent": 0, "total": 0, "last_at": None, "window_s": 0},
        }
        self._sample_count = 0
        self._observe_seen_count = 0        # 观测计数（spy / AC-G8-8 用）
        self._instrumented_observe_count = 0

        # ---- 检测器内部状态 ----
        self._b1_consecutive: dict[str, int] = {}
        self._b2 = {"fails": 0, "first_fail": None}
        self._b5_periods = 0

        # ---- 二次确认 token（进程内存，TTL，一次性）----
        self._confirm_tokens: dict[str, dict] = {}

        # ---- 工具动作驱动的运行时抑制（仅内存，不写生产）----
        self._suppressed_tools: set[str] = set()
        self._paused_detectors: set[str] = set()

        # ---- DB 串行化锁（G8-1 根因修复）----
        # 后台守护线程(heartbeat/sample_loop)与主线程 observe 共用同一 conn，
        # sqlite3 单连接并发 execute/commit 会互相破坏事务状态（典型异常：
        # cannot start a transaction within a transaction / lastrowid=None），
        # 被 fail-safe 吞掉后表现为漏观测。所有 conn 访问必须持此 RLock 串行化。
        self._db_lock = threading.RLock()

        # ---- 后台线程生命周期（§3.7）----
        self._stop = threading.Event()
        self._threads_lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}
        self._started = False
        # 多 Codex 会话时只允许一个进程执行后台采样与探活；其他进程仍保留
        # MCP 工具和同步调用观测，但不再重复起 heartbeat/probe/sample 线程。
        self._background_owner = f"{os.getpid()}:{id(self):x}"
        self._background_leader = False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `is_detector_paused`。
    # 目的：实现 `is_detector_paused` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`name`（str）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def is_detector_paused(self, name: str) -> bool:
        return (name in self._paused_detectors or
                f"loop.{name}" in self._paused_detectors or
                f"block.{name}" in self._paused_detectors)

    # ---------------- 时钟 / 上下文 ----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `now`。
    # 目的：实现 `now` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `float`。
    # 副作用：函数体直接调用 `float`、`self.now_fn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def now(self) -> float:
        return float(self.now_fn())

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `enter_call`。
    # 目的：若上下文无 call_id 则分配单调 seq 并 set；返回可用于 reset 的 token。
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `_call_id_ctx.get`、`_call_id_ctx.set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def enter_call(self):
        """若上下文无 call_id 则分配单调 seq 并 set；返回可用于 reset 的 token。"""
        cid = _call_id_ctx.get()
        if cid is None:
            self._seq += 1
            cid = self._seq
        return _call_id_ctx.set(cid)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `exit_call`。
    # 目的：实现 `exit_call` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`token`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `_call_id_ctx.reset`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def exit_call(self, token) -> None:
        try:
            _call_id_ctx.reset(token)
        except Exception:
            pass

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `current_call_id`。
    # 目的：实现 `current_call_id` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `_call_id_ctx.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def current_call_id(self):
        return _call_id_ctx.get()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_mark_degraded`。
    # 目的：封装内部步骤 `_mark_degraded`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _mark_degraded(self) -> None:
        self._observer_degraded = True

    # ---------------- 观测入口 ----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `observe`。
    # 目的：统一幂等观测入口。同 call_id 只落一条；任何异常 fail-safe 吞掉。
    # 输入：实例自身、关键字参数 `tool`（str）、关键字参数 `args`（dict）、关键字参数 `latency_ms`（float）、关键字参数 `outcome`（str）、关键字参数 `exc`（BaseException | None），默认 `None`、关键字参数 `source`（str），默认 `''`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `_call_id_ctx.get`、`_call_id_ctx.set`、`self._seen.move_to_end`、`self.now`、`len`、`self._seen.popitem`、`float`、`max` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def observe(self, *, tool: str, args: dict, latency_ms: float,
                outcome: str, exc: BaseException | None = None,
                source: str = "") -> None:
        """统一幂等观测入口。同 call_id 只落一条；任何异常 fail-safe 吞掉。"""
        if not self.cfg.enabled:
            return
        own_token = None
        try:
            cid = _call_id_ctx.get()
            if cid is None:
                # 独立调用（无 wrapper）自持一次 cid：分配并 set，但必须在本次
                # observe 结束前 reset，否则 cid 泄漏到后续独立调用，被幂等误杀。
                self._seq += 1
                cid = self._seq
                own_token = _call_id_ctx.set(cid)
            if cid in self._seen:
                # 幂等兜底：同一逻辑调用只记一条观测（层 2，§2.4）
                self._seen.move_to_end(cid)
                return
            self._seen[cid] = self.now()
            self._seen.move_to_end(cid)
            while len(self._seen) > self.seen_max:
                self._seen.popitem(last=False)
            self._observe_seen_count += 1
            if source == "instrumented":
                self._instrumented_observe_count += 1

            # 降采样泄压阀（确定性，固定时钟可测）
            rate = float(self.cfg.observer.sample_rate)
            if rate < 1.0 and (self._observe_seen_count %
                               max(1, int(math.ceil(1.0 / max(rate, 0.01)))) != 0):
                return

            rec = self._build_record(tool, args, latency_ms, outcome, exc, source)
            self._obs.append(rec)

            # 可选落库（conn 只读/异常 → 退化为 memory_only，绝不影响业务）
            # G8-1：与后台守护线程共用同一 conn，必须在锁内完成整段 execute/commit，
            # 否则并发事务交错会让 log_call 抛异常并被吞，造成漏观测。
            if self.conn is not None:
                try:
                    with self._db_lock:
                        gstore.log_call(self.conn, rec, now_fn=self.now_fn)
                        gstore.prune_calls(self.conn, int(self.cfg.observer.max_call_log))
                    self._persistence = "sqlite"
                except Exception:
                    self._persistence = "memory_only"
                    self._mark_degraded()
            self._signals["persistence"] = self._persistence

            self._evaluate_on_observation(rec)
        except Exception:
            self._mark_degraded()
        finally:
            # 仅 reset 自己在「无 wrapper」时分配的 cid；wrapper 分配的由 exit_call 负责
            if own_token is not None:
                try:
                    _call_id_ctx.reset(own_token)
                except Exception:
                    pass

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_build_record`。
    # 目的：封装内部步骤 `_build_record`，限制实现细节的可见范围
    # 输入：实例自身、`tool`、`args`、`latency_ms`、`outcome`、`exc`、`source`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.now`、`canonical_args`、`_digest`、`len`、`canonical.encode`、`type`、`str`、`redact` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _build_record(self, tool, args, latency_ms, outcome, exc, source) -> dict:
        at = self.now()
        canonical = canonical_args(args)
        digest = _digest(canonical)
        args_bytes = len(canonical.encode("utf-8", "replace"))
        error_type, error_hash = "", ""
        if exc is not None:
            error_type = type(exc).__name__
            msg = str(exc)
            if self.cfg.observer.redact:
                msg = redact(msg)
            msg = msg[:int(self.cfg.error.max_message_chars)]
            error_hash = _digest(error_type + "|" + msg)
            if outcome != "error":
                outcome = "error"
        elif outcome == "error":
            # E2 返回体错误：无原始异常，用 tool+标记生成稳定指纹
            error_type = "ReturnedError"
            error_hash = _digest(tool + "|returned-error")

        known = KNOWN_BUSINESS_TOOLS | set(self.cfg.whitelist.tools)
        if outcome == "error" and tool and tool.startswith("neuro_") and tool not in known:
            outcome = "unknown_tool"
            error_type = "UnknownTool"
            error_hash = _digest("unknown|" + tool)

        return {
            "tool": str(tool), "args_digest": digest, "args_bytes": args_bytes,
            "outcome": outcome, "latency_ms": int(latency_ms),
            "error_type": error_type, "error_hash": error_hash,
            "source": str(source), "at": at,
        }

    # ---------------- incident 汇总 ----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_raise_incident`。
    # 目的：封装内部步骤 `_raise_incident`，限制实现细节的可见范围
    # 输入：实例自身、关键字参数 `kind`（str）、关键字参数 `subtype`（str）、关键字参数 `severity`（str）、关键字参数 `fingerprint`（str）、关键字参数 `title`（str）、关键字参数 `detail`（dict | None）、关键字参数 `at`（float）、关键字参数 `suppress`（float）。
    # 输出：返回类型声明为 `dict | None`。
    # 副作用：函数体直接调用 `gstore.upsert_incident`、`str`、`detail.get`、`gstore.find_incident`、`gstore.prune_incidents`、`int`、`rank.get`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _raise_incident(self, *, kind: str, subtype: str, severity: str,
                        fingerprint: str, title: str, detail: dict | None,
                        at: float, suppress: float) -> dict | None:
        try:
            detail = detail or {}
            if self.conn is not None:
                with self._db_lock:
                    iid, is_new = gstore.upsert_incident(
                        self.conn, kind=kind, subtype=subtype, severity=severity,
                        tool=str(detail.get("tool", "")), fingerprint=fingerprint,
                        title=title, detail=detail, at=at,
                        suppress_window_s=suppress)
                    rec = gstore.find_incident(self.conn, fingerprint)
                    if rec is None:
                        return None
                    gstore.prune_incidents(self.conn, int(self.cfg.error.max_incidents))
            else:
                rec = None
                for old in self._incidents:
                    if (old["fingerprint"] == fingerprint and
                            old["state"] in ("open", "ack")):
                        rec = old
                        break
                if rec is not None:
                    rank = gstore.SEVERITY_RANK
                    if rank.get(severity, 0) > rank.get(rec["severity"], 0):
                        rec["severity"] = severity
                    rec["occurrences"] += 1
                    rec["last_at"] = at
                    rec["detail"] = detail
                    rec["state"] = "open"
                    try:
                        self._incidents.remove(rec)
                    except ValueError:
                        pass
                else:
                    rec = {
                        "id": len(self._incidents) + 1, "kind": kind,
                        "subtype": subtype, "severity": severity,
                        "tool": str(detail.get("tool", "")),
                        "fingerprint": fingerprint, "title": title,
                        "detail": json.dumps(detail, ensure_ascii=False, default=str),
                        "first_at": at, "last_at": at, "occurrences": 1,
                        "state": "open", "suppressed_until": at + suppress,
                    }
                self._incidents.insert(0, rec)
                del self._incidents[int(self.cfg.error.max_incidents):]

            # severity 升级：同 fp 窗口内 >=5 次 -> critical（§3.2）
            if rec.get("occurrences", 1) >= 5 and rec.get("severity") != "critical":
                rec["severity"] = "critical"
                if self.conn is not None:
                    with self._db_lock:
                        gstore.set_incident_severity(self.conn, int(rec["id"]), "critical")
            return rec
        except Exception:
            self._mark_degraded()
            return None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_resolve_incident_fingerprint`。
    # 目的：封装内部步骤 `_resolve_incident_fingerprint`，限制实现细节的可见范围
    # 输入：实例自身、`fingerprint`（str）、`at`（float）。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `gstore.resolve_incidents_by_fingerprint`、`self._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _resolve_incident_fingerprint(self, fingerprint: str, at: float) -> int:
        try:
            if self.conn is not None:
                with self._db_lock:
                    return gstore.resolve_incidents_by_fingerprint(
                        self.conn, fingerprint, now_fn=lambda: at)
            changed = 0
            for rec in self._incidents:
                if rec["fingerprint"] == fingerprint and rec["state"] in ("open", "ack"):
                    rec["state"] = "resolved"
                    rec["last_at"] = at
                    changed += 1
            return changed
        except Exception:
            self._mark_degraded()
            return 0

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_resolve_expired_loop_incidents`。
    # 目的：封装内部步骤 `_resolve_expired_loop_incidents`，限制实现细节的可见范围
    # 输入：实例自身、`at`（float）。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `gstore.list_incidents`、`float`、`gstore.set_incident_state`、`int`、`self._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _resolve_expired_loop_incidents(self, at: float) -> int:
        if self.conn is None or not self.cfg.loop.enabled:
            return 0
        try:
            with self._db_lock:
                rows = gstore.list_incidents(
                    self.conn, kind="loop", state="all", limit=100)
                changed = 0
                for rec in rows:
                    if (rec["state"] in ("open", "ack") and
                            at - float(rec["last_at"]) >=
                            float(self.cfg.loop.suppress_window_s)):
                        if gstore.set_incident_state(
                                self.conn, int(rec["id"]), "resolved",
                                now_fn=lambda: at):
                            changed += 1
                return changed
        except Exception:
            self._mark_degraded()
            return 0

    # ---------------- 热路径检测（error / B1 / L1 / L4 / L5）----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_evaluate_on_observation`。
    # 目的：封装内部步骤 `_evaluate_on_observation`，限制实现细节的可见范围
    # 输入：实例自身、`rec`（dict）。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `float`、`self.is_detector_paused`、`self._raise_incident`、`int`、`self._b1_consecutive.get`、`set`、`len`、`sum` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _evaluate_on_observation(self, rec: dict) -> None:
        try:
            at = float(rec["at"])
            tool = rec["tool"]
            outcome = rec["outcome"]

            # ---- Error（E1/E2/unknown_tool）----
            if (self.cfg.error.enabled and not self.is_detector_paused("error") and
                    outcome in ("error", "unknown_tool")):
                sev = "info" if outcome == "unknown_tool" else "warn"
                fp = f"E|{tool}|{rec['error_type']}|{rec['error_hash']}"
                self._raise_incident(
                    kind="error", subtype=outcome, severity=sev, fingerprint=fp,
                    title=f"{tool} {outcome}: {rec['error_type']}",
                    detail={"tool": tool, "error_type": rec["error_type"],
                            "error_hash": rec["error_hash"],
                            "args_digest": rec["args_digest"],
                            "source": rec["source"]},
                    at=at, suppress=self.cfg.error.suppress_window_s)

            if not self.cfg.block.enabled and not self.cfg.loop.enabled:
                return

            # ---- B1 调用超时（最大值 + 连续性，防线 3/4）----
            if (self.cfg.block.enabled and not self.is_detector_paused("call_timeout") and
                    rec["latency_ms"] > int(self.cfg.block.call_timeout_ms)):
                n = int(self._b1_consecutive.get(tool, 0)) + 1
                self._b1_consecutive[tool] = n
                if n >= int(self.cfg.block.consecutive):
                    self._raise_incident(
                        kind="block", subtype="call_timeout", severity="warn",
                        fingerprint=f"B|call_timeout|{tool}",
                        title=f"{tool} 调用超时（连续 {n} 次）",
                        detail={"tool": tool, "latency_ms": rec["latency_ms"],
                                "threshold_ms": self.cfg.block.call_timeout_ms,
                                "consecutive": n},
                        at=at, suppress=self.cfg.error.suppress_window_s)
            else:
                self._b1_consecutive[tool] = 0
                if self.cfg.block.enabled and not self.is_detector_paused("call_timeout"):
                    # 连续超时计数归零即代表该次阻塞条件恢复；按工具精确关闭对应事件。
                    self._resolve_incident_fingerprint(f"B|call_timeout|{tool}", at)

            exempt = (set(self.cfg.whitelist.loop_exempt) |
                      set(self.cfg.whitelist.tools) | set(self._suppressed_tools))
            if not self.cfg.loop.enabled or tool in exempt:
                # 循环检测后统一 return（L5 也要排除 exempt）
                return

            # ---- L1 同工具高频重复 ----
            l1 = self.cfg.loop.tool_repeat
            if l1.enabled and not self.is_detector_paused("tool_repeat"):
                window = [o for o in self._obs
                          if o["tool"] == tool and o["tool"] not in exempt
                          and at - o["at"] <= l1.window_s]
                if len(window) >= int(l1.threshold):
                    same = sum(1 for o in window if o["args_digest"] == rec["args_digest"])
                    ratio = same / len(window)
                    if ratio >= float(l1.same_args_ratio):
                        self._raise_incident(
                            kind="loop", subtype="tool_repeat", severity="warn",
                            fingerprint=f"L|tool_repeat|{tool}|{rec['args_digest']}",
                            title=f"{tool} 高频重复（{len(window)}/{l1.window_s}s）",
                            detail={"tool": tool, "count": len(window),
                                    "threshold": l1.threshold,
                                    "same_args_ratio": round(ratio, 3),
                                    "args_digest": rec["args_digest"]},
                            at=at, suppress=self.cfg.loop.suppress_window_s)

            # ---- L4 重复 duplicate 重试（机械信号：同 neuro_remember 重复调用）----
            l4 = self.cfg.loop.duplicate_retry
            if (l4.enabled and not self.is_detector_paused("duplicate_retry") and
                    tool == "neuro_remember" and outcome != "error"):
                window = [o for o in self._obs
                          if o["tool"] == "neuro_remember" and o["outcome"] != "error"
                          and o["args_digest"] == rec["args_digest"]
                          and at - o["at"] <= l4.window_s]
                if len(window) >= int(l4.threshold):
                    self._raise_incident(
                        kind="loop", subtype="duplicate_retry", severity="warn",
                        fingerprint=f"L|duplicate_retry|neuro_remember|{rec['args_digest']}",
                        title=f"neuro_remember 重复写入 {len(window)} 次",
                        detail={"tool": tool, "count": len(window),
                                "threshold": l4.threshold,
                                "args_digest": rec["args_digest"]},
                        at=at, suppress=self.cfg.loop.suppress_window_s)

            # ---- L5 调用图成环（周期 p∈{2,3}，min_repeats 保留）----
            l5 = self.cfg.loop.call_cycle
            if l5.enabled and not self.is_detector_paused("call_cycle"):
                seq = [o["tool"] for o in reversed(self._obs) if o["tool"] not in exempt]
                usable = seq[:int(l5.seq_len)]
                for p in (2, 3):
                    need = p * int(l5.min_repeats)
                    if len(usable) < need:
                        continue
                    block = usable[:need]
                    if all(block[i] == block[i % p] for i in range(need)):
                        pattern = "-".join(block[:p])
                        self._raise_incident(
                            kind="loop", subtype="call_cycle", severity="warn",
                            fingerprint=f"L|call_cycle|{pattern}",
                            title=f"调用成环：{pattern}（周期 {p} × {l5.min_repeats}）",
                            detail={"pattern": pattern, "period": p,
                                    "min_repeats": l5.min_repeats,
                                    "seq_len": l5.seq_len},
                            at=at, suppress=self.cfg.loop.suppress_window_s)
                        break
        except Exception:
            self._mark_degraded()

    # ---------------- 采样信号（只读）+ B2/B3/B4/B5 + L2/L3 ----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `sample_signals`。
    # 目的：只读采样 outbox/op_state/cortex 信号；失败退化为已知值不抛异常。 G8-1：整个采样周期持 DB 锁，与主线程 observe 落库串行化，避免同一 conn 上并发 execute/commit 破坏事务（内部 _raise_incident/_audit_anchor_rows 复用同一把 RLock，可重入）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self._sample_signals_impl`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def sample_signals(self) -> dict:
        """只读采样 outbox/op_state/cortex 信号；失败退化为已知值不抛异常。

        G8-1：整个采样周期持 DB 锁，与主线程 observe 落库串行化，避免同一 conn
        上并发 execute/commit 破坏事务（内部 _raise_incident/_audit_anchor_rows
        复用同一把 RLock，可重入）。
        """
        with self._db_lock:
            return self._sample_signals_impl()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_sample_signals_impl`。
    # 目的：封装内部步骤 `_sample_signals_impl`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.now`、`len`、`sum`、`sorted`、`min`、`int`、`math.ceil`、`getattr` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _sample_signals_impl(self) -> dict:
        at = self.now()
        sig = self._signals
        try:
            # 环形缓冲派生统计
            lat = [o["latency_ms"] for o in self._obs]
            sig["calls_total"] = len(self._obs)
            sig["calls_error"] = sum(1 for o in self._obs if o["outcome"] in ("error", "unknown_tool"))
            if lat:
                ordered = sorted(lat)
                sig["p95_latency_ms"] = ordered[min(len(ordered) - 1,
                                                    int(math.ceil(0.95 * len(ordered))) - 1)]
            # 引擎健康（只读反射）
            cfgobj = getattr(self.brain, "cfg", None) if self.brain is not None else None
            sig["degraded_mode"] = bool(cfgobj.degraded()) if cfgobj is not None else True

            # cortex 内存态（只读反射）
            hub = getattr(self.brain, "hub", None) if self.brain is not None else None
            sig["need_human"] = len(getattr(hub, "_need_human", []) or []) if hub is not None else 0
            sig["pending"] = len(getattr(hub, "_pending", []) or []) if hub is not None else 0

            # outbox（只读）
            if self.conn is not None:
                try:
                    row = self.conn.execute(
                        "SELECT COUNT(*), MIN(created_at) FROM outbox WHERE status='pending'"
                    ).fetchone()
                    pending = int(row[0] or 0)
                    oldest_age = max(0.0, at - float(row[1])) if row[1] is not None else 0.0
                    sig["outbox_pending"] = pending
                    sig["outbox_oldest_age_s"] = round(oldest_age, 3)
                    stale = int(self.cfg.block.outbox_stale_s)
                    done = self.conn.execute(
                        "SELECT COUNT(*) FROM outbox WHERE status='done' AND created_at>=?",
                        (at - stale,)).fetchone()[0]
                    err = self.conn.execute(
                        "SELECT last_error FROM outbox WHERE status='pending' "
                        "AND last_error IS NOT NULL "
                        "ORDER BY id DESC LIMIT 1").fetchone()
                    sig["last_error"] = str(err[0])[:160] if err else ""
                    if (self.cfg.block.enabled and
                            not self.is_detector_paused("outbox_backlog")):
                        if (pending >= int(self.cfg.block.outbox_max_pending) or
                                (oldest_age > stale and int(done or 0) == 0)):
                            self._raise_incident(
                                kind="block", subtype="outbox_backlog", severity="warn",
                                fingerprint="B|outbox_backlog|outbox",
                                title=f"outbox 积压/停滞（pending={pending}, age={oldest_age:.0f}s）",
                                detail={"pending": pending, "oldest_age_s": oldest_age,
                                        "max_pending": self.cfg.block.outbox_max_pending,
                                        "stale_s": stale, "last_error": sig["last_error"]},
                                at=at, suppress=self.cfg.error.suppress_window_s)
                        else:
                            # 队列重新可推进或积压回落到阈值内时，自动关闭同一稳定指纹。
                            self._resolve_incident_fingerprint(
                                "B|outbox_backlog|outbox", at)
                except Exception:
                    pass  # 表不存在/只读 → 保持默认信号

                # 心跳年龄
                hb = gstore.get_heartbeat(self.conn)
                if hb is not None:
                    sig["heartbeat_age_s"] = round(max(0.0, at - hb), 3)

            # ---- B4 心跳缺失 ----
            hbcfg = self.cfg.block.heartbeat
            if (self.cfg.block.enabled and hbcfg.enabled and
                    not self.is_detector_paused("heartbeat_miss") and self.conn is not None):
                hb = gstore.get_heartbeat(self.conn)
                if hb is not None and (at - hb) > float(hbcfg.miss_factor) * int(hbcfg.interval_s):
                    self._raise_incident(
                        kind="block", subtype="heartbeat_miss", severity="warn",
                        fingerprint="B|heartbeat_miss|guardian",
                        title=f"守护心跳缺失（{sig['heartbeat_age_s']}s）",
                        detail={"age_s": sig["heartbeat_age_s"],
                                "interval_s": hbcfg.interval_s,
                                "miss_factor": hbcfg.miss_factor},
                        at=at, suppress=self.cfg.error.suppress_window_s)
                elif hb is not None:
                    self._resolve_incident_fingerprint(
                        "B|heartbeat_miss|guardian", at)

            # ---- B5 待审积压（跨周期抑制）----
            if self.cfg.block.enabled and not self.is_detector_paused("review_backlog"):
                if sig["need_human"] >= int(self.cfg.block.review_backlog_max):
                    self._b5_periods += 1
                else:
                    self._b5_periods = 0
                if self._b5_periods >= int(self.cfg.block.review_consecutive):
                    self._raise_incident(
                        kind="block", subtype="review_backlog", severity="warn",
                        fingerprint="B|review_backlog|review",
                        title=f"待审积压（need_human={sig['need_human']}）",
                        detail={"need_human": sig["need_human"],
                                "max": self.cfg.block.review_backlog_max,
                                "periods": self._b5_periods},
                        at=at, suppress=self.cfg.error.suppress_window_s)
                elif self._b5_periods == 0:
                    self._resolve_incident_fingerprint(
                        "B|review_backlog|review", at)

            self._sample_count += 1
            # ---- L2 / L3（依赖 hardening 审计/WAL，无数据不伪造）----
            self._detect_audit_loops(at)
            # loop 事件是短生命周期告警：窗口内复发会刷新 last_at，窗口后无复发则收敛。
            self._resolve_expired_loop_incidents(at)
        except Exception:
            self._mark_degraded()
        return dict(sig)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_probe_lock_once`。
    # 目的：B2 锁探测：acquire(False) 成功立即释放；只读不改锁语义。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self.now`、`getattr`、`bool`、`st.acquire`、`st.release`、`float`、`self.is_detector_paused`、`int` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _probe_lock_once(self) -> None:
        """B2 锁探测：acquire(False) 成功立即释放；只读不改锁语义。"""
        at = self.now()
        st = getattr(getattr(self.brain, "store", None), "_lock", None) if self.brain else None
        if st is None:
            return
        acquired = False
        try:
            acquired = bool(st.acquire(False))
        except Exception:
            return
        finally:
            if acquired:
                try:
                    st.release()
                except Exception:
                    pass
        if acquired:
            self._b2["fails"] = 0
            self._b2["first_fail"] = None
            return
        self._b2["fails"] += 1
        if self._b2["first_fail"] is None:
            self._b2["first_fail"] = at
        fails = self._b2["fails"]
        span = at - float(self._b2["first_fail"])
        if (self.cfg.block.enabled and not self.is_detector_paused("lock_hold") and
                fails >= int(self.cfg.block.lock_consecutive)
                and span >= int(self.cfg.block.lock_hold_s)):
            self._raise_incident(
                kind="block", subtype="lock_hold", severity="warn",
                fingerprint="B|lock_hold|store",
                title=f"锁持续占用（连续 {fails} 次 / {span:.0f}s）",
                detail={"consecutive": fails, "span_s": span,
                        "threshold_s": self.cfg.block.lock_hold_s},
                at=at, suppress=self.cfg.error.suppress_window_s)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_probe_engines_once`。
    # 目的：主动探活：只读 HTTP GET；未启用引擎标 not_enabled，不发请求。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `getattr`、`engines.items`、`url.rstrip`、`urllib.request.Request`、`urllib.request.urlopen`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _probe_engines_once(self) -> None:
        """主动探活：只读 HTTP GET；未启用引擎标 not_enabled，不发请求。"""
        result: dict[str, Any] = {}
        cfgobj = getattr(self.brain, "cfg", None) if self.brain is not None else None
        engines = {
            "hindsight": (getattr(cfgobj, "enable_hindsight", False),
                          getattr(cfgobj, "hindsight_url", "")),
            "lore": (getattr(cfgobj, "enable_lore", False),
                     getattr(cfgobj, "lore_url", "")),
            "mos": (getattr(cfgobj, "enable_mos", False),
                    getattr(cfgobj, "mos_url", "")),
        }
        ap = self.cfg.block.active_probe
        for name, (enabled, url) in engines.items():
            if not enabled or not url:
                result[name] = "not_enabled"
                continue
            try:
                # 三个引擎统一暴露 /health；根路径只返回 404，不能代表健康状态。
                probe_url = url.rstrip("/") + "/health"
                req = urllib.request.Request(probe_url, method="GET")
                with urllib.request.urlopen(req, timeout=ap.timeout_ms / 1000.0) as resp:
                    result[name] = f"http_{resp.status}"
            except urllib.error.HTTPError as e:
                result[name] = f"http_{e.code}"
            except Exception as e:
                result[name] = f"error:{type(e).__name__}"
        self._signals["probe"] = result

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_detect_audit_loops`。
    # 目的：L2/L3：从 judge_audit_log / cortex_event_log 读信号；无数据标 insufficient_signal。
    # 输入：实例自身、`at`（float）。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self.is_detector_paused`、`self._audit_anchor_rows`、`int`、`groups.setdefault(anchor, []).append`、`groups.setdefault`、`groups.items`、`len`、`self._raise_incident`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _detect_audit_loops(self, at: float) -> None:
        """L2/L3：从 judge_audit_log / cortex_event_log 读信号；无数据标 insufficient_signal。"""
        if not self.cfg.loop.enabled or self.conn is None:
            return
        # ---- L2 REDISTILL ----
        l2 = self.cfg.loop.redistill
        if l2.enabled and not self.is_detector_paused("redistill"):
            rows = self._audit_anchor_rows("REDISTILL", int(l2.window_s), at)
            available, stats = self._audit_signal_stats(
                "REDISTILL", int(l2.window_s), at)
            self._audit_stats["redistill"] = stats
            self._audit_available["redistill"] = bool(available)
            if rows:
                groups: dict[str, list[float]] = {}
                for anchor, ts in rows:
                    groups.setdefault(anchor, []).append(ts)
                for anchor, times in groups.items():
                    if len(times) >= int(l2.threshold):
                        self._raise_incident(
                            kind="loop", subtype="redistill", severity="warn",
                            fingerprint=f"L|redistill|{anchor}",
                            title=f"REDISTILL 反复（anchor={anchor[:8]}, {len(times)}次）",
                            detail={"anchor_hash": anchor, "count": len(times),
                                    "threshold": l2.threshold},
                            at=at, suppress=self.cfg.loop.suppress_window_s)
                        break
        # ---- L3 NEED_HUMAN ----
        l3 = self.cfg.loop.need_human
        if l3.enabled and not self.is_detector_paused("need_human"):
            rows = self._audit_anchor_rows("NEED_HUMAN", int(l3.window_s), at)
            available, stats = self._audit_signal_stats(
                "NEED_HUMAN", int(l3.window_s), at)
            self._audit_stats["need_human"] = stats
            self._audit_available["need_human"] = bool(available)
            if rows:
                groups = {}
                for anchor, ts in rows:
                    groups.setdefault(anchor, []).append(ts)
                for anchor, times in groups.items():
                    if len(times) >= int(l3.threshold):
                        self._raise_incident(
                            kind="loop", subtype="need_human", severity="warn",
                            fingerprint=f"L|need_human|{anchor}",
                            title=f"NEED_HUMAN 反复（anchor={anchor[:8]}, {len(times)}次）",
                            detail={"anchor_hash": anchor, "count": len(times),
                                    "threshold": l3.threshold},
                            at=at, suppress=self.cfg.loop.suppress_window_s)
                        break

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_audit_signal_stats`。
    # 目的：统计审计信号源是否真实存在，而不仅是最近窗口是否命中。 “最近五分钟没有异常”与“审计表根本不存在”是两种完全不同的状态。 旧实现只要窗口内无行就标 insufficient_signal；本函数额外读取总行数和 最后时间，只要历史上已有该标签的审计，就认为探测器覆盖可用。 输入：标签、窗口秒数和当前时间。 输出：``(是否可用, 可诊断统计)``。 副作用
    # 输入：实例自身、`label`（str）、`window_s`（int）、`at`（float）。
    # 输出：返回类型声明为 `tuple[bool, dict]`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT COUNT(*), MAX(at), SUM(CASE WHEN at>=? THEN 1 ELSE 0 END) FROM judge_audit_log WHERE label=?', (cutoff, label)).fetchone`、`self.conn.execute`、`int`、`float`、`self.conn.execute('SELECT COUNT(*), MAX(at), SUM(CASE WHEN at>=? THEN 1 ELSE 0 END) FROM cortex_event_log WHERE kind=?', (cutoff, kind)).fetchone`、`max`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _audit_signal_stats(self, label: str, window_s: int,
                            at: float) -> tuple[bool, dict]:
        """统计审计信号源是否真实存在，而不仅是最近窗口是否命中。

        “最近五分钟没有异常”与“审计表根本不存在”是两种完全不同的状态。
        旧实现只要窗口内无行就标 insufficient_signal；本函数额外读取总行数和
        最后时间，只要历史上已有该标签的审计，就认为探测器覆盖可用。
        输入：标签、窗口秒数和当前时间。
        输出：``(是否可用, 可诊断统计)``。
        副作用：只读 judge_audit_log 与 cortex_event_log。
        """
        cutoff = at - window_s
        recent = 0
        total = 0
        last_at = None
        try:
            row = self.conn.execute(
                "SELECT COUNT(*), MAX(at), "
                "SUM(CASE WHEN at>=? THEN 1 ELSE 0 END) "
                "FROM judge_audit_log WHERE label=?",
                (cutoff, label)).fetchone()
            total += int(row[0] or 0) if row else 0
            recent += int(row[2] or 0) if row else 0
            if row and row[1] is not None:
                last_at = float(row[1])
        except Exception:
            pass
        try:
            kind = "need_human_added" if label == "NEED_HUMAN" else "anchor_added"
            row = self.conn.execute(
                "SELECT COUNT(*), MAX(at), "
                "SUM(CASE WHEN at>=? THEN 1 ELSE 0 END) "
                "FROM cortex_event_log WHERE kind=?",
                (cutoff, kind)).fetchone()
            total += int(row[0] or 0) if row else 0
            recent += int(row[2] or 0) if row else 0
            if row and row[1] is not None:
                last_at = max(last_at or float(row[1]), float(row[1]))
        except Exception:
            pass
        return total > 0, {
            "recent": recent,
            "total": total,
            "last_at": last_at,
            "window_s": int(window_s),
        }

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_audit_anchor_rows`。
    # 目的：返回 (anchor_hash, at) 列表；judge_audit_log + cortex_event_log 两源合并。
    # 输入：实例自身、`label`（str）、`window_s`（int）、`at`（float）。
    # 输出：返回类型声明为 `list[tuple[str, float]]`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT subject_id, at FROM judge_audit_log WHERE label=? AND at>=?', (label, cutoff)).fetchall`、`self.conn.execute`、`out.append`、`str`、`float`、`self.conn.execute('SELECT payload, at, note FROM cortex_event_log WHERE kind=? AND at>=?', (kind, cutoff)).fetchall`、`isinstance`、`json.loads` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _audit_anchor_rows(self, label: str, window_s: int, at: float) -> list[tuple[str, float]]:
        """返回 (anchor_hash, at) 列表；judge_audit_log + cortex_event_log 两源合并。"""
        out: list[tuple[str, float]] = []
        cutoff = at - window_s
        try:
            for r in self.conn.execute(
                    "SELECT subject_id, at FROM judge_audit_log WHERE label=? AND at>=?",
                    (label, cutoff)).fetchall():
                out.append((str(r[0]), float(r[1])))
        except Exception:
            pass
        try:
            kind = "need_human_added" if label == "NEED_HUMAN" else "anchor_added"
            for r in self.conn.execute(
                    "SELECT payload, at, note FROM cortex_event_log WHERE kind=? AND at>=?",
                    (kind, cutoff)).fetchall():
                payload = {}
                try:
                    payload = json.loads(r[0]) if isinstance(r[0], str) else {}
                except Exception:
                    payload = {}
                decision = str(payload.get("decision", payload.get("verdict", r[2] or "")))
                if label not in decision:
                    continue
                anchor = str(payload.get("anchor_hash", payload.get("digest",
                            _digest(json.dumps(payload, sort_keys=True, default=str)))))
                out.append((anchor, float(r[1])))
        except Exception:
            pass
        return out

    # ---------------- 后台线程（§3.7）----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `start_threads`。
    # 目的：仅 install() 调用；幂等，daemon=True，单一 stop_event。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self._threads_status`、`self._stop.clear`、`int`、`specs.append`、`max`、`threading.Thread`、`t.start`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def start_threads(self) -> dict:
        """启动唯一的守护协调线程。

        语言与运行环境：Python 3.11 多线程 + SQLite 跨进程租约。
        输入：无，使用当前 hub 配置与数据库连接。
        输出：任务启用状态和当前后台主实例信息。
        副作用：启动一个 daemon 线程；数据库连接存在时写入短期后台租约。
        关键实现：每个 MCP 进程只创建一个 coordinator，由它按节拍争抢唯一
        后台租约并执行 heartbeat/probe/lock/sample。相比每个进程固定创建
        四个线程，这能把多会话重复后台工作收敛到一份，同时保留故障接管。
        """
        with self._threads_lock:
            if self._started:
                return self._threads_status()
            self._stop.clear()
            interval = max(2.0, float(self.cfg.block.sample_interval_s))
            t = threading.Thread(
                target=self._coordinator_loop, args=(interval,),
                name="guardian-coordinator", daemon=True)
            self._threads["coordinator"] = t
            t.start()
            self._started = True
        return self._threads_status()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_thread_body`。
    # 目的：封装内部步骤 `_thread_body`，限制实现细节的可见范围
    # 输入：实例自身、`name`（str）、`interval`（float）、`fn`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self._stop.is_set`、`fn`、`self._mark_degraded`、`self._stop.wait`、`max`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：循环处理；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _coordinator_loop(self, interval: float) -> None:
        """按固定节拍争抢后台租约，并由当前主实例执行全部周期任务。

        非主实例每个周期只做一次轻量租约检查；主实例退出后，其他会话会在
        一个采样周期内接管，不依赖新会话重新启动 Codex。
        """
        due = {
            "heartbeat": 0.0,
            "active_probe": 0.0,
            "lock_probe": 0.0,
            "sample_loop": 0.0,
        }
        while not self._stop.is_set():
            at = self.now()
            try:
                if self.conn is None:
                    leader = True
                else:
                    with self._db_lock:
                        leader = gstore.acquire_background_lease(
                            self.conn, self._background_owner,
                            ttl_s=max(30.0, interval * 3.0),
                            pid=os.getpid(), now_fn=self.now_fn)
                self._background_leader = bool(leader)
                if leader:
                    hb = self.cfg.block.heartbeat
                    tasks = (
                        ("heartbeat", at, max(1.0, float(hb.interval_s)),
                         self._heartbeat_loop),
                        ("active_probe", at, interval, self._probe_engines_once),
                        ("lock_probe", at, interval, self._probe_lock_once),
                        ("sample_loop", at, interval, self.sample_signals),
                    )
                    for name, now_at, every, fn in tasks:
                        enabled = (
                            self.cfg.block.enabled and
                            ((name == "heartbeat" and self.cfg.block.heartbeat.enabled) or
                             (name == "active_probe" and self.cfg.block.active_probe.enabled) or
                             (name == "lock_probe" and self.cfg.block.lock_probe) or
                             name == "sample_loop")
                        )
                        if not enabled:
                            continue
                        if now_at >= due[name]:
                            fn()
                            due[name] = now_at + every
                    self._publish_shared_signals()
            except Exception:
                self._mark_degraded()
            self._stop.wait(interval)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_publish_shared_signals`。
    # 目的：把主实例快照写入 op_state，供非主 MCP 会话只读展示。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `dict`、`json.dumps`、`gstore.op_set`、`self._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _publish_shared_signals(self) -> None:
        """把主实例快照写入 op_state，供非主 MCP 会话只读展示。"""
        if self.conn is None:
            return
        try:
            snapshot = dict(self._signals)
            snapshot["audit_sources"] = self._audit_stats
            payload = json.dumps(snapshot, ensure_ascii=False,
                                 sort_keys=True, default=str)
            with self._db_lock:
                gstore.op_set(self.conn, "guardian.signals.snapshot",
                              payload, now_fn=self.now_fn)
        except Exception:
            self._mark_degraded()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_heartbeat_loop`。
    # 目的：封装内部步骤 `_heartbeat_loop`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `gstore.set_heartbeat`、`self._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _heartbeat_loop(self) -> None:
        if self.conn is not None:
            try:
                with self._db_lock:
                    at = gstore.set_heartbeat(self.conn, now_fn=self.now_fn)
                self._signals["heartbeat_age_s"] = 0.0
                self._last_heartbeat = at
            except Exception:
                self._mark_degraded()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stop`。
    # 目的：幂等停止：置位 stop_event 并 join；daemon 兜底，绝不残留线程。
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self._stop.set`、`list`、`self._threads.values`、`self._threads.clear`、`max`、`int`、`t.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后上下文资源管理，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stop(self) -> None:
        """幂等停止：置位 stop_event 并 join；daemon 兜底，绝不残留线程。"""
        # 先停止协调器，防止释放租约后同一线程马上又续租。
        with self._threads_lock:
            self._stop.set()
            threads = list(self._threads.values())
            self._threads.clear()
            self._started = False
        if self.conn is not None and self._background_leader:
            try:
                with self._db_lock:
                    gstore.release_background_lease(
                        self.conn, self._background_owner, now_fn=self.now_fn)
            except Exception:
                self._mark_degraded()
        self._background_leader = False
        timeout = max(2.0, 2.0 * int(self.cfg.block.sample_interval_s))
        for t in threads:
            try:
                t.join(timeout=timeout)
            except Exception:
                pass

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_threads_status`。
    # 目的：封装内部步骤 `_threads_status`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _threads_status(self) -> dict:
        leader = bool(self._background_leader)
        return {
            "coordinator": any(t.is_alive() for t in self._threads.values()),
            "heartbeat": leader and bool(self.cfg.block.enabled and
                                         self.cfg.block.heartbeat.enabled),
            "active_probe": leader and bool(self.cfg.block.enabled and
                                            self.cfg.block.active_probe.enabled),
            "lock_probe": leader and bool(self.cfg.block.enabled and
                                          self.cfg.block.lock_probe),
            "sample_loop": leader and bool(self.cfg.block.enabled),
            "background_leader": leader,
            "background_owner": (self._background_owner if leader else ""),
        }

    # ---------------- 健康 / 查询（供工具层）----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `detector_coverage`。
    # 目的：如实反映每个探测器覆盖：布尔=已开启且有信号；insufficient_signal=无数据。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `bool`、`self.is_detector_paused`、`getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def detector_coverage(self) -> dict:
        """如实反映每个探测器覆盖：布尔=已开启且有信号；insufficient_signal=无数据。"""
        loop = self.cfg.loop
        cov = {
            "error": bool(self.cfg.error.enabled) and not self.is_detector_paused("error"),
            "block": bool(self.cfg.block.enabled),
            "loop.tool_repeat": (bool(loop.enabled and loop.tool_repeat.enabled) and
                                 not self.is_detector_paused("tool_repeat")),
            "loop.duplicate_retry": (bool(loop.enabled and loop.duplicate_retry.enabled) and
                                     not self.is_detector_paused("duplicate_retry")),
            "loop.call_cycle": (bool(loop.enabled and loop.call_cycle.enabled) and
                                not self.is_detector_paused("call_cycle")),
            "loop.redistill": True,
            "loop.need_human": True,
        }
        for key, avail in (("redistill", self._audit_available["redistill"]),
                           ("need_human", self._audit_available["need_human"])):
            on = (loop.enabled and getattr(loop, key).enabled and
                  not self.is_detector_paused(key))
            cov[f"loop.{key}"] = ("insufficient_signal" if (on and not avail) else on)
        return cov

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `incidents`。
    # 目的：实现 `incidents` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `kind`，默认 `'all'`、关键字参数 `state`，默认 `'open'`、关键字参数 `severity_min`，默认 `'info'`、关键字参数 `limit`，默认 `20`、关键字参数 `since`，默认 `None`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `gstore.list_incidents`、`rank.get`、`sorted`、`len`、`self._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def incidents(self, *, kind="all", state="open", severity_min="info",
                  limit=20, since=None) -> dict:
        try:
            if self.conn is not None:
                with self._db_lock:
                    items = gstore.list_incidents(
                        self.conn, kind=kind, state=state,
                        severity_min=severity_min, limit=limit, since=since)
            else:
                rank = gstore.SEVERITY_RANK
                items = [r for r in self._incidents
                         if (kind == "all" or r["kind"] == kind)
                         and (state == "all" or r["state"] == state)
                         and rank.get(r["severity"], 0) >= rank.get(severity_min, 0)
                         and (since is None or r["last_at"] >= since)]
                items = sorted(items, key=lambda r: (r["last_at"], r["id"]), reverse=True)[:limit]
            return {"total": len(items), "items": items, "truncated": len(items) >= limit}
        except Exception:
            self._mark_degraded()
            return {"total": 0, "items": [], "truncated": False}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `health`。
    # 目的：判断系统或组件是否处于健康状态
    # 输入：实例自身。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `self.incidents`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def health(self) -> str:
        open_items = self.incidents(state="open", limit=100)["items"]
        if any(r["severity"] == "critical" for r in open_items):
            return "critical"
        if any(r["severity"] == "warn" for r in open_items):
            return "at_risk"
        return "ok"

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `signals`。
    # 目的：实现 `signals` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def signals(self) -> dict:
        """返回本会话可解释的守护信号。

        后台主实例发布完整快照；非主实例优先展示共享快照，并保留本进程
        同步观测到的调用计数，避免多会话状态各自显示一套过期默认值。
        """
        result = dict(self._signals)
        if self.conn is not None:
            try:
                with self._db_lock:
                    raw = gstore.op_get(self.conn, "guardian.signals.snapshot")
                if raw and not self._background_leader:
                    shared = json.loads(raw)
                    if isinstance(shared, dict):
                        result.update(shared)
            except Exception:
                self._mark_degraded()
        result["background_leader"] = bool(self._background_leader)
        result["background_owner"] = (self._background_owner
                                      if self._background_leader else "")
        return result

    # ---------------- 二次确认 token（进程内存 / TTL / 一次性）----------------

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `issue_confirm`。
    # 目的：实现 `issue_confirm` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `action`（str）、关键字参数 `target`（str）、关键字参数 `params`（dict）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `secrets.token_hex`、`str`、`json.dumps`、`self.now`、`int`、`self._reap_confirms`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def issue_confirm(self, *, action: str, target: str, params: dict) -> str:
        import secrets
        token = secrets.token_hex(16)
        self._confirm_tokens[token] = {
            "action": action, "target": str(target),
            "params": json.dumps(params, sort_keys=True, ensure_ascii=False, default=str),
            "expires": self.now() + int(self.cfg.security.confirm_ttl_s),
        }
        self._reap_confirms()
        return token

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `consume_confirm`。
    # 目的：实现 `consume_confirm` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`token`（str）、关键字参数 `action`（str）、关键字参数 `target`（str）、关键字参数 `params`（dict）。
    # 输出：返回类型声明为 `bool`。
    # 副作用：函数体直接调用 `self._reap_confirms`、`self._confirm_tokens.get`、`str`、`json.dumps`、`float`、`self.now`、`self._confirm_tokens.pop`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def consume_confirm(self, token: str, *, action: str, target: str,
                        params: dict) -> bool:
        self._reap_confirms()
        rec = self._confirm_tokens.get(str(token))
        if rec is None:
            return False
        try:
            if (rec["action"] != action or rec["target"] != str(target) or
                    rec["params"] != json.dumps(params, sort_keys=True,
                                                ensure_ascii=False, default=str)):
                return False
            if float(self.now()) > float(rec["expires"]):
                self._confirm_tokens.pop(str(token), None)
                return False
        except Exception:
            return False
        self._confirm_tokens.pop(str(token), None)   # 一次性
        return True

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_reap_confirms`。
    # 目的：封装内部步骤 `_reap_confirms`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `self.now`、`self._confirm_tokens.items`、`float`、`r.get`、`self._confirm_tokens.pop`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _reap_confirms(self) -> None:
        now = self.now()
        for tok in [t for t, r in self._confirm_tokens.items()
                    if now > float(r.get("expires", 0))]:
            self._confirm_tokens.pop(tok, None)
