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
from __future__ import annotations

import os
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock, load_config, resolve_db_path
from .fusion_strategy import rerank as fusion_rerank, FusionStrategyConfig

_INSTALL_KEY = "hardening.installed"


class HardenedBrainProxy:
    """透明代理：未知属性一律转发给原 brain；仅在开启时介入 recall 后重排。"""

    def __init__(self, inner, *, fusion_cfg: FusionStrategyConfig | None = None,
                 now_fn=None):
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_fusion_cfg", fusion_cfg)
        object.__setattr__(self, "_now_fn", now_fn)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_inner"), name)

    def recall(self, *args, **kwargs):
        # 【档0】纯转发：A4 重排移到融合出口（hub_runtime.rerank_at_exit），
        # 否则 neuro_recall 走 Cortex 后会绕过本代理，且代理内重排会二次生效。
        return self._inner.recall(*args, **kwargs)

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


def _make_registry_and_factory():
    """复用 mcp_server._get_bridge 的注册表装配（只读 config/projects.yaml）。"""
    from ..project_brain_registry import ProjectBrainRegistry
    cfg_dir = os.path.join(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))), "config")
    reg = ProjectBrainRegistry.from_projects_yaml(os.path.join(cfg_dir, "projects.yaml"))
    return reg, (lambda slug: reg.make_brain(slug))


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
            cortex = SnapshotCortex(registry=reg, snapshot_store=ss,
                                    now_fn=nf, review_queue_guard=guard)
            bridge_kwargs = {"kb_factory": kb_factory, "now_fn": nf}
            # A6：有真实 judge 才包装；零 Key 时诚实记一笔，不伪造模型裁决。
            from ..output_bridge import OutputBridge
            if cfg.judge_audit.enabled:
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
            bridge = OutputBridge(cortex, **bridge_kwargs)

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


def uninstall(mcp_module=None) -> dict:
    """测试/回滚辅助：将 brain/bridge 还原为 install 前对象（需外部保存原引用）。"""
    return {"note": "uninstall 由调用方持有原 brain/bridge 引用后直接赋值 mcp 模块变量"}
