"""组合根（composition root）—— 全设计唯一"接入点"（设计 §0.4 / §4 / §5）。

`install()` 在进程启动时以**运行时装配**方式替换 mcp_server.brain / bridge 模块级
单例（这两个本就是可替换单例），使 6+1 工具零源码改动走强化路径。

铁律：
  - 默认 `enabled=false`：install 不替换任何对象，系统行为与今天逐字一致。
  - 任何装配异常 → fail-safe 回退原对象（brain/bridge 逐字恢复），绝不半装配。
  - 零污染：conn 优先用注入 / 配置路径 / 原 brain 的 conn，绝不写死 data/、~/.neuro-brain。
  - 不修改任何既有文件的方法签名或方法体；这是装配，不是源码修改。

代理 `HardenedBrainProxy` 默认纯转发所有属性；仅当对应开关开启才在
recall 返回后做 A4 重排，其余策略（S3/A3/A7）以独立工具/入口提供，不改默认行为。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：组合根（composition root）—— 全设计唯一"接入点"（设计 §0.4 / §4 / §5）。 `install()` 在进程启动时以**运行时装配**方式替换 mcp_server.brain / bridge 模块级 单例（这两个本就是可替换单例），使 6+1 工具零源码改动走强化路径。 铁律： - 默认 `enabled=false`：install 不替换任何对象，系统行为与今天逐字一致。 - 任何装配异常 → fail-safe 回退原对象（brain
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock, load_config, resolve_db_path
from .fusion_strategy import rerank as fusion_rerank, FusionStrategyConfig

_INSTALL_KEY = "hardening.installed"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `HardenedBrainProxy`。
# 目的：透明代理：未知属性一律转发给原 brain；仅在开启时介入 recall 后重排。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `object.__setattr__`、`getattr`、`object.__getattribute__`、`self._inner.recall`、`isinstance`、`fusion_rerank`、`meta.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class HardenedBrainProxy:
    """透明代理：未知属性一律转发给原 brain；仅在开启时介入 recall 后重排。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`inner`、关键字参数 `fusion_cfg`（FusionStrategyConfig | None），默认 `None`、关键字参数 `now_fn`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `object.__setattr__`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, inner, *, fusion_cfg: FusionStrategyConfig | None = None,
                 now_fn=None):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_fusion_cfg", fusion_cfg)
        object.__setattr__(self, "_now_fn", now_fn)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__getattr__`。
    # 目的：封装内部步骤 `__getattr__`，限制实现细节的可见范围
    # 输入：实例自身、`name`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `getattr`、`object.__getattribute__`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_inner"), name)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall`。
    # 目的：实现 `recall` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、可变参数 `*args`、额外关键字参数 `**kwargs`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self._inner.recall`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall(self, *args, **kwargs):
        # 【档0】纯转发：A4 重排移到融合出口（hub_runtime.rerank_at_exit），
        # 否则 neuro_recall 走 Cortex 后会绕过本代理，且代理内重排会二次生效。
        return self._inner.recall(*args, **kwargs)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `rerank`。
    # 目的：融合出口统一重排；接入真实 feedback_fn。无信号时保持原字节结构。
    # 输入：实例自身、`hits`（list[dict]）、关键字参数 `feedback_fn`，默认 `None`。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `object.__getattribute__`、`isinstance`、`fusion_rerank`、`meta.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def rerank(self, hits: list[dict], *, feedback_fn=None) -> list[dict]:
        """融合出口统一重排；接入真实 feedback_fn。无信号时保持原字节结构。"""
        cfg = object.__getattribute__(self, "_fusion_cfg")
        if cfg is None or cfg.strategy == "rrf" or not isinstance(hits, list):
            return hits
        new, meta = fusion_rerank(
            hits, cfg=cfg, now_fn=object.__getattribute__(self, "_now_fn"),
            feedback_fn=feedback_fn)
        if not meta.get("used_real_signal") and not meta.get("changed"):
            return hits
        return new


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_make_registry_and_factory`。
# 目的：复用 mcp_server._get_bridge 的注册表装配（只读 config/projects.yaml）。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.path.join`、`os.path.dirname`、`os.path.abspath`、`ProjectBrainRegistry.from_projects_yaml`、`reg.make_brain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _make_registry_and_factory():
    """复用 mcp_server._get_bridge 的注册表装配（只读 config/projects.yaml）。"""
    from ..project_brain_registry import ProjectBrainRegistry
    cfg_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "config")
    reg = ProjectBrainRegistry.from_projects_yaml(os.path.join(cfg_dir, "projects.yaml"))
    return reg, (lambda slug: reg.make_brain(slug))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `functional_hub_config`。
# 目的：读取功能脑开关；运行入口和实例化入口共用同一权威配置。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `load_functional_hub_config`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def functional_hub_config():
    """读取功能脑开关；运行入口和实例化入口共用同一权威配置。"""
    from ..functional_hub_config import load_config as load_functional_hub_config
    return load_functional_hub_config()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_resolve_conn`。
# 目的：封装内部步骤 `_resolve_conn`，限制实现细节的可见范围
# 输入：`mcp`、`cfg`、`conn`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `resolve_db_path`、`sqlite3.connect`、`getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _resolve_conn(mcp, cfg, conn):
    if conn is not None:
        return conn
    db_path = resolve_db_path(None, cfg)
    if db_path:
        import sqlite3
        c = sqlite3.connect(db_path, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c
    # 未配置路径：沿用原 brain 的连接（测试注入临时 brain 即零污染）
    brain = getattr(mcp, "brain", None)
    store = getattr(brain, "store", None)
    return getattr(store, "conn", None)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `install`。
# 目的：装配强化路径；enabled=false 或任何异常 → 不替换/回退原对象。
# 输入：`mcp_module`，默认 `None`、关键字参数 `cfg`，默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `conn`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`bool`、`__import__`、`getattr`、`_resolve_conn`、`hstore.create_tables`、`clock`、`CortexSnapshotStore` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def install(mcp_module=None, *, cfg=None, now_fn=None, conn=None) -> dict:
    """装配强化路径；enabled=false 或任何异常 → 不替换/回退原对象。"""
    cfg = cfg if cfg is not None else load_config()
    result = {"installed": False, "reason": "", "enabled": bool(cfg.enabled)}
    if not cfg.enabled:
        result["reason"] = "hardening.enabled=false，未替换任何对象（行为逐字不变）"
        return result
    mcp = mcp_module if mcp_module is not None else __import__(
        "orchestrator.mcp_server", fromlist=["brain"])
    orig_brain = getattr(mcp, "brain", None)
    orig_bridge = getattr(mcp, "bridge", None)
    try:
        c = _resolve_conn(mcp, cfg, conn)
        if c is None:
            result["reason"] = "无可注入连接（db_path 空且原 brain 无 conn），跳过装配"
            return result
        hstore.create_tables(c)
        nf = clock(now_fn)

        # S1 + A5：带 WAL 回放与有界队列的 SnapshotCortex
        cortex = None
        bridge = None
        if cfg.snapshot.enabled or cfg.review_queue.enabled:
            from .cortex_snapshot import CortexSnapshotStore, SnapshotCortex, SnapshotConfig
            from .review_queue import ReviewQueueGuard, ReviewQueueConfig
            ss = CortexSnapshotStore(
                c, SnapshotConfig(replay_on_init=cfg.snapshot.replay_on_init,
                                  max_events=cfg.snapshot.max_events,
                                  keep_events_after_compact=cfg.snapshot.keep_events_after_compact),
                now_fn=nf)
            guard = None
            if cfg.review_queue.enabled:
                guard = ReviewQueueGuard(
                    c, ReviewQueueConfig(max_pending=cfg.review_queue.max_pending,
                                         max_age_days=cfg.review_queue.max_age_days),
                    now_fn=nf)
            reg, kb_factory = _make_registry_and_factory()
            from ..cycle_b_runtime import record_cycle_b_event
            from ..judge_factory import build_production_judges
            judges = build_production_judges(c, now_fn=nf)
            cortex = SnapshotCortex(registry=reg, snapshot_store=ss,
                                    now_fn=nf, review_queue_guard=guard,
                                    hub_cfg=functional_hub_config(),
                                    judge=judges.cortex_judge)
            bridge_kwargs = {"kb_factory": kb_factory, "now_fn": nf}
            # A6：有真实 judge 才包装；零 Key 时诚实记一笔，不伪造模型裁决。
            from ..output_bridge import OutputBridge
            if False:  # 新装配始终注入真实判定器；不再写“无 judge”占位审计
                from .judge_audit import audit_no_judge
                import hashlib
                sid = "install:" + hashlib.sha256(b"no-judge-at-install").hexdigest()[:16]
                # 【档0】幂等：每次 MCP 启动都重复写一条 NEED_HUMAN 会让
                # loop.need_human 检测器把「诚实记无 judge」误判为反复告警。
                exists = c.execute(
                    "SELECT 1 FROM judge_audit_log WHERE scope='install' AND subject_id=?",
                    (sid,)).fetchone()
                if not exists:
                    audit_no_judge(c, subject_id=sid, scope="install", now_fn=nf)
            bridge = OutputBridge(
                cortex,
                kb_factory=kb_factory,
                now_fn=nf,
                judge=judges.output_judge,
                cycle_b_observer=lambda payload: record_cycle_b_event(orig_brain, payload),
            )

        # brain 代理：默认纯转发；仅 A4 非 rrf 时介入 recall 后重排
        fusion_cfg = None
        if cfg.fusion.strategy != "rrf":
            fusion_cfg = FusionStrategyConfig(
                strategy=cfg.fusion.strategy,
                freshness_weight=cfg.fusion.freshness_weight,
                longtail_weight=cfg.fusion.longtail_weight,
                feedback_weight=cfg.fusion.feedback_weight,
                half_life_days=cfg.fusion.half_life_days)
        proxy = HardenedBrainProxy(orig_brain, fusion_cfg=fusion_cfg, now_fn=nf)

        # 原子替换（全部构造成功后再赋值）
        mcp.brain = proxy
        if bridge is not None:
            mcp.bridge = bridge
        hstore.op_set(c, _INSTALL_KEY, "1", now_fn=nf)
        result.update({"installed": True, "reason": "强化路径装配成功",
                       "replaced_bridge": bridge is not None,
                       "fusion_strategy": cfg.fusion.strategy,
                       "replay": cortex.replay() if cortex is not None else None})
        return result
    except Exception as e:  # fail-safe：装配异常一律回退原对象
        mcp.brain = orig_brain
        mcp.bridge = orig_bridge
        result["reason"] = f"装配异常已回退: {type(e).__name__}: {str(e)[:160]}"
        return result


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `uninstall`。
# 目的：测试/回滚辅助：将 brain/bridge 还原为 install 前对象（需外部保存原引用）。
# 输入：`mcp_module`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def uninstall(mcp_module=None) -> dict:
    """测试/回滚辅助：将 brain/bridge 还原为 install 前对象（需外部保存原引用）。"""
    return {"note": "uninstall 由调用方持有原 brain/bridge 引用后直接赋值 mcp 模块变量"}
