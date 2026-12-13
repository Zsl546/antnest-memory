"""守护工具 handler（R1 设计 §4 / §5）。

4 工具：status / incidents / config 只读；action 是唯一写入口。
动作白名单三级：🟢 免确认（仍要 reason）、🟡 二次确认（token/secrets，零 Key 可用）、
🔴 一律拒绝并记审计。所有动作（含拒绝/待确认）写 guard_action_log。

安全边界：只写 guard_* 表与 op_state.guardian.* 键；从不写 memories/outbox/
supersede_log/access_log/obsidian-vault；guard_action 绝不成为绕过门控后门。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：守护工具 handler（R1 设计 §4 / §5）。 4 工具：status / incidents / config 只读；action 是唯一写入口。 动作白名单三级：🟢 免确认（仍要 reason）、🟡 二次确认（token/secrets，零 Key 可用）、 🔴 一律拒绝并记审计。所有动作（含拒绝/待确认）写 guard_action_log。 安全边界：只写 guard_* 表与 op_state.guardian.* 键；从不写 memories/outbo
# 主要实现逻辑：先加载依赖与符号，定义 7 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import math
from typing import Any

from . import guardian_config as gcfg
from . import guardian_store as gstore

# 动作白名单三级
GREEN_ACTIONS = frozenset({"ack_incident", "resolve_incident", "refresh", "clear_counters"})
YELLOW_ACTIONS = frozenset({
    "suppress_tool", "pause_detector", "resume_detector",
    "set_threshold", "set_heartbeat_enabled",
})
RED_ACTIONS = frozenset({
    "purge_memories", "delete_memory", "write_memory", "bypass_gate",
    "drop_outbox", "edit_obsidian", "set_db_path",
    "run_arbitrary_code", "disable_judge_globally",
})

TOOL_NAMES = frozenset({
    "neuro_guard_status", "neuro_guard_incidents",
    "neuro_guard_action", "neuro_guard_config",
})

# config 只读：出现这些内嵌写键时明确拒绝并提示走 action(set_threshold)
_WRITE_INTENT_KEYS = frozenset({
    "params", "threshold", "value", "set_threshold", "action",
    "override", "write", "update",
})


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_audit`。
# 目的：所有动作统一落审计；审计失败也要 fail-safe（返回含 audit_id=0）。
# 输入：`hub`、关键字参数 `action`（str）、关键字参数 `target`（str）、关键字参数 `reason`（str）、关键字参数 `params`（dict）、关键字参数 `result`（dict）、关键字参数 `confirm`（bool），默认 `False`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `gstore.log_action`、`hub._mark_degraded`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _audit(hub, *, action: str, target: str, reason: str, params: dict,
           result: dict, confirm: bool = False) -> dict:
    """所有动作统一落审计；审计失败也要 fail-safe（返回含 audit_id=0）。"""
    aid = 0
    try:
        if hub.conn is not None:
            aid = gstore.log_action(
                hub.conn, action=action, target=target, reason=reason,
                params=params, result=result, confirm=confirm, now_fn=hub.now_fn)
    except Exception:
        hub._mark_degraded()
    return {**result, "audit_id": aid}


# ---------------- 只读工具 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `handle_status`。
# 目的：健康总览（纯只读，不改 guard_* 行数）。signal 用缓存，不触发采样写。
# 输入：`hub`、`args`（dict）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hub.incidents`、`len`、`sum`、`r.get`、`hub.health`、`bool`、`hub.detector_coverage`、`hub._threads_status` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def handle_status(hub, args: dict) -> dict:
    """健康总览（纯只读，不改 guard_* 行数）。signal 用缓存，不触发采样写。"""
    try:
        open_items = hub.incidents(kind="all", state="open", limit=100)["items"]
        counts = {
            "open": len(open_items),
            "warn": sum(1 for r in open_items if r.get("severity") == "warn"),
            "critical": sum(1 for r in open_items if r.get("severity") == "critical"),
        }
        result = {
            "health": hub.health(),
            "install": hub.install,
            "observer_degraded": bool(hub._observer_degraded),
            "detector_coverage": hub.detector_coverage(),
            "threads": hub._threads_status(),
            "diagnosis_mode": "mechanical_rules_only",
            "llm_assisted": False,
            "diagnosis_reasons": {
                "mechanical_rules_only": (
                    "默认不调用外部大模型，避免隐私外发和网络依赖；"
                    "确定性规则负责错误、阻塞和循环判定。"),
                "audit_sources": hub.signals().get("audit_sources", hub._audit_stats),
                "insufficient_signal": (
                    "表示对应审计标签历史上尚无任何记录，无法判断是否发生；"
                    "不是系统故障，也不会伪造健康或异常结论。"),
            },
            "signals": hub.signals(),
            "incidents": counts,
            "config_version": hub.cfg.version,
        }
        if bool(args.get("detail", False)):
            result["recent_incidents"] = hub.incidents(
                kind="all", state="all", limit=3)["items"]
        return result
    except Exception:
        hub._mark_degraded()
        return {"health": "ok", "install": hub.install, "observer_degraded": True,
                "detector_coverage": {}, "threads": {}, "diagnosis_mode":
                "mechanical_rules_only", "llm_assisted": False,
                "signals": {}, "incidents": {"open": 0, "warn": 0, "critical": 0},
                "config_version": hub.cfg.version}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `handle_incidents`。
# 目的：事件列表（查询不改 state）。
# 输入：`hub`、`args`（dict）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hub.incidents`、`str`、`args.get`、`int`、`float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def handle_incidents(hub, args: dict) -> dict:
    """事件列表（查询不改 state）。"""
    return hub.incidents(
        kind=str(args.get("kind", "all")),
        state=str(args.get("state", "open")),
        severity_min=str(args.get("severity_min", "info")),
        limit=int(args.get("limit", 20) or 20),
        since=float(args["since"]) if args.get("since") is not None else None,
    )


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `handle_config`。
# 目的：生效配置快照 + bounds（只读；内嵌写阈值意图被明确拒绝）。
# 输入：`hub`、`args`（dict）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_WRITE_INTENT_KEYS.intersection`、`str`、`args.keys`、`sorted`、`args.get`、`gcfg.get_by_path`、`gcfg.BOUNDS.items`、`k.startswith` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def handle_config(hub, args: dict) -> dict:
    """生效配置快照 + bounds（只读；内嵌写阈值意图被明确拒绝）。"""
    intent = _WRITE_INTENT_KEYS.intersection(str(k) for k in args.keys())
    if intent:
        return {
            "rejected": "read_only_tool",
            "note": "neuro_guard_config 只读；调整阈值请用 neuro_guard_action(set_threshold)",
            "write_intent_keys": sorted(intent),
        }
    try:
        section = args.get("section")
        cfg = hub.cfg
        if section:
            value = gcfg.get_by_path(cfg, str(section))
            sections = {str(section): value} if value is not None else {}
            bounds = {k: v for k, v in gcfg.BOUNDS.items()
                      if k == str(section) or k.startswith(str(section) + ".")}
        else:
            sections = cfg.to_dict()
            bounds = dict(gcfg.BOUNDS)
        return {
            "version": cfg.version,
            "sections": sections,
            "bounds": bounds,
            "note": "调整阈值请用 neuro_guard_action(set_threshold)",
        }
    except Exception:
        hub._mark_degraded()
        return {"version": hub.cfg.version, "sections": {}, "bounds": dict(gcfg.BOUNDS),
                "note": "调整阈值请用 neuro_guard_action(set_threshold)"}


# ---------------- 唯一写入口 ----------------

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_execute_action`。
# 目的：执行白名单内动作；只触碰 guard_* 表 / op_state.guardian.* / 内存状态。
# 输入：`hub`、`action`（str）、`target`（str）、`params`（dict）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hub.now`、`gstore.set_incident_state`、`int`、`hub.sample_signals`、`hub._obs.clear`、`hub._seen.clear`、`hub._b1_consecutive.clear`、`hub.conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _execute_action(hub, action: str, target: str, params: dict) -> dict:
    """执行白名单内动作；只触碰 guard_* 表 / op_state.guardian.* / 内存状态。"""
    cfg = hub.cfg
    now = hub.now()

    if action == "ack_incident":
        try:
            ok = gstore.set_incident_state(hub.conn, int(target), "ack", now_fn=hub.now_fn) \
                if hub.conn is not None else False
        except (ValueError, TypeError):
            ok = False
        return {"applied": ok, "state": "ack", "incident_id": target}

    if action == "resolve_incident":
        try:
            ok = gstore.set_incident_state(hub.conn, int(target), "resolved", now_fn=hub.now_fn) \
                if hub.conn is not None else False
        except (ValueError, TypeError):
            ok = False
        return {"applied": ok, "state": "resolved", "incident_id": target}

    if action == "refresh":
        sig = hub.sample_signals()
        return {"applied": True, "signals": sig}

    if action == "clear_counters":
        hub._obs.clear()
        hub._seen.clear()
        hub._b1_consecutive.clear()
        hub._b2 = {"fails": 0, "first_fail": None}
        hub._b5_periods = 0
        hub._signals["calls_total"] = 0
        hub._signals["calls_error"] = 0
        if hub.conn is not None:
            try:
                hub.conn.execute("DELETE FROM guard_call_log")
                hub.conn.commit()
            except Exception:
                pass
        return {"applied": True, "cleared": ["observations", "counters", "guard_call_log"]}

    if action == "suppress_tool":
        tool = str(params.get("tool") or target)
        hub._suppressed_tools.add(tool)
        ttl = int(cfg.error.suppress_window_s)
        return {"applied": True, "tool": tool, "suppress_ttl_s": ttl,
                "note": "仅抑制循环检测，不影响业务调用"}

    if action == "pause_detector":
        name = str(params.get("detector") or target)
        hub._paused_detectors.add(name)
        return {"applied": True, "detector": name, "paused": True}

    if action == "resume_detector":
        name = str(params.get("detector") or target)
        hub._paused_detectors.discard(name)
        return {"applied": True, "detector": name, "paused": False}

    if action == "set_heartbeat_enabled":
        enabled = params.get("enabled", target if isinstance(target, bool) else True)
        enabled = bool(enabled)
        cfg.block.heartbeat.enabled = enabled
        if hub.conn is not None:
            gstore.op_set(hub.conn, "guardian.override.block.heartbeat.enabled",
                          enabled, now_fn=hub.now_fn)
        return {"applied": True, "heartbeat_enabled": enabled}

    if action == "set_threshold":
        key = str(params.get("key") or target or "")
        value = params.get("value", params.get("threshold"))
        # key 必须是已知可调阈值
        if key not in gcfg.BOUNDS and key not in gcfg.BOOL_KEYS:
            return {"rejected": "threshold_out_of_bounds", "key": key,
                    "reason": "未知阈值键或不允许运行时调整"}
        # 布尔开关
        if key in gcfg.BOOL_KEYS:
            if not isinstance(value, bool):
                return {"rejected": "threshold_out_of_bounds", "key": key,
                        "reason": "该开关仅接受布尔值"}
            old = gcfg.get_by_path(cfg, key)
            gcfg.set_by_path(cfg, key, value)
            if hub.conn is not None:
                gstore.op_set(hub.conn, "guardian.override." + key, value,
                              now_fn=hub.now_fn)
            return {"applied": True, "key": key, "old": old, "new": value}
        # 数值阈值：非数字 / NaN / 越界一律拒绝
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return {"rejected": "threshold_out_of_bounds", "key": key,
                    "reason": "阈值必须为数字"}
        value = float(value)
        if math.isnan(value) or math.isinf(value):
            return {"rejected": "threshold_out_of_bounds", "key": key,
                    "reason": "阈值必须为有限数字"}
        lo, hi = gcfg.BOUNDS[key]
        if value < float(lo) or value > float(hi):
            return {"rejected": "threshold_out_of_bounds", "key": key,
                    "reason": f"允许范围 [{lo}, {hi}]", "bounds": [lo, hi]}
        old = gcfg.get_by_path(cfg, key)
        # 整数型阈值保持 int（sample_rate 保持 float）
        if key != "observer.sample_rate" and float(value).is_integer():
            value = int(value)
        gcfg.set_by_path(cfg, key, value)
        # 环形缓冲容量变更时同步 deque.maxlen（不影响已有观测）
        if key == "observer.max_call_log":
            hub._obs = __import__("collections").deque(maxlen=int(value))
        persisted = False
        if hub.conn is not None:
            gstore.op_set(hub.conn, "guardian.override." + key, value,
                          now_fn=hub.now_fn)
            persisted = True
        return {"applied": True, "key": key, "old": old, "new": value,
                "persisted": persisted, "bounds": [lo, hi]}

    return {"rejected": "action_not_in_whitelist", "action": action}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `handle_action`。
# 目的：唯一写入口：白名单校验 + reason + 二次确认 + 审计。
# 输入：`hub`、`args`（dict）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `str`、`args.get`、`isinstance`、`_audit`、`reason.strip`、`_execute_action`、`hub.issue_confirm`、`hub.consume_confirm`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def handle_action(hub, args: dict) -> dict:
    """唯一写入口：白名单校验 + reason + 二次确认 + 审计。"""
    action = str(args.get("action", "") or "")
    target = str(args.get("target", "") or "")
    reason = str(args.get("reason", "") or "")
    confirm = args.get("confirm", False)
    params = args.get("params") or {}
    if not isinstance(params, dict):
        params = {}

    # 🔴 一律拒绝（无二次确认机会），记审计
    if action in RED_ACTIONS:
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params,
                      result={"rejected": "action_not_in_whitelist", "action": action,
                              "reason_detail": "危险动作，守护系统绝不允许绕过安全边界"})

    # 未知动作同样拒绝
    if action not in GREEN_ACTIONS and action not in YELLOW_ACTIONS:
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params,
                      result={"rejected": "action_not_in_whitelist", "action": action})

    # reason 必填（🟢 也要）
    if hub.cfg.security.require_reason and not reason.strip():
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params,
                      result={"rejected": "reason_required", "action": action})

    # 🟢 免确认
    if action in GREEN_ACTIONS:
        result = _execute_action(hub, action, target, params)
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params, result=result, confirm=False)

    # 🟡 二次确认：第一段发 token（零 Key 可用），第二段带 token 执行
    if confirm is False or confirm is None or confirm == "":
        token = hub.issue_confirm(action=action, target=target, params=params)
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params,
                      result={"confirm_required": True, "token": token,
                              "expires_in_s": hub.cfg.security.confirm_ttl_s,
                              "action": action})

    if isinstance(confirm, str):
        if not hub.consume_confirm(confirm, action=action, target=target, params=params):
            return _audit(hub, action=action, target=target, reason=reason,
                          params=params,
                          result={"rejected": "bad_confirm", "action": action,
                                  "reason_detail": "token 过期/复用/参数不符"})
        result = _execute_action(hub, action, target, params)
        return _audit(hub, action=action, target=target, reason=reason,
                      params=params, result=result, confirm=True)

    # confirm=true（布尔）等非法形式：必须走 token
    return _audit(hub, action=action, target=target, reason=reason,
                  params=params,
                  result={"rejected": "bad_confirm", "action": action,
                          "reason_detail": "二次确认必须携带 token"})


HANDLERS = {
    "neuro_guard_status": handle_status,
    "neuro_guard_incidents": handle_incidents,
    "neuro_guard_action": handle_action,
    "neuro_guard_config": handle_config,
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `dispatch_guardian`。
# 目的：命中守护工具返回 JSON 字符串；非守护工具返回 None（交原 dispatch）。 G8-1：守护工具的 conn 访问全部在 hub._db_lock 下串行化，避免与 observe / 后台守护线程在同一 conn 上并发 execute/commit（RLock 可重入，内部 sample_signals/incidents 的加锁不会死锁）。
# 输入：`hub`、`name`（str）、`args`（dict）。
# 输出：返回类型声明为 `str | None`。
# 副作用：函数体直接调用 `HANDLERS.get`、`json.dumps`、`handler`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def dispatch_guardian(hub, name: str, args: dict) -> str | None:
    """命中守护工具返回 JSON 字符串；非守护工具返回 None（交原 dispatch）。

    G8-1：守护工具的 conn 访问全部在 hub._db_lock 下串行化，避免与 observe /
    后台守护线程在同一 conn 上并发 execute/commit（RLock 可重入，内部
    sample_signals/incidents 的加锁不会死锁）。非守护工具不持锁，零开销。
    """
    handler = HANDLERS.get(name)
    if handler is None:
        return None
    with hub._db_lock:
        return json.dumps(handler(hub, args or {}), ensure_ascii=False, default=str)
