"""S2 · TTL 空转 —— 根治（代码侧启动补跑）+ 运维依赖（设计 §2 / §8 R1）。

纯加法：调用 lifecycle.review_once 既有公开 API，不碰 lifecycle/scheduler/brain/config；
水位独立写 op_state['ttl.last_review_at']，不写 lifecycle_review/memories。

诚实边界：首次默认仅打基线（first_run_baseline=True）不补跑历史；持续按时执行
依赖 cron/常驻（环境），代码只保证「启动补跑」。review_fn 异常 → 水位不推进。

零污染：conn / now_fn / review_fn / brain 全部可注入。
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0
_WM = "ttl.last_review_at"


@dataclass
class TtlSelfHealConfig:
    catch_up_after_days: float = 1.0
    first_run_baseline: bool = True
    max_catch_up_per_start: int = 1


def _default_review_fn(brain, conn, now: float, cfg=None):
    from .. import lifecycle  # 延迟导入，避免包初始化期触碰任何库
    return lifecycle.review_once(brain, conn=conn, now=now, config=cfg)


def catch_up(conn: sqlite3.Connection, *, now_fn=None, cfg: TtlSelfHealConfig | None = None,
             review_fn=None, brain=None) -> dict:
    """读水位 → 首次打基线 / 过期补跑；异常吞掉写结构化 reason，水位不推进。"""
    cfg = cfg or TtlSelfHealConfig()
    now_fn = clock(now_fn)
    now = float(now_fn())
    before = hstore.op_get_float(conn, _WM)
    out = {"ran": False, "reason": "", "watermark_before": before,
           "watermark_after": before, "review_result": None}
    if before is None:
        if cfg.first_run_baseline:
            hstore.op_set(conn, _WM, now, now_fn=now_fn)
            out["watermark_after"] = now
            out["reason"] = "首次运行：仅打基线，不补跑历史"
        else:
            out["reason"] = "首次运行：first_run_baseline=False 但无历史水位，跳过"
        return out
    elapsed = now - before
    if elapsed < float(cfg.catch_up_after_days) * _DAY:
        out["reason"] = f"未达补跑阈值（已过 {elapsed / _DAY:.3f} 天）"
        return out
    if int(cfg.max_catch_up_per_start) < 1:
        out["reason"] = "max_catch_up_per_start<1，跳过"
        return out
    fn = review_fn if callable(review_fn) else (
        lambda n: _default_review_fn(brain, conn, n))
    try:
        res = fn(now=now)
    except Exception as e:  # 失败不推进水位，下次启动重试
        out["reason"] = f"review_fn 异常: {type(e).__name__}: {str(e)[:120]}"
        return out
    hstore.op_set(conn, _WM, now, now_fn=now_fn)
    out.update({"ran": True, "reason": "启动补跑成功", "watermark_after": now,
                "review_result": res})
    return out


def mark_done(conn: sqlite3.Connection, *, now_fn, cfg: TtlSelfHealConfig | None = None) -> None:
    """显式推进水位到 now_fn()（供运维手动确认补跑完成）。"""
    hstore.op_set(conn, _WM, float(clock(now_fn)()), now_fn=now_fn)


def status(conn: sqlite3.Connection) -> dict:
    return {"watermark": hstore.op_get_float(conn, _WM),
            "key": _WM}
