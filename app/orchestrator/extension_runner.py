"""扩展维护"单步"入口（纯加法，可独立运行；默认全关、逐步隔离、结构化返回）。

链路：采集 → 清洗 → 门控/去重 → 暂存 → TTL → 精选 → 独立评估。
  - 总开关 enable_extension=false 时立即返回 no-op，不连库、不建表、不采集，
    系统行为与未安装扩展完全一致。
  - 每一步独立 try/except；单步失败记为 ok=False，后续步骤继续执行。
  - 语义判断只经注入/工厂产出的 judge；本模块不做关键词/正则语义裁决。
  - 可注入 conn / fetcher / judge / bridge，便于离线端到端验证。
"""
from __future__ import annotations

import os
import sqlite3
import time

from . import cleaner, collector, curation, dedup, gate, judge as judge_mod
from . import lifecycle, store_kb, verify_extensions
from .config import DedupConfig, GateConfig
from .extension_config import ExtensionRunnerConfig, load_config
from .judge_llm import make_judge
from .library_factory import make_library_backend


def _connect(cfg: ExtensionRunnerConfig) -> sqlite3.Connection:
    db = (cfg.db_path or os.getenv("NEURO_DB_PATH")
          or os.path.expanduser("~/.neuro-brain/memory.db"))
    parent = os.path.dirname(db)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def tick_extensions(config_path: str | None = None, conn=None, *,
                    fetcher=None, judge=None, bridge=None) -> dict:
    """跑一轮扩展维护；返回 {"at", "enabled", "steps", "ok"} 结构化 dict。"""
    cfg = load_config(config_path)
    out: dict = {"at": time.time(), "enabled": bool(cfg.enable_extension), "steps": {}}
    if not cfg.enable_extension:
        out["skipped"] = True
        out["note"] = "enable_extension=false：未执行任何扩展步骤，系统行为与未安装一致"
        return out

    own_conn = False
    try:
        if conn is None:
            conn = _connect(cfg)
            own_conn = True

        try:
            judge_fn = judge if judge is not None else make_judge(cfg)
        except Exception as e:
            judge_fn = None  # judge_relevance(judge=None) → NEED_HUMAN，安全
            out["judge_warning"] = str(e)[:200]
        try:
            lib = bridge if bridge is not None else make_library_backend(cfg)
        except Exception as e:
            lib = None
            out["library_warning"] = str(e)[:200]

        collected: list[dict] = []
        cleaned: list[dict] = []
        accepted: list[dict] = []

        def step(name: str, enabled: bool, fn) -> None:
            if not enabled:
                out["steps"][name] = {"ok": True, "skipped": True, "reason": "enable_*=false"}
                return
            try:
                res = fn() or {}
                rec = {"ok": True}
                rec.update(res if isinstance(res, dict) else {"result": res})
                out["steps"][name] = rec
            except Exception as e:
                out["steps"][name] = {
                    "ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}

        def do_collect() -> dict:
            collected.extend(collector.run_once(cfg.collect_seeds, fetcher=fetcher))
            return {"count": len(collected),
                    "fetched": sum(1 for x in collected if x.get("ok"))}

        def do_clean() -> dict:
            for item in collected:
                if not item.get("ok") or not item.get("html"):
                    continue
                cr = cleaner.extract_main(item["html"], base_url=item["url"])
                cleaned.append({"url": item["url"], "title": cr.title, "text": cr.text,
                                "snippets": cr.snippets, "content_sha256": cr.content_sha256})
            return {"count": len(cleaned)}

        def do_gate_dedup() -> dict:
            store_kb.create_tables(conn)
            qg = gate.QualityGate(GateConfig())
            du = dedup.Deduper(DedupConfig())
            existing = store_kb.list_staging(conn, project=cfg.project)
            candidates = [(r["id"], r["content_hash"],
                           dedup.simhash(r.get("clean_text") or ""),
                           r.get("clean_text") or "") for r in existing]
            rejected, duplicates = [], []
            for c in cleaned:
                text = c["text"]
                gr = qg.evaluate(text)
                if not gr.passed:
                    rejected.append({"url": c["url"], "reason": gr.reason})
                    continue
                eh, sh = du.fingerprint(text)
                dup_id = du.is_duplicate(text, eh, sh, candidates)
                if dup_id is not None:
                    duplicates.append({"url": c["url"], "dup_of": dup_id})
                    continue
                accepted.append({"url": c["url"], "project": cfg.project,
                                 "content_hash": c["content_sha256"] or eh,
                                 "clean_text": text, "title": c["title"]})
                candidates.append((-1, eh, sh, text))  # 本批次内也去重
            return {"accepted": len(accepted), "rejected": rejected,
                    "duplicates": duplicates}

        def do_stage() -> dict:
            staged, errors = [], []
            for item in accepted:
                try:
                    staged.append(store_kb.stage_item(
                        conn, project=item["project"], source_url=item["url"],
                        content_hash=item["content_hash"], clean_text=item["clean_text"],
                        state=cfg.staging_state))
                except Exception as e:
                    errors.append({"url": item["url"], "error": str(e)[:160]})
            return {"staged_ids": staged, "errors": errors}

        def do_lifecycle() -> dict:
            return lifecycle.review_once(None, conn=conn, bridge=lib)

        def do_curation() -> dict:
            return curation.promote_once(judge=judge_fn, reviewer=cfg.reviewer,
                                         conn=conn, bridge=lib)

        def do_verify() -> dict:
            report = verify_extensions.verify_all(
                conn, bridge=lib, query=cfg.verify_query,
                targets_a=cfg.verify_targets_a, targets_b=cfg.verify_targets_b)
            return {"report_ok": bool(report.get("ok")),
                    "failed_hard": report.get("failed_hard"),
                    "checks": {k: {"ok": v.get("ok"), "status": v.get("status")}
                               for k, v in report.get("checks", {}).items()}}

        step("collect", cfg.enable_collect, do_collect)
        step("clean", cfg.enable_clean, do_clean)
        step("gate_dedup", cfg.enable_gate_dedup, do_gate_dedup)
        step("stage", cfg.enable_stage, do_stage)
        step("lifecycle", cfg.enable_lifecycle, do_lifecycle)
        step("curation", cfg.enable_curation, do_curation)
        step("verify", cfg.enable_verify, do_verify)
        out["ok"] = all(v.get("ok", False) for v in out["steps"].values())
        return out
    finally:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def run_forever(config_path: str | None = None, *, interval: float | None = None,
                max_ticks: int | None = None, sleep_fn=None, tick_fn=None,
                on_tick=None) -> dict:
    """常驻循环（CLI --forever 用）；max_ticks/sleep_fn 可选，便于离线验证。
    on_tick(result) 每轮回调，供 CLI 实时打印（无人值守可观测）。"""
    cfg = load_config(config_path)
    iv = float(interval if interval is not None else cfg.tick_interval_seconds)
    sleeper = sleep_fn or time.sleep
    runner = tick_fn or tick_extensions
    last: dict = {}
    ticks = 0
    while True:
        try:
            last = runner(config_path)
        except Exception as e:
            last = {"ok": False, "at": time.time(),
                    "error": f"{type(e).__name__}: {str(e)[:200]}"}
        if on_tick is not None:
            try:
                on_tick(last)
            except Exception:
                pass
        ticks += 1
        if max_ticks is not None and ticks >= int(max_ticks):
            return {"ticks": ticks, "last": last}
        sleeper(iv)
