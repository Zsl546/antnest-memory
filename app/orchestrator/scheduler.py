"""维护调度器（批次5）：让 maintain()/outbox 从"手动触发"变成"自动跑"。

【档0通电】单步改为三步：maintain → TTL 审核 + 陈旧候选扫描 → outbox 重放。
【全开关通电】再接入 S2 ttl_selfheal / S5 outbox_guard / S6 provenance_gc，
四段治理动作全部受 hardening.yaml 的 enabled 门控。
【真实落地 2026-11-25】保险栓已关闭：dry_run 全部由 hardening.yaml 决定，
outbox_guard 恢复 enforce 默认真实执行（不再写死 dry_run=True）。

用法：
  python -m orchestrator.scheduler --tick          # 单步全链路
  python -m orchestrator.scheduler --forever       # 常驻（每天维护，每分钟 outbox）
  crontab 示例见同目录 CRON-TEMPLATE.txt
"""
from __future__ import annotations

import argparse
import json
import time

from .brain import NeuroBrain


def _extended(brain: NeuroBrain) -> dict:
    """档0 + 全开关：TTL 审核 → A2 陈旧扫描 → S2/S5/S6 治理。

    每步独立 try + enabled 门控，单步失败只记 *_error，不中断 outbox；
    dry_run 由配置决定（当前全部 false → 真实写库），A2 仍不自动纠错。
    """
    out: dict = {}
    conn = brain.store.conn
    try:
        from .lifecycle import review_once
        out["review"] = review_once(brain, conn=conn)
    except Exception as e:
        out["review_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    try:
        from .hardening.hardening_config import load_config
        from .hardening.stale_scan import StaleScanConfig, scan_once
        from .hardening import hardening_store as hstore
        cfg = load_config()
        hstore.create_tables(conn)  # 全开关：op_state 等表供 S2 水位复用
        if cfg.stale_scan.enabled:
            sc = StaleScanConfig(
                stale_age_days=cfg.stale_scan.stale_age_days,
                dry_run_default=cfg.stale_scan.dry_run)
            out["stale_scan"] = scan_once(conn, cfg=sc,
                                          dry_run=cfg.stale_scan.dry_run)
        else:
            out["stale_scan"] = {"skipped": "hardening.stale_scan.enabled=false"}

        # S2 TTL 启动补跑：复用本次 review 结果，避免重复跑 review_once
        if cfg.ttl_selfheal.enabled:
            try:
                from .hardening import ttl_selfheal as ttl
                rr = out.get("review")
                out["ttl_selfheal"] = ttl.catch_up(
                    conn, cfg=ttl.TtlSelfHealConfig(
                        catch_up_after_days=cfg.ttl_selfheal.catch_up_after_days,
                        first_run_baseline=cfg.ttl_selfheal.first_run_baseline,
                        max_catch_up_per_start=cfg.ttl_selfheal.max_catch_up_per_start),
                    review_fn=lambda now: {"reused": "scheduler.review_once",
                                           "result": rr})
            except Exception as e:
                out["ttl_selfheal_error"] = f"{type(e).__name__}: {str(e)[:160]}"
        else:
            out["ttl_selfheal"] = {"skipped": "hardening.ttl_selfheal.enabled=false"}

        # S5 outbox 守护：真实落地（撤销写死的 dry_run=True，恢复 enforce 默认）
        if cfg.outbox_guard.enabled:
            try:
                from .hardening import outbox_guard as og
                out["outbox_guard"] = og.enforce(
                    conn, cfg=og.OutboxGuardConfig(
                        max_pending=cfg.outbox_guard.max_pending,
                        max_age_days=cfg.outbox_guard.max_age_days,
                        max_attempts=cfg.outbox_guard.max_attempts,
                        retain_done_days=cfg.outbox_guard.retain_done_days,
                        prune_batch=cfg.outbox_guard.prune_batch))
            except Exception as e:
                out["outbox_guard_error"] = f"{type(e).__name__}: {str(e)[:160]}"
        else:
            out["outbox_guard"] = {"skipped": "hardening.outbox_guard.enabled=false"}

        # S6 provenance 孤儿扫描：dry_run 由配置决定（当前 false，真实标记）
        if cfg.provenance_gc.enabled:
            try:
                from .hardening import provenance_gc as pg
                out["provenance_gc"] = pg.sweep(
                    conn, cfg=pg.ProvenanceGcConfig(
                        dry_run_default=cfg.provenance_gc.dry_run,
                        stale_after_days=cfg.provenance_gc.stale_after_days,
                        batch_size=cfg.provenance_gc.batch_size),
                    dry_run=cfg.provenance_gc.dry_run)
            except Exception as e:
                out["provenance_gc_error"] = f"{type(e).__name__}: {str(e)[:160]}"
        else:
            out["provenance_gc"] = {"skipped": "hardening.provenance_gc.enabled=false"}
    except Exception as e:
        out["stale_scan_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    return out


def tick(brain: NeuroBrain | None = None) -> dict:
    brain = brain or NeuroBrain()
    out: dict = {"at": time.time()}
    try:
        out["maintain"] = brain.maintain()
    except Exception as e:
        out["maintain_error"] = str(e)[:200]
    out.update(_extended(brain))
    try:
        from .outbox import drain_once
        out["outbox"] = drain_once(brain)
    except Exception as e:
        out["outbox_error"] = str(e)[:200]
    return out


def run_forever(maintain_interval: float = 86400.0, outbox_interval: float = 60.0):
    brain = NeuroBrain()
    last_maintain = 0.0
    while True:
        now = time.time()
        if now - last_maintain >= maintain_interval:
            try:
                brain.maintain()
                _extended(brain)  # 【档0】TTL 审核 + 陈旧扫描与维护同频
            except Exception:
                pass
            last_maintain = now
        try:
            from .outbox import drain_once
            drain_once(brain)
        except Exception:
            pass
        time.sleep(outbox_interval)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="neuro-scheduler")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--tick", action="store_true")
    g.add_argument("--forever", action="store_true")
    a = ap.parse_args()
    if a.tick:
        print(json.dumps(tick(), ensure_ascii=False, indent=2))
    else:
        run_forever()
