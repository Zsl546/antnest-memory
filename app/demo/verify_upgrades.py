"""一条命令验证三项升级（A 自动调度 / B 判定器 / C 资料库），全部 mock 方式。

用法：.venv/bin/python demo/verify_upgrades.py
打印 PASS/FAIL 汇总 + 证据；失败退出码 1。
边界：真实 DeepSeek 与真实资料库账号均未测（无凭证），本脚本不伪造真实连接。
"""
from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

_DEMO = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_DEMO)
for _p in (_ROOT, _DEMO):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from orchestrator import store, store_kb  # noqa: E402
from orchestrator.collector import FetchResult  # noqa: E402
from orchestrator.extension_config import ExtensionRunnerConfig, load_config  # noqa: E402
from orchestrator.extension_runner import run_forever, tick_extensions  # noqa: E402
from orchestrator.judge_llm import HumanJudge  # noqa: E402
from orchestrator.library_bridge import LocalFSBackend  # noqa: E402

SEEDS = ["https://www.workbuddy.cn/space/d/mock-a",
         "https://www.workbuddy.cn/space/d/mock-b"]
BODIES = {
    SEEDS[0]: ("<html><head><title>调度升级</title></head><body>"
               "<p>本次升级把采集、清洗、门控、去重、暂存、生命周期和精选串成单步调度链路，"
               "每一步独立隔离异常并返回结构化结果，默认全关保证零影响。</p>"
               "<p>判定器采用大模型做语义裁决，低置信度一律转人工终审，"
               "独立评估路径与生成路径分离，只读检查不写生产库。</p></body></html>"),
    SEEDS[1]: ("<html><head><title>资料库桥接</title></head><body>"
               "<p>资料库桥接新增本地文件系统后端与宿主注入的 MCP 客户端后端，"
               "检索时通过 targets 参数实现项目隔离，剪藏与上传失败统一降级为失败结果。</p>"
               "<p>溯源记录要求每条入库内容都带来源地址与内容指纹，"
               "无来源不入库；删除采用墓碑审计，库侧只标归档状态。</p></body></html>"),
}


def write_enabled_config(path: str) -> str:
    text = """version: 1
enable_extension: true
enable_collect: true
enable_clean: true
enable_gate_dedup: true
enable_stage: true
enable_lifecycle: true
enable_curation: true
enable_verify: true
backend: local
judge: none
tick_interval_seconds: 1.0
project: "verify-project"
staging_state: "staging"
collect_seeds:
  - "https://www.workbuddy.cn/space/d/mock-a"
  - "https://www.workbuddy.cn/space/d/mock-b"
verify_targets_a: ["proj-A"]
verify_targets_b: ["proj-B"]
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def run() -> dict:
    checks: list[dict] = []
    boundaries: list[str] = []

    def check(name: str, ok: bool, evidence: str) -> None:
        checks.append({"name": name, "pass": bool(ok), "evidence": evidence})

    # ---------- B / C：复用各自 mock 验证脚本 ----------
    from verify_judge_llm_mock import run as judge_run
    from verify_library_mcp_mock import run as library_run
    for prefix, runner in (("B", judge_run), ("C", library_run)):
        rep = runner()
        for c in rep["checks"]:
            check(f"{prefix}_{c['name']}", c["pass"], c["evidence"])
        boundaries.append(rep["boundary"])

    # ---------- A：自动调度接线 ----------
    cfg = load_config()
    enable_fields = [f.name for f in dataclasses.fields(ExtensionRunnerConfig)
                     if f.name.startswith("enable_")]
    check("A_default_all_off",
          len(enable_fields) == 8 and all(getattr(cfg, f) is False for f in enable_fields),
          f"开关数={len(enable_fields)}, 全部 false="
          f"{all(getattr(cfg, f) is False for f in enable_fields)}")
    res_default = tick_extensions()
    check("A_default_tick_noop",
          res_default.get("skipped") is True and res_default["enabled"] is False
          and not res_default.get("steps"),
          f"enabled={res_default['enabled']}, skipped={res_default.get('skipped')}, "
          f"steps={len(res_default.get('steps', {}))}")

    cli = subprocess.run([sys.executable, os.path.join(_DEMO, "extension_cli.py"), "--tick"],
                         capture_output=True, text=True, timeout=90)
    cli_ok = cli.returncode == 0
    if cli_ok:
        try:
            cli_ok = json.loads(cli.stdout).get("skipped") is True
        except Exception:
            cli_ok = False
    check("A_cli_tick_assembly", cli_ok,
          f"exit={cli.returncode}, stdout={cli.stdout[:120]!r}, stderr={cli.stderr[:120]!r}")

    # --forever 真启动：1.5 秒内应逐轮打印 no-op 日志（可观测），随后终止
    proc = subprocess.Popen(
        [sys.executable, os.path.join(_DEMO, "extension_cli.py"), "--forever"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)
        proc.terminate()
        out_forever, err_forever = proc.communicate(timeout=5)
    except Exception:
        proc.kill()
        out_forever, err_forever = proc.communicate()
    check("A_cli_forever_emits_each_tick",
          '"skipped": true' in out_forever and proc.returncode is not None,
          f"returncode={proc.returncode}, stdout={out_forever[:120]!r}, "
          f"stderr={err_forever[:120]!r}")

    with tempfile.TemporaryDirectory() as td:
        cfg_path = write_enabled_config(os.path.join(td, "enabled.yaml"))
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(store.SCHEMA)
        lib = LocalFSBackend(root=os.path.join(td, "library"))

        def fake_fetch(url, timeout=8.0):
            return FetchResult(url, 200, BODIES[url], None, None, time.time(), None)

        res = tick_extensions(cfg_path, conn=conn, fetcher=fake_fetch,
                              judge=HumanJudge(), bridge=lib)
        steps = res.get("steps", {})
        check("A_all_seven_steps_ran",
              len(steps) == 7 and all(s.get("ok") for s in steps.values()),
              f"步骤={json.dumps({k: v.get('ok') for k, v in steps.items()}, ensure_ascii=False)}")
        check("A_collect_and_clean",
              steps.get("collect", {}).get("fetched") == 2
              and steps.get("clean", {}).get("count") == 2,
              f"采集成功={steps.get('collect', {}).get('fetched')}, "
              f"清洗={steps.get('clean', {}).get('count')}")
        check("A_gate_dedup_and_stage",
              steps.get("gate_dedup", {}).get("accepted") == 2
              and len(steps.get("stage", {}).get("staged_ids", [])) == 2,
              f"通过门控={steps.get('gate_dedup', {}).get('accepted')}, "
              f"暂存={steps.get('stage', {}).get('staged_ids')}")
        staged = store_kb.list_staging(conn)
        check("A_staging_has_provenance_source",
              len(staged) == 2 and all(str(r["source_url"]).startswith("https://") for r in staged),
              f"staging 行数={len(staged)}, url={[r['source_url'] for r in staged]}")

        # 幂等：相同输入再跑一次，去重应拦下全部
        again = tick_extensions(cfg_path, conn=conn, fetcher=fake_fetch,
                                judge=HumanJudge(), bridge=lib)
        s2 = again["steps"]
        check("A_dedup_idempotent",
              s2.get("gate_dedup", {}).get("accepted") == 0
              and len(s2.get("gate_dedup", {}).get("duplicates", [])) == 2,
              f"第二次 accepted={s2.get('gate_dedup', {}).get('accepted')}, "
              f"duplicates={s2.get('gate_dedup', {}).get('duplicates')}")

        # 精选真执行：approved 候选经 judge → NEED_HUMAN 人终审队列
        conn.execute("UPDATE kb_staging SET state='approved'")
        conn.commit()
        third = tick_extensions(cfg_path, conn=conn, fetcher=fake_fetch,
                                judge=HumanJudge(), bridge=lib)
        cur = third["steps"].get("curation", {})
        ver = third["steps"].get("verify", {})
        check("A_curation_runs",
              cur.get("ok") and cur.get("candidates") == 2
              and len(cur.get("need_human", [])) == 2,
              f"candidates={cur.get('candidates')}, need_human={len(cur.get('need_human', []))}")
        check("A_verify_step_runs",
              ver.get("ok") and len(ver.get("checks", {})) == 5,
              f"report_ok={ver.get('report_ok')}, checks={list(ver.get('checks', {}).keys())}")
        loop = run_forever(cfg_path, max_ticks=2, sleep_fn=lambda _: None,
                           tick_fn=lambda _: {"ok": True})
        check("A_forever_loop", loop.get("ticks") == 2,
              f"run_forever(max_ticks=2) → ticks={loop.get('ticks')}")
        conn.close()

    boundaries.append("A：全程注入 mock fetcher + 内存 DB + HumanJudge + LocalFS，"
                      "非真实网络/真实凭证")
    passed = sum(1 for c in checks if c["pass"])
    return {"checks": checks, "passed": passed, "total": len(checks),
            "failed": len(checks) - passed, "boundaries": boundaries}


if __name__ == "__main__":
    rep = run()
    for c in rep["checks"]:
        print(("PASS " if c["pass"] else "FAIL ") + c["name"] + " | " + c["evidence"])
    print(f"\n总汇总：{rep['passed']}/{rep['total']} PASS，{rep['failed']} FAIL")
    for b in rep["boundaries"]:
        print("边界：" + b)
    sys.exit(1 if rep["failed"] else 0)
