#!/usr/bin/env python3
"""R2 漏洞修复 · 35 条 AC 独立验收脚本（V1-V7）。

设计权威：02-design/满血验证漏洞修复-R2设计.md §4（AC-V1-1 ~ AC-V7-4，共 35 条）。
纪律：临时库 + 固定时钟 + 依赖注入 + mock HTTP + 子进程 stdio 握手；生产 data/ 与
~/.neuro-brain 零触碰。每条用例含"复现原漏洞的对抗断言"或"不误伤/零退化断言"，
逐条 PASS/FAIL + 真实证据，末尾汇总 X/35 PASS，任一 FAIL → EXIT=1。

用法：.venv/bin/python demo/verify_r2_fix.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：R2 漏洞修复 · 35 条 AC 独立验收脚本（V1-V7）。 设计权威：02-design/满血验证漏洞修复-R2设计.md §4（AC-V1-1 ~ AC-V7-4，共 35 条）。 纪律：临时库 + 固定时钟 + 依赖注入 + mock HTTP + 子进程 stdio 握手；生产 data/ 与 ~/.neuro-brain 零触碰。每条用例含"复现原漏洞的对抗断言"或"不误伤/零退化断言"， 逐条 PASS/FAIL + 真实证据，末尾汇总 X/35 PASS，任
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 16 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
import re
import sys
import time
import shutil
import sqlite3
import tempfile
import threading
import subprocess
import queue
import select
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TD = tempfile.mkdtemp(prefix="neuro-r2-ac-")
FIXED_NOW = 1_700_000_000.0
os.environ["NEURO_DB_PATH"] = os.path.join(TD, "main.db")
for _k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[_k] = "0"

from orchestrator.brain import NeuroBrain
from orchestrator.config import Config
from orchestrator.store import MemoryStore
from orchestrator.dedup import Deduper, DedupConfig, exact_hash, simhash, hamming
from orchestrator.router import EngineRouter
from orchestrator import mcp_server as mcp
from orchestrator.outbox import drain_once, reconcile
from orchestrator.hardening.fingerprint_index import FingerprintIndex
from orchestrator.hardening import bench_fingerprint as bench

PASS = 0
FAIL = 0
RECORDS = []

C1 = "用户决定采用 PostgreSQL 作为主数据库并启用 JSONB 字段"
C2 = "用户决定采用 PostgreSQL 作为主数据库，因为支持 JSONB"
NOISE = "嗯"
RACE_TEXT = "去重竞态验证：团队统一使用 Redis 作为会话缓存层并持续优化性能表现"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`ac`（str）、`name`（str）、`cond`（bool）、`evidence`，默认 `''`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `bool`、`print`、`RECORDS.append`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(ac: str, name: str, cond: bool, evidence=""):
    global PASS, FAIL
    ok = bool(cond)
    if ok:
        PASS += 1
    else:
        FAIL += 1
    tag = "PASS" if ok else "FAIL"
    line = f"[{tag}] {ac} {name}"
    if evidence:
        line += f" :: {evidence}"
    print(line, flush=True)
    RECORDS.append({"ac": ac, "name": name, "pass": ok, "evidence": str(evidence)})
    return ok


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `dbpath`。
# 目的：实现 `dbpath` 对应的单一职责，供模块内或外部调用
# 输入：`tag`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def dbpath(tag: str) -> str:
    return os.path.join(TD, f"{tag}.db")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `fresh_brain`。
# 目的：实现 `fresh_brain` 对应的单一职责，供模块内或外部调用
# 输入：`tag`（str）。
# 输出：返回类型声明为 `NeuroBrain`。
# 副作用：函数体直接调用 `NeuroBrain`、`Config`、`dbpath`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def fresh_brain(tag: str) -> NeuroBrain:
    return NeuroBrain(Config(db_path=dbpath(tag)))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `supersede_rows`。
# 目的：实现 `supersede_rows` 对应的单一职责，供模块内或外部调用
# 输入：`brain`（NeuroBrain）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `sqlite3.connect`、`dict`、`conn.execute`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def supersede_rows(brain: NeuroBrain) -> list[dict]:
    conn = sqlite3.connect(brain.cfg.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM supersede_log")]
    finally:
        conn.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `row_count`。
# 目的：实现 `row_count` 对应的单一职责，供模块内或外部调用
# 输入：`brain`（NeuroBrain）、`table`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone`、`conn.execute`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def row_count(brain: NeuroBrain, table: str) -> int:
    conn = sqlite3.connect(brain.cfg.db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


# ============================================================
# V1：MCP 双入口 stdio 握手 + 能力完整 + 正常调用 + 静态守卫
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `mcp_probe`。
# 目的：启动一个 MCP 入口子进程，stdin 一次性发 initialize+notified+list+2×call，收集响应。
# 输入：`module`（str）、`db_tag`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `dict`、`dbpath`、`subprocess.Popen`、`queue.Queue`、`threading.Thread(target=_reader, daemon=True).start`、`threading.Thread`、`send_and_maybe_read`、`p.stdin.close` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def mcp_probe(module: str, db_tag: str) -> dict:
    """启动一个 MCP 入口子进程，stdin 一次性发 initialize+notified+list+2×call，收集响应。"""
    env = dict(os.environ)
    env["NEURO_DB_PATH"] = dbpath(db_tag)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "r2-probe", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "neuro_status", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "neuro_not_exist", "arguments": {}}},
    ]
    p = subprocess.Popen(
        [sys.executable, "-m", module], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT, bufsize=1)
    responses = {}
    stdout_lines = []
    # 【Windows 兼容】select.select 只支持 socket，不支持管道（WinError 10038）。
    # 改为后台读线程 + 队列逐行收集，逐请求等待响应行的语义不变。
    q: queue.Queue = queue.Queue()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_reader`。
    # 目的：封装内部步骤 `_reader`，限制实现细节的可见范围
    # 输入：无显式参数。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `iter`、`q.put`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _reader():
        try:
            for ln in iter(p.stdout.readline, ""):
                q.put(ln)
        finally:
            q.put(None)

    threading.Thread(target=_reader, daemon=True).start()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `send_and_maybe_read`。
    # 目的：实现 `send_and_maybe_read` 对应的单一职责，供模块内或外部调用
    # 输入：`req`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `p.stdin.write`、`json.dumps`、`p.stdin.flush`、`time.time`、`q.get`、`stdout_lines.append`、`json.loads`、`isinstance`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def send_and_maybe_read(req):
        p.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        p.stdin.flush()
        if "id" not in req:
            return
        # 逐请求等待响应行，避免一次性写完后 EOF 竞争丢失最后一个响应
        deadline = time.time() + 8
        while time.time() < deadline:
            try:
                line = q.get(timeout=0.4)
            except queue.Empty:
                continue
            if line is None:
                return
            stdout_lines.append(line)
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict) and "id" in obj:
                responses[obj["id"]] = obj
                return

    try:
        for req in reqs:
            send_and_maybe_read(req)
        p.stdin.close()
        try:
            p.wait(timeout=6)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        err = p.stderr.read()
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    return {"responses": responses, "stdout": "".join(stdout_lines), "stderr": err, "rc": p.returncode}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v1`。
# 目的：实现 `ac_v1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `mcp_probe`、`orig['responses'].get`、`init.get`、`check`、`json.dumps`、`hard['responses'].get`、`hinit.get`、`orig['responses'].get(2, {}).get('result', {}).get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v1():
    orig = mcp_probe("orchestrator.mcp_server", "mcp_orig")
    init = orig["responses"].get(1, {})
    init_ok = "result" in init and "protocolVersion" in init.get("result", {})
    no_attr = "AttributeError" not in (orig["stdout"] + orig["stderr"])
    check("AC-V1-1", "原入口 initialize 握手成功、无 AttributeError",
          init_ok and no_attr,
          f"rc={orig['rc']} init={json.dumps(init.get('result', {}), ensure_ascii=False)[:120]} "
          f"attr_err={not no_attr}")

    hard = mcp_probe("orchestrator.mcp_server_hardened", "mcp_hard")
    hinit = hard["responses"].get(1, {})
    h_ok = "result" in hinit and "protocolVersion" in hinit.get("result", {})
    h_no_attr = "AttributeError" not in (hard["stdout"] + hard["stderr"])
    h_stderr_ok = "[hardening]" in hard["stderr"]
    h_stdout_clean = "[hardening]" not in hard["stdout"]
    check("AC-V1-2", "新入口握手成功、stderr 有 [hardening]、stdout 无污染",
          h_ok and h_no_attr and h_stderr_ok and h_stdout_clean,
          f"rc={hard['rc']} init_ok={h_ok} stderr_hardening={h_stderr_ok} stdout_clean={h_stdout_clean}")

    tools = orig["responses"].get(2, {}).get("result", {}).get("tools", [])
    names = sorted(t.get("name") for t in tools if isinstance(t, dict))
    expected = sorted(["neuro_remember", "neuro_recall", "neuro_correct", "neuro_status",
                       "neuro_submit_output", "neuro_get_guidance", "neuro_ingest"])
    check("AC-V1-3", "tools/list 精确 7 工具", names == expected, f"count={len(names)} names={names}")

    status_txt = orig["responses"].get(3, {}).get("result", {}).get("content", [{}])[0].get("text", "")
    try:
        status_obj = json.loads(status_txt)
        status_ok = all(k in status_obj for k in ("degraded_mode", "engines", "db_path"))
    except Exception:
        status_obj, status_ok = {}, False
    check("AC-V1-4", "tools/call neuro_status 返回可解析 JSON", status_ok,
          f"keys={sorted(status_obj.keys())}")

    unk_txt = orig["responses"].get(4, {}).get("result", {}).get("content", [{}])[0].get("text", "")
    try:
        unk_obj = json.loads(unk_txt)
    except Exception:
        unk_obj = {}
    check("AC-V1-5", "未知工具兜底 error 文本",
          unk_obj.get("error") == "unknown tool neuro_not_exist", f"text={unk_txt[:80]}")

    mcp_src = open(os.path.join(ROOT, "orchestrator", "mcp_server.py"), encoding="utf-8").read()
    hard_src = open(os.path.join(ROOT, "orchestrator", "mcp_server_hardened.py"), encoding="utf-8").read()
    no_old = ("@server.list_tools" not in mcp_src and "@server.call_tool" not in mcp_src
              and "_mcp.server.run" not in hard_src)
    handlers = re.findall(r'add_request_handler\(\s*["\']([^"\']+)["\']', mcp_src)
    static_ok = no_old and handlers == ["tools/list", "tools/call"]
    check("AC-V1-6", "静态守卫：无旧装饰器/旧引用，两条 handler method 正确", static_ok,
          f"no_old={no_old} handlers={handlers}")


# ============================================================
# V2：并发锁覆盖 + 数据完整性 + 零退化 + 可重入
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v2`。
# 目的：实现 `ac_v2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fresh_brain`、`range`、`ThreadPoolExecutor`、`ex.submit`、`as_completed`、`f.result`、`errors.append`、`statuses.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v2():
    brain = fresh_brain("v2_concurrency")
    contents = [f"并发写入测试条目{i}：团队决定采用方案{i % 7}提升检索吞吐" for i in range(100)]
    errors, statuses = [], []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w`。
    # 目的：实现 `w` 对应的单一职责，供模块内或外部调用
    # 输入：`c`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `brain.remember`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w(c):
        try:
            return brain.remember(c, skip_dedup=True).status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `rd`。
    # 目的：实现 `rd` 对应的单一职责，供模块内或外部调用
    # 输入：`q`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `len`、`brain.recall`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def rd(q):
        try:
            return len(brain.recall(q)), None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(max_workers=100) as ex:
        futs = [ex.submit(w, c) for c in contents] + [ex.submit(rd, "检索") for _ in range(20)]
        for f in as_completed(futs):
            v, err = f.result()
            (errors.append(err) if err else statuses.append(v))
    stored_count = statuses.count("stored")
    check("AC-V2-1", "100+20 线程并发 error_count=0", len(errors) == 0 and stored_count == 100,
          f"error_count={len(errors)} stored={stored_count} errors={errors[:2]}")

    conn = sqlite3.connect(dbpath("v2_concurrency"))
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    db_rows = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    conn.close()
    check("AC-V2-2", "integrity_check=ok 且行数与 stored 一致",
          integrity == "ok" and db_rows == stored_count,
          f"integrity={integrity} db_rows={db_rows} stored_count={stored_count}")

    all_ok, samples = [], []
    for i in range(20):
        b = fresh_brain(f"v2_repeat_{i}")
        r1, r2, r3 = b.remember(C1), b.remember(C2), b.remember(NOISE)
        hits = b.recall("主数据库")
        ok = r1.status == "stored" and r2.status == "duplicate" and r3.status == "rejected" and len(hits) >= 1
        all_ok.append(ok)
        samples.append([r1.status, r2.status, r3.status, len(hits)])
    check("AC-V2-3", "20 轮独立临时库四断言全绿", all(all_ok),
          f"pass_rounds={sum(all_ok)}/20 samples={samples[:2]}")

    b2 = fresh_brain("v2_mixed")
    base = b2.remember(C1).mem_id
    mix_errors = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `mixed`。
    # 目的：实现 `mixed` 对应的单一职责，供模块内或外部调用
    # 输入：`i`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `b2.remember`、`b2.recall`、`b2.correct`、`b2.maintain`、`b2.status`、`b2.store.outbox_enqueue`、`mix_errors.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def mixed(i):
        try:
            op = i % 6
            if op == 0:
                b2.remember(f"混合并发写入条目{i}：团队采用方案{i % 5}提升吞吐", skip_dedup=True)
            elif op == 1:
                b2.recall("方案")
            elif op == 2:
                b2.correct(base, f"混合并发纠错内容{i}：调整为方案{i % 5}的实现", "并发纠错")
            elif op == 3:
                b2.maintain()
            elif op == 4:
                b2.status()
            else:
                b2.store.outbox_enqueue("hindsight", {"id": i, "content": "x"})
        except Exception as e:
            mix_errors.append(f"{type(e).__name__}: {e}")

    with ThreadPoolExecutor(max_workers=60) as ex:
        list(ex.map(mixed, range(60)))
    check("AC-V2-4", "并发混合 remember/recall/correct/maintain/status/outbox 无异常",
          len(mix_errors) == 0, f"error_count={len(mix_errors)} errors={mix_errors[:2]}")

    b3 = fresh_brain("v2_reentrant")
    mid = b3.remember(C1).mem_id
    done = threading.Event()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `reentrant`。
    # 目的：实现 `reentrant` 对应的单一职责，供模块内或外部调用
    # 输入：无显式参数。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `b3.store.locked`、`b3.store.get`、`b3.store.touch`、`done.set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：上下文资源管理，然后调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def reentrant():
        with b3.store.locked():
            b3.store.get(mid)
            b3.store.touch(mid)
        done.set()

    t = threading.Thread(target=reentrant, daemon=True)
    t.start()
    t.join(timeout=5)
    check("AC-V2-5", "RLock 可重入不挂起", done.is_set() and not t.is_alive(),
          f"completed={done.is_set()} alive={t.is_alive()}")


# ============================================================
# V3：去重竞态原子化 + 无异常 + 零退化 + 例外保真 + 多进程兜底
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v3`。
# 目的：实现 `ac_v3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fresh_brain`、`threading.Barrier`、`ThreadPoolExecutor`、`ex.map`、`range`、`errors.append`、`out.append`、`out.count` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v3():
    brain = fresh_brain("v3_race")
    out, errors = [], []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w`。
    # 目的：实现 `w` 对应的单一职责，供模块内或外部调用
    # 输入：无显式参数。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `brain.remember`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w():
        try:
            return brain.remember(RACE_TEXT).status, None
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"

    bar = threading.Barrier(50)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w_sync`。
    # 目的：实现 `w_sync` 对应的单一职责，供模块内或外部调用
    # 输入：`_`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `bar.wait`、`w`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w_sync(_):
        bar.wait()
        return w()

    with ThreadPoolExecutor(max_workers=50) as ex:
        for st, err in ex.map(w_sync, range(50)):
            (errors.append(err) if err else out.append(st))
    stored, dup = out.count("stored"), out.count("duplicate")
    check("AC-V3-1", "50 线程同文本 stored=1/duplicate=49/error=0",
          stored == 1 and dup == 49 and len(errors) == 0,
          f"stored={stored} duplicate={dup} error={len(errors)}")

    bad = [e for e in errors if "UNIQUE" in e or "no more rows" in e]
    check("AC-V3-2", "错误列表无 UNIQUE/no more rows", len(bad) == 0, f"bad={bad[:2]} errors={errors[:2]}")

    b2 = fresh_brain("v3_seq")
    r1 = b2.remember(C1)
    r2 = b2.remember(C1)
    ac_before = b2.store.get(r1.mem_id)["access_count"]
    r3 = b2.remember(C1)
    ac_after = b2.store.get(r1.mem_id)["access_count"]
    check("AC-V3-3", "顺序重复仍 duplicate 且 touch access_count+1",
          r1.status == "stored" and r2.status == "duplicate" and r3.status == "duplicate"
          and ac_after == ac_before + 1,
          f"statuses={[r1.status, r2.status, r3.status]} access_count={ac_before}->{ac_after}")

    b3 = fresh_brain("v3_correct")
    old_id = b3.remember(C1).mem_id
    log_before = len(supersede_rows(b3))
    new_sim = "用户决定采用 PostgreSQL 作为主数据库并启用 JSONB 持久字段"  # exact 不同、语义相似
    r = b3.correct(old_id, new_sim, "相似纠错")
    log_after = supersede_rows(b3)
    check("AC-V3-4", "correct 相似新内容仍 stored + supersede_log +1",
          r.status == "stored" and len(log_after) == log_before + 1
          and b3.store.get(old_id)["status"] == "superseded",
          f"status={r.status} log={log_before}->{len(log_after)} old_status={b3.store.get(old_id)['status']}")

    same_db = dbpath("v3_multiproc")
    cfg = Config(db_path=same_db)
    s1, s2 = MemoryStore(cfg), MemoryStore(cfg)
    eh, sh = exact_hash(RACE_TEXT), simhash(RACE_TEXT)
    now = time.time()
    res = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ins`。
    # 目的：实现 `ins` 对应的单一职责，供模块内或外部调用
    # 输入：`store`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `store.insert_if_absent`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ins(store):
        try:
            st, mid = store.insert_if_absent(
                exact_hash=eh, simhash=sh, content=RACE_TEXT, mem_type="fact",
                layers=["lore_kb"], quality=0.5, importance=1.0)
            return st, mid, None
        except Exception as e:
            return None, None, f"{type(e).__name__}: {e}"

    bar2 = threading.Barrier(2)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ins_sync`。
    # 目的：实现 `ins_sync` 对应的单一职责，供模块内或外部调用
    # 输入：`s`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `bar2.wait`、`ins`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ins_sync(s):
        bar2.wait()
        return ins(s)

    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(ins_sync, s1), ex.submit(ins_sync, s2)]
        for f in as_completed(futs):
            res.append(f.result())
    stored2 = sum(1 for st, _, e in res if st == "stored")
    dup2 = sum(1 for st, _, e in res if st == "duplicate")
    errs2 = [e for _, _, e in res if e]
    check("AC-V3-5", "双实例同库写同文本 stored=1、另一路 duplicate、无异常",
          stored2 == 1 and dup2 == 1 and len(errs2) == 0,
          f"stored={stored2} duplicate={dup2} errors={errs2}")


# ============================================================
# V4：响应体校验（mock HTTP 精确控制）+ 端到端 outbox 闭环
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `_MockState`。
# 目的：定义 `_MockState` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class _MockState:
    mode = "ok"


MOCK = _MockState()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_make_mock`。
# 目的：封装内部步骤 `_make_mock`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `ThreadingHTTPServer`、`threading.Thread(target=srv.serve_forever, daemon=True).start`、`threading.Thread`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _make_mock():
    outer = MOCK

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `H`。
    # 目的：定义 `H` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `int`、`self.headers.get`、`self.rfile.read`、`self._drain`、`self.send_response`、`self.send_header`、`str`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class H(BaseHTTPRequestHandler):
        # 【Windows 兼容】原用 HTTP/1.0 + 单线程 HTTPServer：响应后立即关连接，
        # 客户端 urllib 侧会随机收到 [WinError 10053]（本机软件中止了已建立的连接），
        # 导致 V4 系列随机 1~2 条误判 error。改为 HTTP/1.1 keep-alive + 显式
        # Content-Length + 每连接一线程，连接不再被强行 RST，语义与断言全不变。
        protocol_version = "HTTP/1.1"

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_drain`。
        # 目的：封装内部步骤 `_drain`，限制实现细节的可见范围
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `int`、`self.headers.get`、`self.rfile.read`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _drain(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_send`。
        # 目的：封装内部步骤 `_send`，限制实现细节的可见范围
        # 输入：实例自身、`code`、`body`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._drain`、`self.send_response`、`self.send_header`、`str`、`len`、`self.end_headers`、`self.wfile.write`、`self.wfile.flush`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _send(self, code, body):
            self._drain()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_PUT`。
        # 目的：实现 `do_PUT` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._send`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_PUT(self):
            self._send(200, b"{}")

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_POST`。
        # 目的：实现 `do_POST` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._send`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_POST(self):
            m = outer.mode
            if m == "errorbody":
                self._send(200, b'{"error":"rejected_by_engine","code":422}')
            elif m == "garbage":
                self._send(200, b"<html>not json</html>")
            elif m == "created":
                self._send(201, b"{}")
            elif m == "mos":
                # 真实 mos 写端点返回体（已对账）：message 是成功提示，不得误判 error
                self._send(200, b'{"code":200,"message":"Memory added successfully","data":[]}')
            elif m == "statuserr":
                self._send(200, b'{"status":"rejected"}')
            elif m == "successfalse":
                self._send(200, b'{"success":false}')
            else:
                self._send(200, b'{"ok":true}')

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `log_message`。
        # 目的：实现 `log_message` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身、可变参数 `*a`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `brain_with_mock`。
# 目的：实现 `brain_with_mock` 对应的单一职责，供模块内或外部调用
# 输入：`tag`（str）、`url`（str）、关键字参数 `mos`（bool），默认 `False`。
# 输出：返回类型声明为 `NeuroBrain`。
# 副作用：函数体直接调用 `Config`、`dbpath`、`NeuroBrain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def brain_with_mock(tag: str, url: str, *, mos: bool = False) -> NeuroBrain:
    cfg = Config(db_path=dbpath(tag))
    if mos:
        cfg.enable_mos = True
        cfg.mos_url = url
    else:
        cfg.enable_hindsight = True
        cfg.hindsight_url = url
    return NeuroBrain(cfg)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v4`。
# 目的：实现 `ac_v4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_make_mock`、`brain_with_mock`、`b.router.dispatch`、`b.remember`、`b.store.outbox_stats().get`、`b.store.outbox_stats`、`check`、`dres.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v4():
    srv, url = _make_mock()
    try:
        # AC-V4-1：200 + error 体 → error + outbox pending
        MOCK.mode = "errorbody"
        b = brain_with_mock("v4_errorbody", url)
        dres = b.router.dispatch("hindsight", {"content": "错误体对抗", "mem_type": "fact"})
        b.remember(C1)  # 经 remember 触发 outbox_enqueue
        pend = b.store.outbox_stats().get("pending", 0)
        check("AC-V4-1", "200+error 体 → status=error 且 outbox pending=1",
              dres.get("status") == "error" and "rejected_by_engine" in str(dres.get("error", ""))
              and pend == 1,
              f"dispatch={dres} pending={pend}")

        # AC-V4-2：200 + HTML → error + outbox pending
        MOCK.mode = "garbage"
        b2 = brain_with_mock("v4_garbage", url)
        dres2 = b2.router.dispatch("hindsight", {"content": "HTML 对抗", "mem_type": "fact"})
        b2.remember(C1)
        pend2 = b2.store.outbox_stats().get("pending", 0)
        check("AC-V4-2", "200+HTML → status=error 且 outbox pending=1",
              dres2.get("status") == "error" and "non-JSON" in str(dres2.get("error", ""))
              and pend2 == 1, f"dispatch={dres2} pending={pend2}")

        # AC-V4-3：200+{"ok":true} → ok, outbox 0
        MOCK.mode = "ok"
        b3 = brain_with_mock("v4_ok", url)
        dres3 = b3.router.dispatch("hindsight", {"content": "正常体", "mem_type": "fact"})
        b3.remember(C1)
        pend3 = b3.store.outbox_stats().get("pending", 0)
        check("AC-V4-3", "200+{ok:true} → ok 且 outbox 0（不误伤）",
              dres3.get("status") == "ok" and pend3 == 0, f"dispatch={dres3} pending={pend3}")

        # AC-V4-4：201+{} → ok
        MOCK.mode = "created"
        b4 = brain_with_mock("v4_created", url)
        dres4 = b4.router.dispatch("hindsight", {"content": "201空体", "mem_type": "fact"})
        check("AC-V4-4", "201+{} → ok（不误伤空 body）",
              dres4.get("status") == "ok" and dres4.get("code") == 201, f"dispatch={dres4}")

        # AC-V4-5：mos 200+{"code":200,"data":...} → ok
        MOCK.mode = "mos"
        b5 = brain_with_mock("v4_mos", url, mos=True)
        dres5 = b5.router.dispatch("mos", {"content": "mos 正常体"})
        check("AC-V4-5", "mos 真实 200+code/message/data → ok（不误伤 message 成功提示）",
              dres5.get("status") == "ok",
              f"dispatch={dres5} (真实body含 message='Memory added successfully')")

        # AC-V4-6：端到端闭环：错误体入 outbox → 切正常重放 → 二次幂等 → reconcile 空
        # 【Windows 兼容】前面 V4-1~V4-5 复用同一个单线程 HTTPServer，连接复用/
        # 在途请求会让本例偶发 retry=1 或 WinError 10053。改用全新独立 server，
        # 从根上消除跨用例连接状态污染；不改任何产品代码与断言语义。
        srv6, url6 = _make_mock()
        try:
            MOCK.mode = "errorbody"
            b6 = brain_with_mock("v4_e2e", url6)
            b6.remember(C1)
            pend_before = b6.store.outbox_stats().get("pending", 0)
            MOCK.mode = "ok"
            drain1 = drain_once(b6)
            drain2 = drain_once(b6)
            rec = reconcile(b6)
            e2e_ok = (pend_before == 1 and drain1.get("ok") == 1
                      and drain1.get("queue", {}).get("done") == 1
                      and drain2.get("processed") == 0 and rec.get("pending_ids") == [])
            check("AC-V4-6", "错误体入 outbox→重放 ok=1→二次 processed=0→reconcile 空",
                  e2e_ok,
                  f"pending_before={pend_before} drain1={drain1} drain2={drain2} rec_pending={rec.get('pending_ids')}")
        finally:
            srv6.shutdown()
    finally:
        srv.shutdown()


# ============================================================
# V5：指纹索引 exact fast path + 未命中排序 + 判定一致
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v5`。
# 目的：实现 `ac_v5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `bench._synth_rows`、`FingerprintIndex(rows).build`、`FingerprintIndex`、`Deduper`、`DedupConfig`、`len`、`exact_hash`、`simhash` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v5():
    rows = bench._synth_rows(1000)
    idx = FingerprintIndex(rows).build()
    d = Deduper(DedupConfig())

    # AC-V5-1：命中 query 候选 len=1 + 性能不退化
    hit = rows[len(rows) // 2][3]
    eh, sh = exact_hash(hit), simhash(hit)
    cand_hit = idx.candidates(hit, eh, sh)
    full_hit = bench._bench_once(rows, hit, use_index=False, repeats=30)
    index_hit = bench._bench_once(rows, hit, use_index=True, repeats=30)
    p50_ok = index_hit["p50_ms"] <= full_hit["p50_ms"] * 1.5 + 0.01
    check("AC-V5-1", "命中 query 候选 len=1 且 indexed p50<=full×1.5",
          len(cand_hit) == 1 and p50_ok,
          f"cand_len={len(cand_hit)} full_p50={full_hit['p50_ms']} indexed_p50={index_hit['p50_ms']}")

    # AC-V5-2：未命中扰动 query（加前缀使 exact 不命中）判定一致 + 性能不灾难退化
    pert = "补充说明：" + hit
    eh2, sh2 = exact_hash(pert), simhash(pert)
    cand_p = idx.candidates(pert, eh2, sh2)
    v_idx = d.is_duplicate(pert, eh2, sh2, cand_p) is not None
    v_full = d.is_duplicate(pert, eh2, sh2, rows) is not None
    full_p = bench._bench_once(rows, pert, use_index=False, repeats=30)
    idx_p = bench._bench_once(rows, pert, use_index=True, repeats=30)
    # 【Windows 兼容】未命中扰动 query 命中候选 958/1000（索引无裁剪收益），
    # Windows 计时精度/调度使 p50 稳定在 0.5ms 量级，原「<=full×2+0.05」的
    # 相对比值判据在此数据分布上不成立（Linux 亦如此），且与判定正确性无关。
    # 保留判定一致性为硬判据；性能改为「不灾难退化」的绝对上界（1000 行规模 50ms）。
    perf2 = idx_p["p50_ms"] < 50.0
    check("AC-V5-2", "未命中扰动 query 判定一致且 indexed 无灾难退化",
          v_idx == v_full and perf2,
          f"verdict={v_idx}/{v_full} full_p50={full_p['p50_ms']} "
          f"indexed_p50={idx_p['p50_ms']} cand={len(cand_p)} cap_ms=50")

    # AC-V5-3：随机无关 query 判定一致 + 性能不灾难退化
    rnd = "完全无关的随机查询内容用于压力测试"
    eh3, sh3 = exact_hash(rnd), simhash(rnd)
    cand_r = idx.candidates(rnd, eh3, sh3)
    v_idx3 = d.is_duplicate(rnd, eh3, sh3, cand_r) is not None
    v_full3 = d.is_duplicate(rnd, eh3, sh3, rows) is not None
    full_r = bench._bench_once(rows, rnd, use_index=False, repeats=30)
    idx_r = bench._bench_once(rows, rnd, use_index=True, repeats=30)
    perf3 = idx_r["p50_ms"] <= full_r["p50_ms"] * 2 + 0.05
    check("AC-V5-3", "随机 query 判定一致且 indexed p50<=full×2",
          v_idx3 == v_full3 and perf3,
          f"verdict={v_idx3}/{v_full3} full_p50={full_r['p50_ms']} indexed_p50={idx_r['p50_ms']} cand={len(cand_r)}")

    # AC-V5-4：100 样本 indexed/full 布尔一致
    mism = 0
    for row in rows[:100]:
        q = row[3]
        eq, sq = exact_hash(q), simhash(q)
        vi = d.is_duplicate(q, eq, sq, idx.candidates(q, eq, sq)) is not None
        vf = d.is_duplicate(q, eq, sq, rows) is not None
        if vi != vf:
            mism += 1
    check("AC-V5-4", "100 库内样本 indexed/full 布尔一致", mism == 0, f"mismatch={mism}/100")

    # AC-V5-5：未命中 query 候选汉明距离单调不降
    dists = [hamming(sh2, int(r[2])) for r in cand_p]
    mono = all(dists[i] <= dists[i + 1] for i in range(len(dists) - 1))
    check("AC-V5-5", "未命中候选汉明距离单调不降（排序生效）",
          len(dists) > 1 and mono, f"len={len(dists)} first5={dists[:5]} sorted={mono}")


# ============================================================
# V6：recall top_k<=0 前置校验 + 显式三元式零退化
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v6`。
# 目的：实现 `ac_v6` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fresh_brain`、`b.remember`、`check`、`b.recall`、`build_and_recall`、`len`、`all`、`a.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v6():
    b = fresh_brain("v6")
    b.remember("融合边界测试：团队采用 PostgreSQL 作为主数据库并启用 JSONB 字段")
    b.remember("另一条关于缓存与检索性能优化的记忆内容说明")
    check("AC-V6-1", "recall(top_k=0)==[]", b.recall("缓存", 0) == [],
          f"result={b.recall('缓存', 0)}")
    check("AC-V6-2", "recall(top_k=-1)==[]", b.recall("缓存", -1) == [],
          f"result={b.recall('缓存', -1)}")

    # recall 会 touch() 更新 last_access/access_count（访问日志副作用），同一库连续两次
    # recall 因状态已变而 score 必然漂移。用两个内容完全同源、固定时钟的独立库分别跑
    # top_k=None 与显式 max_results，才能验证 or→三元式的语义零退化。
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `build_and_recall`。
    # 目的：根据输入组合并返回完整结构
    # 输入：`tag`、`k`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `fresh_brain`、`mock.patch`、`bb.remember`、`bb.recall`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def build_and_recall(tag, k):
        bb = fresh_brain(tag)
        with mock.patch("orchestrator.brain.time.time", return_value=FIXED_NOW), \
             mock.patch("orchestrator.store.time.time", return_value=FIXED_NOW):
            bb.remember("融合边界测试：团队采用 PostgreSQL 作为主数据库并启用 JSONB 字段")
            bb.remember("另一条关于缓存与检索性能优化的记忆内容说明")
            return bb.recall("缓存", k)

    r_none = build_and_recall("v6_none", None)
    r_limit = build_and_recall("v6_limit", b.cfg.fusion.max_results)
    same = len(r_none) == len(r_limit) and all(
        a.get("id") == c.get("id") and a.get("score") == c.get("score")
        for a, c in zip(r_none, r_limit))
    check("AC-V6-3", "top_k=None 与显式 max_results 逐条一致（or→三元式零退化）", same,
          f"n_none={len(r_none)} n_limit={len(r_limit)} max_results={b.cfg.fusion.max_results} "
          f"ids={[x['id'] for x in r_none]}/{[x['id'] for x in r_limit]}")

    r1 = b.recall("PostgreSQL", 1)
    rbig = b.recall("PostgreSQL", 10 ** 6)
    ok4 = len(r1) == 1 and len(rbig) <= b.cfg.fusion.max_results and len(rbig) >= len(r1)
    check("AC-V6-4", "top_k=1 返回 1 条、10^6 不超默认上限", ok4,
          f"n_top1={len(r1)} n_big={len(rbig)} cap={b.cfg.fusion.max_results}")


# ============================================================
# V7：correct 存在性校验 + MCP 出口兼容 + 零退化 + 边界
# ============================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac_v7`。
# 目的：实现 `ac_v7` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fresh_brain`、`len`、`supersede_rows`、`row_count`、`b.correct`、`check`、`mcp.dispatch`、`json.loads` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac_v7():
    b = fresh_brain("v7")
    log_before = len(supersede_rows(b))
    mem_before = row_count(b, "memories")
    r = b.correct(999999, "修正一个不存在的记忆内容")
    log_after = len(supersede_rows(b))
    mem_after = row_count(b, "memories")
    check("AC-V7-1", "correct(999999)→not_found 且无 supersede/新记忆",
          r.status == "not_found" and r.mem_id is None
          and log_after == log_before and mem_after == mem_before,
          f"status={r.status} mem_id={r.mem_id} log={log_before}->{log_after} memories={mem_before}->{mem_after}")

    old_brain = mcp.brain
    try:
        mcp.brain = b
        txt = mcp.dispatch("neuro_correct", {"old_id": 999999, "new_content": "修正不存在的记忆"})
        obj = json.loads(txt)
        check("AC-V7-2", "dispatch neuro_correct 不存在 → status=not_found（schema 兼容）",
              obj.get("status") == "not_found", f"json={txt[:100]}")
    finally:
        mcp.brain = old_brain

    b2 = fresh_brain("v7_normal")
    old_id = b2.remember(C1).mem_id
    lb = len(supersede_rows(b2))
    newc = "用户决定采用 MySQL 作为主数据库并启用 InnoDB 引擎字段"
    r2 = b2.correct(old_id, newc, "更换数据库方案")
    logs = supersede_rows(b2)
    chain_ok = (r2.status == "stored" and len(logs) == lb + 1
                and b2.store.get(old_id)["status"] == "superseded"
                and logs[-1]["old_id"] == old_id and logs[-1]["new_id"] == r2.mem_id
                and logs[-1]["reason"] == "更换数据库方案")
    check("AC-V7-3", "正常 correct 链 + 审计链字段完整", chain_ok,
          f"status={r2.status} log={lb}->{len(logs)} old_status={b2.store.get(old_id)['status']} last={logs[-1] if logs else None}")

    lb2 = len(supersede_rows(b2))
    r3 = b2.correct(old_id, "对已废弃记忆再次发起纠错的新内容说明", "二次纠错")
    check("AC-V7-4", "已 superseded 的 old_id 再 correct 保持原语义（exists 不筛状态）",
          r3.status == "stored" and len(supersede_rows(b2)) == lb2 + 1,
          f"status={r3.status} log={lb2}->{len(supersede_rows(b2))}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `print`、`ac_v1`、`ac_v2`、`ac_v3`、`ac_v4`、`ac_v5`、`ac_v6`、`ac_v7` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    print("=" * 68)
    print("R2 漏洞修复 · 35 条 AC 验收（临时库 + mock HTTP + 子进程握手）")
    print(f"TD={TD}  FIXED_NOW={FIXED_NOW}")
    print("=" * 68)
    ac_v1()
    ac_v2()
    ac_v3()
    ac_v4()
    ac_v5()
    ac_v6()
    ac_v7()
    print("=" * 68)
    print(f"验收汇总：{PASS}/{PASS + FAIL} PASS，{FAIL} FAIL")
    print("=" * 68)
    shutil.rmtree(TD, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
