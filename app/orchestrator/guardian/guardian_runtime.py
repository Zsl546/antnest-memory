"""组合根（composition root）—— 守护系统唯一装配入口（R1 §2.4 / §6）。

install()：建唯一 hub → 注入源码埋点(set_observer) → 置 runtime_observer_active=True
（运行时装配成为权威观察者）→ 追加 4 TOOLS → 装饰 dispatch（最外层）→ 启动后台线程。
uninstall()：置标志 False → 停线程 → 精确还原 dispatch/TOOLS 对象 → clear_observer。

铁律：
  - 幂等：重复 install 不重复建 hub / 起线程；uninstall 可重复调用。
  - fail-safe：任何装配异常 → 逐字还原原 dispatch/TOOLS/observer，hub.install=fail_safe，
    源码埋点因 runtime_observer_active=False 自动兜底观测，业务返回不变。
  - 零污染：conn 显式注入 > 配置路径 > 原 brain.store.conn；皆空则纯内存降级，
    绝不默认写 data/ 或 ~/.neuro-brain。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：组合根（composition root）—— 守护系统唯一装配入口（R1 §2.4 / §6）。 install()：建唯一 hub → 注入源码埋点(set_observer) → 置 runtime_observer_active=True （运行时装配成为权威观察者）→ 追加 4 TOOLS → 装饰 dispatch（最外层）→ 启动后台线程。 uninstall()：置标志 False → 停线程 → 精确还原 dispatch/TOOLS 对象 → clear_
# 主要实现逻辑：先加载依赖与符号，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import functools
import json
from typing import Any

from . import guardian_store as gstore
from .guardian_config import GuardianConfig, clock, load_config, resolve_db_path
from .guardian_core import GuardianHub
from .guardian_tools import TOOL_NAMES, dispatch_guardian

_STATE: dict[str, Any] = {}      # install/uninstall 幂等状态（进程级单例）
HUB: GuardianHub | None = None   # 当前 hub（测试可读取）
ORIG_DISPATCH = None             # install 前的 dispatch 函数对象（源码埋点版）


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_is_error_result`。
# 目的：判定工具返回是否真失败：只看**顶层** error 键。 【档0修复】原实现用 '"error" in result_str' 做子串匹配，业务返回体里 嵌套的 "error": ""（如 ClaimResult 默认字段、errors 空列表）会被误判为 工具失败，导致 neuro_get_guidance 每调用一次就产生一条假 incident。
# 输入：`text`（Any）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `isinstance`、`json.loads`、`bool`、`obj.get`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _is_error_result(text: Any) -> bool:
    """判定工具返回是否真失败：只看**顶层** error 键。

    【档0修复】原实现用 '"error" in result_str' 做子串匹配，业务返回体里
    嵌套的 "error": ""（如 ClaimResult 默认字段、errors 空列表）会被误判为
    工具失败，导致 neuro_get_guidance 每调用一次就产生一条假 incident。
    """
    if not isinstance(text, str):
        return False
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return '"error"' in text
    if not isinstance(obj, dict) or "error" not in obj:
        return False
    return bool(obj.get("error")) or len(obj) == 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_build_tools`。
# 目的：4 个守护工具 Schema（与既有 7 工具并列暴露）。
# 输入：`mcp`。
# 输出：返回类型声明为 `list`。
# 副作用：函数体直接调用 `getattr`、`Tool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _build_tools(mcp) -> list:
    """4 个守护工具 Schema（与既有 7 工具并列暴露）。"""
    Tool = getattr(mcp, "Tool")
    return [
        Tool(name="neuro_guard_status", description=(
            "守护系统健康总览：健康等级/探测器覆盖/信号快照/线程状态（只读，正向拉取）。"),
            inputSchema={"type": "object", "properties": {
                "detail": {"type": "boolean", "description": "是否附带最近 incident（默认 false）"},
                "since": {"type": "number", "description": "仅统计该时间之后的信号（可选）"},
            }}),
        Tool(name="neuro_guard_incidents", description=(
            "查询错误/阻塞/循环事件（只读；查询不改事件状态）。"),
            inputSchema={"type": "object", "properties": {
                "kind": {"type": "string", "enum": ["error", "block", "loop", "all"],
                         "description": "事件类型，默认 all"},
                "state": {"type": "string",
                          "enum": ["open", "ack", "resolved", "suppressed", "all"],
                          "description": "事件状态，默认 open"},
                "severity_min": {"type": "string", "enum": ["info", "warn", "critical"],
                                 "description": "最低严重级，默认 info"},
                "limit": {"type": "integer", "description": "返回条数，默认 20，上限 100"},
                "since": {"type": "number", "description": "仅返回该时间之后更新的事件"},
            }}),
        Tool(name="neuro_guard_action", description=(
            "守护处置唯一写入口（白名单+二次确认+全程审计）。危险动作会被拒绝并记审计；"
            "🟡 级动作需两次调用完成确认（reason 必填）。"),
            inputSchema={"type": "object", "properties": {
                "action": {"type": "string", "description": "白名单动作名"},
                "target": {"type": "string", "description": "目标（incident id / 工具名 / 探测器名）"},
                "reason": {"type": "string", "description": "处置原因（必填）"},
                "confirm": {"description": "false=申请 token；token 字符串=确认执行"},
                "params": {"type": "object", "description": "动作参数（如 set_threshold 的 key/value）"},
            }, "required": ["action", "reason"]}),
        Tool(name="neuro_guard_config", description=(
            "查看守护生效配置与阈值安全边界（只读；调整阈值请用 neuro_guard_action(set_threshold)）。"),
            inputSchema={"type": "object", "properties": {
                "section": {"type": "string", "description": "可选：只看某个配置段/阈值键"},
            }}),
    ]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_resolve_conn`。
# 目的：封装内部步骤 `_resolve_conn`，限制实现细节的可见范围
# 输入：`mcp`、`cfg`（GuardianConfig）、`conn`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `resolve_db_path`、`sqlite3.connect`、`getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _resolve_conn(mcp, cfg: GuardianConfig, conn):
    if conn is not None:
        return conn
    path = resolve_db_path(None, cfg)
    if path:
        import sqlite3
        c = sqlite3.connect(path, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c
    brain = getattr(mcp, "brain", None)
    store = getattr(brain, "store", None)
    return getattr(store, "conn", None)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `install`。
# 目的：装配守护路径；幂等。force_observer 保留以兼容测试注入（默认 True）。
# 输入：`mcp_module`，默认 `None`、关键字参数 `cfg`，默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `conn`，默认 `None`、关键字参数 `force_observer`（bool），默认 `True`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`bool`、`__import__`、`getattr`、`_resolve_conn`、`clock`、`GuardianHub`、`gstore.create_tables` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def install(mcp_module=None, *, cfg=None, now_fn=None, conn=None,
            force_observer: bool = True) -> dict:
    """装配守护路径；幂等。force_observer 保留以兼容测试注入（默认 True）。"""
    global HUB, ORIG_DISPATCH
    if _STATE:
        return {"installed": True, "reason": "已安装（幂等，未重复装配）",
                "idempotent": True, "install": "active"}

    cfg = cfg if cfg is not None else load_config()
    result: dict[str, Any] = {
        "installed": False, "reason": "", "enabled": bool(cfg.enabled),
        "install": "inert",
    }
    if not cfg.enabled:
        result["reason"] = "guardian.enabled=false，未装配（行为逐字不变）"
        return result

    mcp = mcp_module if mcp_module is not None else __import__(
        "orchestrator.mcp_server", fromlist=["dispatch"])
    orig_dispatch = getattr(mcp, "dispatch")
    orig_tools = getattr(mcp, "TOOLS")
    hub = None
    try:
        c = _resolve_conn(mcp, cfg, conn)
        nf = clock(now_fn)
        brain = getattr(mcp, "brain", None)
        # 先建 hub：即使随后建表失败进入 fail-safe，也有 hub 可供源码埋点兜底观测
        hub = GuardianHub(cfg=cfg, conn=c, now_fn=nf, brain=brain)
        if c is not None:
            gstore.create_tables(c)

        # ① 注入同一 hub 到源码埋点（仲裁标志才有效）② 运行时成为权威观察者
        mcp.set_observer(hub)
        hub.runtime_observer_active = True

        # ③ 追加 4 TOOLS（新列表对象；uninstall 精确还原原列表对象）
        mcp.TOOLS = list(orig_tools) + _build_tools(mcp)

        # ④ 装饰 dispatch（最外层）
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_runtime_wrapped`。
        # 目的：封装内部步骤 `_runtime_wrapped`，限制实现细节的可见范围
        # 输入：`name`、`args`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `dispatch_guardian`、`hub.enter_call`、`hub.now`、`orig_dispatch`、`_is_error_result`、`hub.observe`、`hub.exit_call`、`functools.wraps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        @functools.wraps(orig_dispatch)
        def _runtime_wrapped(name, args):
            a = args or {}
            # 守护工具自身不观测（只读工具零 guard_* 写；且不参与循环检测）
            guard_text = dispatch_guardian(hub, name, a)
            if guard_text is not None:
                return guard_text
            token = hub.enter_call()
            t0 = hub.now()
            result_val = None
            exc = None
            try:
                result_val = orig_dispatch(name, a)
                return result_val
            except Exception as e:
                exc = e
                raise                      # 原始异常原样抛出，传播语义不变
            finally:
                try:
                    outcome = ("error" if (exc is not None or
                               _is_error_result(result_val))
                               else "ok")
                    hub.observe(tool=name, args=a, latency_ms=hub.now() - t0,
                                outcome=outcome, exc=exc, source="runtime")
                except Exception:
                    pass                   # 观测异常 fail-safe
                finally:
                    hub.exit_call(token)

        mcp.dispatch = _runtime_wrapped

        # ⑤ 启后台线程（唯一创建点；daemon + stop_event）
        threads = hub.start_threads()
        hub.install = "active"

        _STATE.update({"mcp": mcp, "dispatch": orig_dispatch,
                       "tools": orig_tools, "hub": hub, "cfg": cfg})
        HUB = hub
        ORIG_DISPATCH = orig_dispatch
        result.update({
            "installed": True, "install": "active",
            "reason": "守护路径装配成功（运行时装配 + 源码埋点双保险）",
            "tools_added": sorted(TOOL_NAMES), "threads": threads,
            "persistence": "sqlite" if c is not None else "memory_only",
        })
        return result
    except Exception as e:  # fail-safe：先逐字回退状态，再清理线程（顺序不可颠倒）
        # ① 状态还原必须最先做，且各自独立吞异常，绝不被后续清理失败阻断。
        # 注意：装配失败时「保留 observer + 标志 False」= 源码埋点自动兜底观测（§2.4 层 1），
        # 与正常 uninstall（清 observer，未装守护零行为）语义不同。
        for restore in (
            lambda: setattr(mcp, "dispatch", orig_dispatch),
            lambda: setattr(mcp, "TOOLS", orig_tools),
        ):
            try:
                restore()
            except Exception:
                pass
        # ② 线程/标志清理（保留 observer，源码埋点以此 hub 兜底观测）
        if hub is not None:
            try:
                hub.runtime_observer_active = False
            except Exception:
                pass
            try:
                mcp.set_observer(hub)
            except Exception:
                pass
            try:
                hub.stop()
            except Exception:
                pass
            hub.install = "fail_safe"
        _STATE.clear()
        HUB = hub
        result.update({"install": "fail_safe",
                       "reason": f"装配异常已回退: {type(e).__name__}: {str(e)[:160]}"})
        return result


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `uninstall`。
# 目的：幂等卸载：还原 dispatch/TOOLS 对象身份，停线程，清 observer。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hub.stop`、`mcp.clear_observer`、`_STATE.clear`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def uninstall() -> dict:
    """幂等卸载：还原 dispatch/TOOLS 对象身份，停线程，清 observer。"""
    global HUB, ORIG_DISPATCH
    if not _STATE:
        return {"uninstalled": False, "reason": "未安装或已卸载（幂等）"}
    mcp = _STATE["mcp"]
    hub = _STATE["hub"]
    try:
        hub.runtime_observer_active = False
        hub.stop()
        mcp.dispatch = _STATE["dispatch"]
        mcp.TOOLS = _STATE["tools"]
        mcp.clear_observer()
        hub.install = "inert"
        _STATE.clear()
        HUB = None
        ORIG_DISPATCH = None
        return {"uninstalled": True, "reason": "已精确还原 dispatch/TOOLS 与源码埋点"}
    except Exception as e:
        return {"uninstalled": False,
                "reason": f"卸载异常: {type(e).__name__}: {str(e)[:160]}"}
