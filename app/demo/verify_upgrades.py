"""一条命令验证三项升级（A 自动调度 / B 判定器 / C 资料库），全部 mock 方式。

用法：.venv/bin/python demo/verify_upgrades.py
打印 PASS/FAIL 汇总 + 证据；失败退出码 1。
边界：真实 DeepSeek 与真实资料库账号均未测（无凭证），本脚本不伪造真实连接。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：一条命令验证三项升级（A 自动调度 / B 判定器 / C 资料库），全部 mock 方式。 用法：.venv/bin/python demo/verify_upgrades.py 打印 PASS/FAIL 汇总 + 证据；失败退出码 1。 边界：真实 DeepSeek 与真实资料库账号均未测（无凭证），本脚本不伪造真实连接。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `write_enabled_config`。
# 目的：写入目标结构或持久化载体
# 输入：`path`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `open`、`f.write`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `runner`、`check`、`boundaries.append`、`load_config`、`dataclasses.fields`、`f.name.startswith`、`len`、`all` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后条件分支，然后异常处理或降级，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run() -> dict:
    checks: list[dict] = []
    boundaries: list[str] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `check`。
    # 目的：检查给定对象或状态是否满足约束
    # 输入：`name`（str）、`ok`（bool）、`evidence`（str）。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `checks.append`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # --forever 真启动：等待首个 JSON 轮次输出后再终止。固定 sleep 1.5 秒会把
    # 较慢机器上的首次导入误判为失败；用独立读线程等待首行，既保留真实进程
    # 可观测性，又能稳定覆盖中文注释后略长的模块加载时间。
    proc = subprocess.Popen(
        [sys.executable, os.path.join(_DEMO, "extension_cli.py"), "--forever"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    first_lines: list[str] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `read_first_line`。
    # 目的：读取常驻 CLI 的第一行 stdout；输入为子进程管道，无外部副作用。
    # 输入：无显式参数。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `proc.stdout.readline`、`first_lines.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def read_first_line() -> None:
        """读取常驻 CLI 的第一行 stdout；输入为子进程管道，无外部副作用。"""
        line = proc.stdout.readline() if proc.stdout is not None else ""
        if line:
            first_lines.append(line)

    reader = threading.Thread(target=read_first_line, daemon=True)
    try:
        reader.start()
        reader.join(timeout=10)
        proc.terminate()
        out_forever, err_forever = proc.communicate(timeout=5)
    except Exception:
        proc.kill()
        out_forever, err_forever = proc.communicate()
    out_forever = "".join(first_lines) + (out_forever or "")
    check("A_cli_forever_emits_each_tick",
          '"enabled": true' in out_forever and proc.returncode is not None,
          f"returncode={proc.returncode}, stdout={out_forever[:120]!r}, "
          f"stderr={err_forever[:120]!r}")

    with tempfile.TemporaryDirectory() as td:
        cfg_path = write_enabled_config(os.path.join(td, "enabled.yaml"))
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.executescript(store.SCHEMA)
        lib = LocalFSBackend(root=os.path.join(td, "library"))

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `fake_fetch`。
        # 目的：实现 `fake_fetch` 对应的单一职责，供模块内或外部调用
        # 输入：`url`、`timeout`，默认 `8.0`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `FetchResult`、`time.time`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
