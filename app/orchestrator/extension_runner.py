"""扩展维护"单步"入口（纯加法，可独立运行；默认全关、逐步隔离、结构化返回）。

链路：采集 → 清洗 → 门控/去重 → 暂存 → TTL → 精选 → 独立评估。
  - 总开关 enable_extension=false 时立即返回 no-op，不连库、不建表、不采集，
    系统行为与未安装扩展完全一致。
  - 每一步独立 try/except；单步失败记为 ok=False，后续步骤继续执行。
  - 语义判断只经注入/工厂产出的 judge；本模块不做关键词/正则语义裁决。
  - 可注入 conn / fetcher / judge / bridge，便于离线端到端验证。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：扩展维护"单步"入口（纯加法，可独立运行；默认全关、逐步隔离、结构化返回）。 链路：采集 → 清洗 → 门控/去重 → 暂存 → TTL → 精选 → 独立评估。 - 总开关 enable_extension=false 时立即返回 no-op，不连库、不建表、不采集， 系统行为与未安装扩展完全一致。 - 每一步独立 try/except；单步失败记为 ok=False，后续步骤继续执行。 - 语义判断只经注入/工厂产出的 judge；本模块不做关键词/正则语义裁决。 - 可
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_connect`。
# 目的：封装内部步骤 `_connect`，限制实现细节的可见范围
# 输入：`cfg`（ExtensionRunnerConfig）。
# 输出：返回类型声明为 `sqlite3.Connection`。
# 副作用：函数体直接调用 `os.getenv`、`os.path.expanduser`、`os.path.dirname`、`os.makedirs`、`sqlite3.connect`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _connect(cfg: ExtensionRunnerConfig) -> sqlite3.Connection:
    db = (cfg.db_path or os.getenv("NEURO_DB_PATH")
          or os.path.expanduser("~/.neuro-brain/memory.db"))
    parent = os.path.dirname(db)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `tick_extensions`。
# 目的：跑一轮扩展维护；返回 {"at", "enabled", "steps", "ok"} 结构化 dict。
# 输入：`config_path`（str | None），默认 `None`、`conn`，默认 `None`、关键字参数 `fetcher`，默认 `None`、关键字参数 `judge`，默认 `None`、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`time.time`、`bool`、`_connect`、`make_judge`、`str`、`make_library_backend`、`step` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `step`。
        # 目的：实现 `step` 对应的单一职责，供模块内或外部调用
        # 输入：`name`（str）、`enabled`（bool）、`fn`。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `fn`、`rec.update`、`isinstance`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_collect`。
        # 目的：实现 `do_collect` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `collected.extend`、`collector.run_once`、`len`、`sum`、`x.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_collect() -> dict:
            collected.extend(collector.run_once(cfg.collect_seeds, fetcher=fetcher))
            return {"count": len(collected),
                    "fetched": sum(1 for x in collected if x.get("ok"))}

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_clean`。
        # 目的：实现 `do_clean` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `item.get`、`cleaner.extract_main`、`cleaned.append`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：循环处理，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_clean() -> dict:
            for item in collected:
                if not item.get("ok") or not item.get("html"):
                    continue
                cr = cleaner.extract_main(item["html"], base_url=item["url"])
                cleaned.append({"url": item["url"], "title": cr.title, "text": cr.text,
                                "snippets": cr.snippets, "content_sha256": cr.content_sha256})
            return {"count": len(cleaned)}

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_gate_dedup`。
        # 目的：实现 `do_gate_dedup` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `store_kb.create_tables`、`gate.QualityGate`、`GateConfig`、`dedup.Deduper`、`DedupConfig`、`store_kb.list_staging`、`dedup.simhash`、`r.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_stage`。
        # 目的：实现 `do_stage` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `staged.append`、`store_kb.stage_item`、`errors.append`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_lifecycle`。
        # 目的：实现 `do_lifecycle` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `lifecycle.review_once`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_lifecycle() -> dict:
            return lifecycle.review_once(None, conn=conn, bridge=lib)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_curation`。
        # 目的：实现 `do_curation` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `curation.promote_once`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_curation() -> dict:
            return curation.promote_once(judge=judge_fn, reviewer=cfg.reviewer,
                                         conn=conn, bridge=lib)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_verify`。
        # 目的：实现 `do_verify` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：返回类型声明为 `dict`。
        # 副作用：函数体直接调用 `verify_extensions.verify_all`、`bool`、`report.get`、`v.get`、`report.get('checks', {}).items`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_forever`。
# 目的：常驻循环（CLI --forever 用）；max_ticks/sleep_fn 可选，便于离线验证。 on_tick(result) 每轮回调，供 CLI 实时打印（无人值守可观测）。
# 输入：`config_path`（str | None），默认 `None`、关键字参数 `interval`（float | None），默认 `None`、关键字参数 `max_ticks`（int | None），默认 `None`、关键字参数 `sleep_fn`，默认 `None`、关键字参数 `tick_fn`，默认 `None`、关键字参数 `on_tick`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`float`、`runner`、`time.time`、`type`、`str`、`on_tick`、`int` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
