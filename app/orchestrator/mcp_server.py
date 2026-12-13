"""MCP Server：把 NeuroBrain 暴露给 Codex 的单一记忆入口。

设计要点：Codex 只看到 neuro_* 这几个工具，而不是五个引擎各自的工具。
所有去重/门控/降噪/分层都在 brain 内部完成——这正是解决「功能重叠+噪音污染」的关键。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：MCP Server：把 NeuroBrain 暴露给 Codex 的单一记忆入口。 设计要点：Codex 只看到 neuro_* 这几个工具，而不是五个引擎各自的工具。 所有去重/门控/降噪/分层都在 brain 内部完成——这正是解决「功能重叠+噪音污染」的关键。
# 主要实现逻辑：先加载依赖与符号，定义 8 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import asyncio
import functools  # 【R1 守护系统·最小埋点 P1】仅用于 @wraps 保留 dispatch 元信息
import json

try:
    from mcp import types
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import TextContent, Tool
    HAS_MCP = True
except ImportError:
    HAS_MCP = False
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `Tool`。
    # 目的：实现 `Tool` 对应的单一职责，供模块内或外部调用
    # 输入：额外关键字参数 `**kwargs`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def Tool(**kwargs):  # 占位，保证无 SDK 时模块可导入、dispatch 可测试
        return kwargs

from .brain import NeuroBrain

brain = NeuroBrain()

# 【R1 守护系统·最小埋点 P2】模块级观察者槽位：未装守护恒为 None。
# 与 guardian_runtime.install() 共享同一 hub 实例，仲裁标志才有效（§2.4）。
_guardian_hub = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `set_observer`。
# 目的：由 guardian_runtime.install() 注入唯一 hub（仅赋值全局，不碰业务）。
# 输入：`hub`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def set_observer(hub):
    """由 guardian_runtime.install() 注入唯一 hub（仅赋值全局，不碰业务）。"""
    global _guardian_hub
    _guardian_hub = hub


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `clear_observer`。
# 目的：由 guardian_runtime.uninstall() 清除观察者（仅赋值全局）。
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def clear_observer():
    """由 guardian_runtime.uninstall() 清除观察者（仅赋值全局）。"""
    global _guardian_hub
    _guardian_hub = None


TOOLS = [
    Tool(name="neuro_remember", description=(
        "写入一条记忆到统一大脑。自动执行质量门控、语义去重、分类与分层路由——"
        "同一事实只存一次，噪音内容自动拦截。返回 stored/duplicate/rejected。"),
        inputSchema={
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "记忆内容"},
                "mem_type": {"type": "string", "description": "可选类型: fact/decision/preference/skill/entity/temporal/summary/feedback"},
                "importance": {"type": "number", "description": "重要性 0-2，默认 1.0"},
            },
            "required": ["content"],
        }),
    Tool(name="neuro_recall", description=(
        "检索记忆。多源召回经 RRF 融合、时间衰减与低分过滤后返回，"
        "避免多工具结果冲突与陈旧记忆污染。"),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "查询"},
                "top_k": {"type": "integer", "description": "返回条数，默认 12"},
            },
            "required": ["query"],
        }),
    Tool(name="neuro_correct", description=(
        "用新事实修正旧记忆。旧记忆标记为 superseded 并保留审计链，绝不物理删除。"),
        inputSchema={
            "type": "object",
            "properties": {
                "old_id": {"type": "integer", "description": "被修正的记忆 id"},
                "new_content": {"type": "string", "description": "新的正确内容"},
                "reason": {"type": "string", "description": "修正原因"},
            },
            "required": ["old_id", "new_content"],
        }),
    Tool(name="neuro_status", description="查看大脑状态：引擎启用情况、记忆统计、是否降级模式。",
        inputSchema={"type": "object", "properties": {}}),
    # 【纯加法·批次9】codex 输出回写 + 正向流拉取（不改现有 4 工具）
    Tool(name="neuro_submit_output", description=(
        "回写 codex 的完整输出：先落项目库+提炼摘要，再经总大脑默认审核；"
        "处理不了/高危类目升级人终审。返回三向同步回执(storage/summary/review)。"),
        inputSchema={
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "codex 完整输出正文"},
                "project": {"type": "string", "description": "项目 slug；缺省走 default"},
                "mem_type": {"type": "string", "description": "输出类型，驱动风险分级: process_log/code_artifact/fact/decision/conclusion/commitment"},
                "submit_to_curated": {"type": "boolean", "description": "是否申请提交全局精选层；true 触发人审(PROMOTE)"},
                "task_ref": {"type": "string", "description": "原始任务文本/锚点，作为 judge 判定上下文与幂等键组成"},
            },
            "required": ["content"],
        }),
    Tool(name="neuro_get_guidance", description=(
        "正向拉取决策支撑（无推送）：内部调总大脑 cycle_a_with_projects 返回项目/环境记忆支撑，"
        "codex 执行中可随时按需拉取。"),
        inputSchema={
            "type": "object",
            "properties": {"task": {"type": "string", "description": "当前任务文本"}},
            "required": ["task"],
        }),
    # 【纯加法·R1 用户资料入库】第 7 个工具：确定性保守拆条 + 逐条既有写入链
    # + 按 project 落项目库（user:// provenance，免 judge）+ provenance 独立表。
    Tool(name="neuro_ingest", description=(
        "用户主动提供的资料入库：确定性保守拆条为'一条一事实'后逐条走既有写入链"
        "（QualityGate 门控 + Deduper 去重 + 分类分层 + 落通用记忆库），并按 project 落项目库"
        "（source_url 标注 user 来源，免 judge/不进待审队列），provenance 持久化到独立表；"
        "返回 stored/duplicate/rejected 计数 + 三向回执(project_sync/summary/review) + provenance 结果，"
        "不回传全文。codex 自产输出请用 neuro_submit_output。"),
        inputSchema={
            "type": "object",
            "properties": {
                "items": {"type": "array", "items": {"type": "string"},
                          "description": "已拆好的事实列表（推荐；与 content 二选一，同时给以 items 优先）"},
                "content": {"type": "string", "description": "未拆原文；工具做确定性保守拆条"},
                "mem_type": {"type": "string",
                             "description": "可选，8 类统一标注；不传则逐条自动分类"},
                "importance": {"type": "number", "description": "重要性 0-2，默认 1.0"},
                "project": {"type": "string",
                            "description": "项目 slug；指定则同时落项目库，缺省/未声明则仅通用库并在回执说明"},
                "source": {"type": "string", "description": "来源标注，默认 user；写入 provenance"},
                "max_items": {"type": "integer", "description": "单批条数上限，默认 200，硬上限 500"},
            },
            "required": [],   # items 与 content 至少其一；运行期校验，二者皆空返回 error
        }),
]


# 【纯加法】OutputBridge 惰性单例：import 时不构造，避免 import 期触碰生产库；
# 测试可直接赋值 mcp_server.bridge 注入临时实例（依赖注入）。
bridge = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_get_bridge`。
# 目的：封装内部步骤 `_get_bridge`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_os.path.join`、`_os.path.dirname`、`_os.path.abspath`、`ProjectBrainRegistry.from_projects_yaml`、`build_production_judges`、`ProjectAwareCortex`、`load_functional_hub_config`、`OutputBridge` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _get_bridge():
    global bridge
    if bridge is None:
        import os as _os
        from .output_bridge import OutputBridge
        from .project_cortex import ProjectAwareCortex
        from .project_brain_registry import ProjectBrainRegistry
        from .functional_hub_config import load_config as load_functional_hub_config
        from .judge_factory import build_production_judges
        from .cycle_b_runtime import record_cycle_b_event
        cfg_dir = _os.path.join(_os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__))), "config")
        reg = ProjectBrainRegistry.from_projects_yaml(
            _os.path.join(cfg_dir, "projects.yaml"))
        judges = build_production_judges(brain.store.conn)
        cortex = ProjectAwareCortex(
            hub_cfg=load_functional_hub_config(), registry=reg,
            judge=judges.cortex_judge)
        bridge = OutputBridge(
            cortex,
            kb_factory=lambda slug: reg.make_brain(slug),
            judge=judges.output_judge,
            cycle_b_observer=lambda payload: record_cycle_b_event(brain, payload),
        )
    return bridge


# 【纯加法·R1】neuro_ingest 的项目库工厂：惰性构造，与 _get_bridge() 同构；
# 复用 ProjectBrainRegistry.from_projects_yaml(...).make_brain，不 import OutputBridge。
# 测试可直接 UserIngestService(brain, kb_factory=fake) 注入，无需触碰本函数。
_kb_factory = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_get_kb_factory`。
# 目的：封装内部步骤 `_get_kb_factory`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_os.path.join`、`_os.path.dirname`、`_os.path.abspath`、`ProjectBrainRegistry.from_projects_yaml`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _get_kb_factory():
    global _kb_factory
    if _kb_factory is None:
        import os as _os
        from .project_brain_registry import ProjectBrainRegistry
        cfg_dir = _os.path.join(_os.path.dirname(_os.path.dirname(
            _os.path.abspath(__file__))), "config")
        reg = ProjectBrainRegistry.from_projects_yaml(
            _os.path.join(cfg_dir, "projects.yaml"))
        _kb_factory = reg.make_brain
    return _kb_factory


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_dispatch_failed`。
# 目的：只看顶层 error 键，避免业务返回体里嵌套的 "error": "" 被误判为工具失败。
# 输入：`result`、`exc`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `isinstance`、`json.loads`、`bool`、`obj.get`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _dispatch_failed(result, exc) -> bool:
    """只看顶层 error 键，避免业务返回体里嵌套的 "error": "" 被误判为工具失败。"""
    if exc is not None:
        return True
    if not isinstance(result, str):
        return False
    try:
        obj = json.loads(result)
    except (ValueError, TypeError):
        return '"error"' in result
    if not isinstance(obj, dict) or "error" not in obj:
        return False
    return bool(obj.get("error")) or len(obj) == 1


# 【R1 守护系统·最小埋点 P3】通用观测装饰器：单探针，不进入任何业务分支。
# 未装守护时判空直返（逐字等价原函数）；观测代码异常全吞，绝不影响返回/异常语义。
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_guard_observed`。
# 目的：封装内部步骤 `_guard_observed`，限制实现细节的可见范围
# 输入：`func`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _guard_observed(func):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `wrapped`。
    # 目的：实现 `wrapped` 对应的单一职责，供模块内或外部调用
    # 输入：`name`、`args`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `func`、`hub.now`、`_dispatch_failed`、`hub.observe`、`functools.wraps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @functools.wraps(func)
    def wrapped(name, args):
        hub = _guardian_hub
        if hub is None:                       # 零开销快路径：未装守护逐字直调
            return func(name, args)
        t0 = hub.now()
        result = None
        exc = None
        try:
            result = func(name, args)
            return result
        except Exception as e:                # 原始异常在 _call_tool 吞之前先捕获
            exc = e
            raise                             # 异常传播逐字不变
        finally:
            try:
                if not hub.runtime_observer_active:   # 仲裁：装配在时埋点让位
                    outcome = "error" if _dispatch_failed(result, exc) else "ok"
                    hub.observe(tool=name, args=args, latency_ms=hub.now() - t0,
                                outcome=outcome, exc=exc, source="instrumented")
            except Exception:                 # 观测异常 fail-safe：绝不影响业务
                pass
    return wrapped


# 【R1 守护系统·最小埋点 P4】仅此一行装饰；7 分支与 _call_tool 逐字不动（P5/P6）。
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `dispatch`。
# 目的：把已判定任务分发到具体执行方
# 输入：`name`（str）、`args`（dict）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `check_before_write`、`brain.remember`、`args.get`、`json.dumps`、`brain.recall`、`merge_cortex`、`rerank_at_exit`、`cap_results` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@_guard_observed
def dispatch(name: str, args: dict) -> str:
    if name == "neuro_remember":
        # [批次8] 可选软约束钩子：默认关闭，开启时也只附加提醒、不阻止写入
        try:
            from .hooks import check_before_write
            warning = check_before_write(brain, args["content"])
        except Exception:
            warning = None
        r = brain.remember(args["content"], mem_type=args.get("mem_type"),
                           importance=args.get("importance", 1.0))
        payload = r.__dict__
        if warning:
            payload = {**payload, "warning": warning}
        return json.dumps(payload, ensure_ascii=False)
    if name == "neuro_recall":
        hits = brain.recall(args["query"], args.get("top_k"))
        # 【档0·通电】循环 A 广播→呈递→验签→RRF，再把 A4 重排移到融合出口。
        # 任一环节异常均回退主库结果，绝不阻塞 Codex 召回。
        try:
            from .hub_runtime import merge_cortex, rerank_at_exit
            hits = merge_cortex(args["query"], hits,
                                args.get("top_k"), brain=brain)
            hits = rerank_at_exit(brain, hits)
        except Exception:
            pass
        # [批次5] token 预算闸门：在注入 Codex 的出口按预算裁剪，不改 brain.recall
        try:
            from .budget import cap_results
            hits, _meta = cap_results(hits, brain.cfg.fusion.token_budget)
        except Exception:
            pass
        return json.dumps(hits, ensure_ascii=False)
    if name == "neuro_correct":
        r = brain.correct(args["old_id"], args["new_content"], args.get("reason", ""))
        # 【档0】反馈闭环：显式纠正旧记忆 = 一条真实 not_useful 信号，喂给 A4。
        if getattr(r, "status", None) == "stored":
            try:
                from .hub_runtime import record_correction_feedback
                record_correction_feedback(brain, args["old_id"])
            except Exception:
                pass
        return json.dumps(r.__dict__, ensure_ascii=False)
    if name == "neuro_status":
        return json.dumps(brain.status(), ensure_ascii=False)
    # 【纯加法·批次9】新工具分支：追加在现有 4 分支之后，不改任何现有分支
    if name == "neuro_submit_output":
        from dataclasses import asdict
        from .output_bridge import OutputSubmission
        return json.dumps(asdict(_get_bridge().submit(OutputSubmission(**args))),
                          ensure_ascii=False)
    if name == "neuro_get_guidance":
        return json.dumps(_get_bridge().get_guidance(args.get("task", "")),
                          ensure_ascii=False)
    # 【纯加法·R1 用户资料入库】第 7 分支：追加在既有 6 分支之后、兜底之前
    if name == "neuro_ingest":
        from dataclasses import asdict
        from .user_ingest import UserIngestService
        svc = UserIngestService(brain, kb_factory=_get_kb_factory())
        return json.dumps(asdict(svc.ingest(**args)), ensure_ascii=False)
    return json.dumps({"error": f"unknown tool {name}"})


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：异步函数 `serve`。
# 目的：实现 `serve` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `SystemExit`、`Server`、`server.add_request_handler`、`stdio_server`、`server.run`、`server.create_initialization_options`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
async def serve():
    if not HAS_MCP:
        raise SystemExit("MCP SDK 未安装，请运行: pip install mcp")

    server = Server("neuro-brain")

    # [R2·V1] MCP SDK 2.3.0 真实 API：add_request_handler(method:str, params_type, handler)
    # handler 两参数 (ctx, params)，返回 BaseModel（ListToolsResult/CallToolResult）。
    # initialize 握手由 Server.run() 内部 runner 拥有，本项目不注册。
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：异步函数 `_list_tools`。
    # 目的：封装内部步骤 `_list_tools`，限制实现细节的可见范围
    # 输入：`ctx`、`params`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `types.ListToolsResult`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    async def _list_tools(ctx, params):
        return types.ListToolsResult(tools=TOOLS)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：异步函数 `_call_tool`。
    # 目的：封装内部步骤 `_call_tool`，限制实现细节的可见范围
    # 输入：`ctx`、`params`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `dispatch`、`json.dumps`、`str`、`types.CallToolResult`、`TextContent`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    async def _call_tool(ctx, params):
        try:
            text = dispatch(params.name, params.arguments or {})
        except Exception as e:
            text = json.dumps({"error": str(e)}, ensure_ascii=False)
        return types.CallToolResult(content=[TextContent(type="text", text=text)])

    server.add_request_handler("tools/list", types.PaginatedRequestParams, _list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, _call_tool)

    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve())
