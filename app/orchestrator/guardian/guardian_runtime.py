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
