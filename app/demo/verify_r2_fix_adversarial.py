#!/usr/bin/env python3
"""R2 漏洞修复 · 独立对抗复验（测试工程师，独立于编码者）。

纪律：
  - 不照抄 demo/verify_r2_fix.py 的 35 条 AC，全部自设计断言（ADV-*）。
  - 只用真实执行证据；每条 命令/条件/输出 留痕；任一 FAIL → EXIT=1。
  - 临时库 + 固定时钟 + 依赖注入 + 子进程 stdio + mock HTTP；生产 data/ 与
    ~/.neuro-brain 零触碰（首尾哈希对比）。

用法：.venv/bin/python demo/verify_r2_fix_adversarial.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：R2 漏洞修复 · 独立对抗复验（测试工程师，独立于编码者）。 纪律： - 不照抄 demo/verify_r2_fix.py 的 35 条 AC，全部自设计断言（ADV-*）。 - 只用真实执行证据；每条 命令/条件/输出 留痕；任一 FAIL → EXIT=1。 - 临时库 + 固定时钟 + 依赖注入 + 子进程 stdio + mock HTTP；生产 data/ 与 ~/.neuro-brain 零触碰（首尾哈希对比）。 用法：.venv/bin/python dem
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 18 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import json
import os
import re
import queue
import select
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TD = tempfile.mkdtemp(prefix="neuro-r2-adv-")
FIXED_NOW = 1_700_000_000.0
os.environ["NEURO_DB_PATH"] = os.path.join(TD, "main.db")
for _k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[_k] = "0"

from orchestrator.brain import NeuroBrain
from orchestrator.config import Config, DedupConfig
from orchestrator.store import MemoryStore
from orchestrator.dedup import Deduper, exact_hash, simhash, hamming, tokenize
from orchestrator.router import EngineRouter, _body_verdict
from orchestrator import mcp_server as mcp
from orchestrator.outbox import drain_once, reconcile
from orchestrator.hardening.fingerprint_index import FingerprintIndex, IndexConfig

PASS = 0
FAIL = 0
RECORDS = []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`aid`（str）、`name`（str）、`cond`（bool）、`evidence`，默认 `''`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `bool`、`print`、`RECORDS.append`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(aid: str, name: str, cond: bool, evidence=""):
    global PASS, FAIL
    ok = bool(cond)
    PASS += ok
    FAIL += (not ok)
    line = f"[{'PASS' if ok else 'FAIL'}] {aid} {name}"
    if evidence:
        line += f" :: {evidence}"
    print(line, flush=True)
    RECORDS.append({"id": aid, "name": name, "pass": ok, "evidence": str(evidence)})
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
# 输入：`tag`（str）、额外关键字参数 `**cfgkw`。
# 输出：返回类型声明为 `NeuroBrain`。
# 副作用：函数体直接调用 `dbpath`、`kw.update`、`NeuroBrain`、`Config`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def fresh_brain(tag: str, **cfgkw) -> NeuroBrain:
    kw = {"db_path": dbpath(tag)}
    kw.update(cfgkw)
    return NeuroBrain(Config(**kw))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `scalar`。
# 目的：实现 `scalar` 对应的单一职责，供模块内或外部调用
# 输入：`db`（str）、`sql`（str）、`params`，默认 `()`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `sqlite3.connect`、`conn.execute(sql, params).fetchone`、`conn.execute`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def scalar(db: str, sql: str, params=()):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prod_hash`。
# 目的：【Windows 兼容】原实现用 find|xargs sha256sum|sha256sum（GNU 工具链 + shell 管道），Windows 下返回空串并抛 IndexError/UnicodeDecodeError。 改为纯 Python 等价：遍历 data/ 与 ~/.neuro-brain，按相对路径排序后 逐文件 sha256，再对汇总串
# 输入：无显式参数。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.path.join`、`os.path.expanduser`、`os.path.isdir`、`os.walk`、`hashlib.sha256(open(p, 'rb').read()).hexdigest`、`hashlib.sha256`、`open(p, 'rb').read`、`open` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_hash() -> str:
    """【Windows 兼容】原实现用 find|xargs sha256sum|sha256sum（GNU 工具链 +
    shell 管道），Windows 下返回空串并抛 IndexError/UnicodeDecodeError。
    改为纯 Python 等价：遍历 data/ 与 ~/.neuro-brain，按相对路径排序后
    逐文件 sha256，再对汇总串取 sha256。"""
    rows: list[tuple[str, str]] = []
    for base in (os.path.join(ROOT, "data"), os.path.expanduser("~/.neuro-brain")):
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for fn in files:
                p = os.path.join(root, fn)
                try:
                    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
                except OSError:
                    continue
                rows.append((os.path.relpath(p, ROOT).replace(os.sep, "/"), h))
    rows.sort()
    blob = "".join(f"{h}  {rel}\n" for rel, h in rows)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# 【2026-11-25 基线刷新】零污染的设计语义是「跑前跑后零漂移」，
# 基线改为启动时快照 H0，不再用 11-20 的硬编码历史目录哈希常量。
H0 = prod_hash()


# ============================================================ A · V1 MCP 双入口
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `mcp_probe`。
# 目的：实现 `mcp_probe` 对应的单一职责，供模块内或外部调用
# 输入：`module`（str）、`db_tag`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `dict`、`dbpath`、`subprocess.Popen`、`queue.Queue`、`threading.Thread(target=_reader, daemon=True).start`、`threading.Thread`、`p.stdin.write`、`json.dumps` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def mcp_probe(module: str, db_tag: str) -> dict:
    env = dict(os.environ)
    env["NEURO_DB_PATH"] = dbpath(db_tag)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "adv-probe", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "neuro_status", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "neuro_not_exist_xyz", "arguments": {}}},
    ]
    p = subprocess.Popen(
        [sys.executable, "-m", module], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT, bufsize=1)
    responses = {}
    stdout_lines = []
    # 【Windows 兼容】select.select 只支持 socket，不支持管道（WinError 10038）。
    # 改为后台读线程 + 队列逐行收集，语义等价。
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
    for req in reqs:
        p.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        p.stdin.flush()
        if "id" not in req:
            continue
        deadline = time.time() + 8
        while time.time() < deadline:
            try:
                line = q.get(timeout=0.4)
            except queue.Empty:
                continue
            if line is None:
                break
            stdout_lines.append(line)
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict) and "id" in obj:
                responses[obj["id"]] = obj
                break
    try:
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
    return {"responses": responses, "stdout": "".join(stdout_lines),
            "stderr": err, "rc": p.returncode}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v1`。
# 目的：实现 `adv_v1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `mcp_probe`、`r['responses'].get(1, {}).get`、`r['responses'].get`、`isinstance`、`init.get`、`check`、`orig['responses'].get(2, {}).get('result', {}).get`、`orig['responses'].get(2, {}).get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v1():
    orig = mcp_probe("orchestrator.mcp_server", "adv_orig")
    hard = mcp_probe("orchestrator.mcp_server_hardened", "adv_hard")

    # 1) 双入口握手：断言 result.serverInfo 且无 AttributeError（贴真实输出）
    for tag, r in (("原入口", orig), ("新入口", hard)):
        init = r["responses"].get(1, {}).get("result", {})
        has_si = isinstance(init.get("serverInfo"), dict) and "name" in init["serverInfo"]
        has_pv = "protocolVersion" in init
        no_attr = "AttributeError" not in (r["stdout"] + r["stderr"])
        check(f"ADV-V1-1-{tag}", f"{tag} initialize 含 serverInfo 无 AttributeError",
              r["rc"] == 0 and has_si and has_pv and no_attr,
              f"rc={r['rc']} serverInfo={init.get('serverInfo')} attrErr={not no_attr}")

    # 2) tools/list 精确 7 工具含 neuro_ingest
    tools = orig["responses"].get(2, {}).get("result", {}).get("tools", [])
    names = sorted(t.get("name") for t in tools if isinstance(t, dict))
    expected = sorted(["neuro_remember", "neuro_recall", "neuro_correct", "neuro_status",
                       "neuro_submit_output", "neuro_get_guidance", "neuro_ingest"])
    check("ADV-V1-2", "tools/list 精确 7 工具且含 neuro_ingest", names == expected,
          f"count={len(names)} neuro_ingest={'neuro_ingest' in names} names={names}")

    # 3) tools/call neuro_status → 可解析 JSON 含 3 关键字段
    stxt = orig["responses"].get(3, {}).get("result", {}).get("content", [{}])[0].get("text", "")
    try:
        sobj = json.loads(stxt)
        st_keys = all(k in sobj for k in ("degraded_mode", "engines", "db_path"))
    except Exception:
        sobj, st_keys = {}, False
    check("ADV-V1-3", "tools/call neuro_status 返回可解析 JSON", st_keys,
          f"keys={sorted(sobj.keys())}")

    # 4) 未知工具兜底
    utxt = orig["responses"].get(4, {}).get("result", {}).get("content", [{}])[0].get("text", "")
    try:
        uobj = json.loads(utxt)
        u_ok = "unknown tool neuro_not_exist_xyz" in uobj.get("error", "")
    except Exception:
        u_ok = False
    check("ADV-V1-4", "未知工具兜底 error 文本", u_ok, f"text={utxt[:80]}")

    # 5) stderr 不污染 stdout 协议流：新入口 stdout 每行都是 JSON-RPC，无 [hardening]
    clean = ("[hardening]" not in hard["stdout"])
    json_lines = []
    for ln in hard["stdout"].splitlines():
        if not ln.strip():
            continue
        try:
            json_lines.append(json.loads(ln))
        except Exception:
            json_lines.append(None)
    all_json = bool(json_lines) and all(isinstance(x, dict) and x.get("jsonrpc") == "2.0"
                                        for x in json_lines)
    hstderr = "[hardening]" in hard["stderr"]
    check("ADV-V1-5", "新入口 stderr 装配日志/stdout 纯协议流",
          clean and all_json and hstderr,
          f"stdout_lines={len(json_lines)} all_jsonrpc={all_json} "
          f"stdout_no_hardening={clean} stderr_has_hardening={hstderr}")

    # 6) 静态守卫：无旧装饰器/_mcp.server.run；两条 handler method 正确
    src = open(os.path.join(ROOT, "orchestrator", "mcp_server.py"), encoding="utf-8").read()
    hsrc = open(os.path.join(ROOT, "orchestrator", "mcp_server_hardened.py"), encoding="utf-8").read()
    no_old = ("@server.list_tools" not in src and "@server.call_tool" not in src
              and "_mcp.server.run" not in hsrc)
    handlers = re.findall(r'add_request_handler\(\s*["\']([^"\']+)["\']', src)
    h_ok = (no_old and handlers == ["tools/list", "tools/call"])
    check("ADV-V1-6", "静态守卫：旧API已清除/handler 两条正确", h_ok,
          f"no_old_api={no_old} handlers={handlers}")

    # 7) enabled=true 装配生效 + fail-safe 回退（独立子进程，注入临时连接）
    probe_code = r'''
import sys, os, sqlite3, types
sys.path.insert(0, %r)
from orchestrator.hardening import hardened_runtime as rt
from orchestrator.hardening.hardening_config import HardeningConfig
td = %r
c = sqlite3.connect(os.path.join(td, "install.db")); c.row_factory = sqlite3.Row
m = types.SimpleNamespace(brain="ORIG_BRAIN", bridge="ORIG_BRIDGE")
r = rt.install(m, cfg=HardeningConfig(enabled=True), conn=c, now_fn=lambda: 1700000000.0)
print("installed=", r["installed"], "brain_is_proxy=", type(m.brain).__name__, "reason=", r["reason"])
# fail-safe：注入会在 create_tables 抛错的连接
class BadConn:
    def execute(self,*a,**k): raise RuntimeError("injected failure")
m2 = types.SimpleNamespace(brain="ORIG_BRAIN2", bridge="ORIG_BRIDGE2")
r2 = rt.install(m2, cfg=HardeningConfig(enabled=True), conn=BadConn(), now_fn=lambda: 1700000000.0)
print("fail_installed=", r2["installed"], "brain_restored=", m2.brain, "reason2=", r2["reason"][:60])
''' % (ROOT, TD)
    pr = subprocess.run([sys.executable, "-c", probe_code], capture_output=True, text=True,
                        cwd=ROOT, timeout=40)
    lines = pr.stdout.strip().splitlines()
    install_ok = any("installed= True" in ln and "brain_is_proxy= HardenedBrainProxy" in ln
                     for ln in lines)
    failsafe_ok = any("fail_installed= False" in ln and "brain_restored= ORIG_BRAIN2" in ln
                      for ln in lines)
    check("ADV-V1-7", "enabled=true 装配生效且异常 fail-safe 回退",
          pr.returncode == 0 and install_ok and failsafe_ok,
          f"rc={pr.returncode} | " + " | ".join(lines) + (" ERR=" + pr.stderr[:120] if pr.stderr else ""))


# ============================================================ A · V2 并发
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v2`。
# 目的：实现 `adv_v2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fresh_brain`、`ThreadPoolExecutor`、`ex.submit`、`range`、`as_completed`、`f.result`、`check`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v2():
    b = fresh_brain("adv_v2")
    N = 100
    errs = []
    stored = [0]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `writer`。
    # 目的：写入目标结构或持久化载体
    # 输入：`i`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `b.remember`、`errs.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def writer(i):
        try:
            r = b.remember(f"并发写入唯一事实第{i}号：系统决定采用方案{i}作为缓存键并持续优化吞吐表现",
                           skip_dedup=True)
            if r.status == "stored":
                stored[0] += 1
        except Exception as e:
            errs.append(f"{type(e).__name__}:{e}")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `reader`。
    # 目的：读取目标数据并返回程序可用形式
    # 输入：`_`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `b.recall`、`errs.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def reader(_):
        try:
            b.recall("缓存", top_k=5)
        except Exception as e:
            errs.append(f"{type(e).__name__}:{e}")

    with ThreadPoolExecutor(max_workers=40) as ex:
        futs = [ex.submit(writer, i) for i in range(N)] + [ex.submit(reader, i) for i in range(20)]
        for f in as_completed(futs):
            f.result()
    check("ADV-V2-1", "100写+20读并发零异常", len(errs) == 0,
          f"errors={len(errs)} stored={stored[0]} sample={errs[:2]}")

    integrity = scalar(b.cfg.db_path, "PRAGMA integrity_check")
    total = scalar(b.cfg.db_path, "SELECT COUNT(*) FROM memories")
    check("ADV-V2-2", "integrity_check=ok 且行数=stored（无丢写/幻影）",
          integrity == "ok" and total == stored[0],
          f"integrity={integrity} total={total} stored={stored[0]}")

    # 可重入：单线程临界区内嵌套 store 方法不挂起
    b2 = fresh_brain("adv_v2_reentrant")
    r0 = b2.remember("可重入验证：团队决定使用 SQLite WAL 模式提升并发读写能力表现")
    try:
        with b2.store.locked():
            b2.store.get(r0.mem_id)
            b2.store.touch(r0.mem_id)
        reentrant = True
        detail = "no hang"
    except Exception as e:
        reentrant = False
        detail = f"{type(e).__name__}:{e}"
    check("ADV-V2-3", "RLock 可重入不挂起", reentrant, detail)

    # 混合并发（remember/recall/correct/status/outbox）无异常
    b3 = fresh_brain("adv_v2_mixed")
    base = b3.remember("混合并发基线：系统决定采用 Kafka 作为消息队列并持久化配置")
    merr = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `mix`。
    # 目的：实现 `mix` 对应的单一职责，供模块内或外部调用
    # 输入：`i`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `b3.remember`、`b3.recall`、`b3.status`、`b3.store.outbox_enqueue`、`merr.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def mix(i):
        try:
            if i % 4 == 0:
                b3.remember(f"混合写入事实第{i}条：系统采用索引{i}提升检索吞吐与稳定性")
            elif i % 4 == 1:
                b3.recall("消息", top_k=3)
            elif i % 4 == 2:
                b3.status()
            else:
                b3.store.outbox_enqueue("mos", {"id": i}, "")
        except Exception as e:
            merr.append(f"{type(e).__name__}:{e}")

    with ThreadPoolExecutor(max_workers=30) as ex:
        list(ex.map(mix, range(80)))
    check("ADV-V2-4", "混合并发全路径无异常", len(merr) == 0,
          f"errors={len(merr)} sample={merr[:2]}")


# ============================================================ A · V3 去重竞态
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v3`。
# 目的：实现 `adv_v3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fresh_brain`、`threading.Barrier`、`threading.Lock`、`ThreadPoolExecutor`、`list`、`ex.map`、`range`、`results.count` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v3():
    TEXT = "去重竞态独立验证：全团队统一决定使用 Redis 集群作为会话缓存并长期优化性能"
    b = fresh_brain("adv_v3")
    N = 50
    barrier = threading.Barrier(N)
    results = []
    errs = []
    lock = threading.Lock()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `worker`。
    # 目的：实现 `worker` 对应的单一职责，供模块内或外部调用
    # 输入：`_`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `barrier.wait`、`b.remember`、`results.append`、`errs.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def worker(_):
        try:
            barrier.wait(timeout=20)
            r = b.remember(TEXT)
            with lock:
                results.append(r.status)
        except Exception as e:
            with lock:
                errs.append(f"{type(e).__name__}:{e}")

    with ThreadPoolExecutor(max_workers=N) as ex:
        list(ex.map(worker, range(N)))
    n_stored = results.count("stored")
    n_dup = results.count("duplicate")
    uniq_err = [e for e in errs if "UNIQUE" in e or "no more rows" in e]
    rows = scalar(b.cfg.db_path, "SELECT COUNT(*) FROM memories")
    check("ADV-V3-1", "50线程同文本 stored<=1 且 duplicate 计数正确",
          n_stored <= 1 and n_dup == N - n_stored and len(errs) == 0,
          f"stored={n_stored} duplicate={n_dup} errors={len(errs)}")
    check("ADV-V3-2", "无 UNIQUE/no more rows 异常泄漏", len(uniq_err) == 0,
          f"uniq_errs={uniq_err[:2]}")
    check("ADV-V3-3", "库内仅 1 条（无重复落库）", rows == 1, f"rows={rows}")

    # 双实例同库（模拟多进程 DB 约束兜底）
    db = dbpath("adv_v3_multi")
    b1 = NeuroBrain(Config(db_path=db))
    b2 = NeuroBrain(Config(db_path=db))
    st = []
    merr = []
    bar2 = threading.Barrier(2)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `inst`。
    # 目的：实现 `inst` 对应的单一职责，供模块内或外部调用
    # 输入：`brain`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `bar2.wait`、`st.append`、`brain.remember`、`merr.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def inst(brain):
        try:
            bar2.wait(timeout=20)
            st.append(brain.remember("双实例竞态：组织决定统一采用 PostgreSQL 并启用 JSONB 字段").status)
        except Exception as e:
            merr.append(f"{type(e).__name__}:{e}")

    with ThreadPoolExecutor(max_workers=2) as ex:
        list(ex.map(inst, [b1, b2]))
    rows2 = scalar(db, "SELECT COUNT(*) FROM memories")
    check("ADV-V3-4", "双实例同库写同文本仅 1 条无异常",
          st.count("stored") == 1 and rows2 == 1 and len(merr) == 0,
          f"statuses={st} rows={rows2} errors={merr[:2]}")


# ============================================================ A · V4 响应体校验（关键对抗）
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `_FakeResp`。
# 目的：定义 `_FakeResp` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `isinstance`、`raw.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class _FakeResp:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`code`、`raw`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `isinstance`、`raw.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, code, raw):
        self.status = code
        self._raw = raw if isinstance(raw, bytes) else raw.encode("utf-8")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `read`。
    # 目的：读取目标数据并返回程序可用形式
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def read(self):
        return self._raw

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__enter__`。
    # 目的：封装内部步骤 `__enter__`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __enter__(self):
        return self

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__exit__`。
    # 目的：封装内部步骤 `__exit__`，限制实现细节的可见范围
    # 输入：实例自身、可变参数 `*a`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def __exit__(self, *a):
        return False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_urlopen_seq`。
# 目的：返回一个 urlopen 替身：按调用顺序弹出 (code, raw)。
# 输入：`sequence`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `iter`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _urlopen_seq(sequence):
    """返回一个 urlopen 替身：按调用顺序弹出 (code, raw)。"""
    it = iter(sequence)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `fake`。
    # 目的：实现 `fake` 对应的单一职责，供模块内或外部调用
    # 输入：`req`、`timeout`，默认 `8`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `next`、`_FakeResp`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def fake(req, timeout=8):
        code, raw = next(it)
        return _FakeResp(code, raw)
    return fake


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v4`。
# 目的：实现 `adv_v4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_body_verdict`、`verdict_ev.append`、`check`、`' | '.join`、`run_case`、`d1.get`、`d2.get`、`d3.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后上下文资源管理，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v4():
    # 先独立验证纯函数 _body_verdict 的五类响应
    cases = [
        ("200+error体", 200, b'{"error":"rejected","code":422}', False),
        ("200+HTML", 200, b'<html>not json</html>', False),
        ("200+mos真实体", 200, b'{"code":200,"message":"Memory added successfully","data":[]}', True),
        ("201空body", 201, b'', True),
        ("200+ok", 200, b'{"ok":true}', True),
    ]
    verdict_ev = []
    verdict_ok = True
    for name, code, raw, expect in cases:
        is_ok, err = _body_verdict(raw, code)
        verdict_ev.append(f"{name}:{'ok' if is_ok else 'error'}({err[:24]})")
        verdict_ok &= (is_ok == expect)
    check("ADV-V4-1", "_body_verdict 五类响应判定正确（2错3对）", verdict_ok,
          " | ".join(verdict_ev))

    # 通过真实路径验证：router.dispatch 给出 error 判定；brain.remember 消费该信号入 outbox。
    # 注意：outbox_enqueue 只在 brain.remember()（brain.py:65）调用，dispatch 只返回判定 dict。
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `run_case`。
    # 目的：执行一段可复用的主流程并返回处理结果
    # 输入：`name`、`code`、`raw`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `fresh_brain`、`mock.patch`、`_urlopen_seq`、`b.router.dispatch`、`b2.remember`、`b2.store.outbox_stats().get`、`b2.store.outbox_stats`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def run_case(name, code, raw):
        b = fresh_brain(f"adv_v4_{name}")
        b.cfg.enable_mos = True
        b.router.enabled["mos"] = True
        with mock.patch("orchestrator.router.urllib.request.urlopen", _urlopen_seq([(code, raw)])):
            dres = b.router.dispatch("mos", {"content": "x", "mem_type": "fact", "id": 1})
        # 另起 remember 路径（mem_type=preference → 仅 mos 启用时路由到 mos）触发 outbox 消费
        b2 = fresh_brain(f"adv_v4_{name}_rmb")
        b2.cfg.enable_mos = True
        b2.router.enabled["mos"] = True
        with mock.patch("orchestrator.router.urllib.request.urlopen", _urlopen_seq([(code, raw)])):
            b2.remember("偏好事实：用户决定采用 Redis 作为会话缓存并长期优化读取性能",
                        mem_type="preference")
        pend = b2.store.outbox_stats().get("pending", 0)
        return dres, pend

    d1, p1 = run_case("errbody", 200, b'{"error":"rejected","code":422}')
    check("ADV-V4-2", "200+error体 → dispatch=error 且 remember 入 outbox pending=1",
          d1.get("status") == "error" and p1 == 1,
          f"status={d1.get('status')} pending={p1} error={d1.get('error','')[:40]}")
    d2, p2 = run_case("html", 200, b'<html>not json</html>')
    check("ADV-V4-3", "200+HTML → dispatch=error 且 remember 入 outbox pending=1",
          d2.get("status") == "error" and p2 == 1,
          f"status={d2.get('status')} pending={p2}")
    d3, p3 = run_case("mosreal", 200, b'{"code":200,"message":"Memory added successfully","data":[]}')
    check("ADV-V4-4", "200+mos真实体 → ok 不误伤（message 不参与失败判定）",
          d3.get("status") == "ok" and p3 == 0,
          f"status={d3.get('status')} pending={p3}")
    d4, p4 = run_case("empty201", 201, b'')
    check("ADV-V4-5", "201空body → ok 不误伤", d4.get("status") == "ok" and p4 == 0,
          f"status={d4.get('status')} pending={p4}")
    d5, p5 = run_case("oktrue", 200, b'{"ok":true}')
    check("ADV-V4-6", "200+{ok:true} → ok 不误伤", d5.get("status") == "ok" and p5 == 0,
          f"status={d5.get('status')} pending={p5}")
    # 额外对抗：message 含失败字样但无 error/detail/code 异常 → 现行保守契约判 ok（诚实边界，记录不判 FAIL）
    dmsg_ok, dmsg_err = _body_verdict(b'{"code":200,"message":"rejected by downstream","data":[]}', 200)
    RECORDS.append({"id": "ADV-V4-BOUNDARY", "name": "保守契约对 200+message含rejected 的判定",
                    "pass": None,
                    "evidence": f"verdict_ok={dmsg_ok} err={dmsg_err[:30]}（设计诚实边界：message 不参与失败判定）"})

    # 端到端闭环：错误体入队 → 恢复后 drain_once ok=1 → 二次 processed=0 → reconcile 空
    b = fresh_brain("adv_v4_e2e")
    b.cfg.enable_mos = True
    b.router.enabled["mos"] = True
    with mock.patch("orchestrator.router.urllib.request.urlopen",
                    _urlopen_seq([(200, b'{"error":"rejected","code":422}')])):
        rr = b.remember("端到端闭环：团队决定使用 Redis 作为主缓存并启用持久化", mem_type="preference")
    pend0 = b.store.outbox_stats().get("pending", 0)
    with mock.patch("orchestrator.router.urllib.request.urlopen",
                    _urlopen_seq([(200, b'{"ok":true}')])):
        d_1 = drain_once(b)
    d_2 = drain_once(b)
    rec = reconcile(b)
    check("ADV-V4-7", "错误体→重放 ok=1→二次幂等→reconcile 空",
          rr.status == "stored" and pend0 == 1 and d_1.get("ok") == 1
          and d_2.get("processed") == 0 and rec.get("pending_ids") == [],
          f"remember={rr.status} pend0={pend0} drain1={d_1} drain2={d_2} reconcile={rec.get('pending_ids')}")

    # 真实 mos 返回体（不 mock，直连容器）独立复核 C1
    real_body = None
    real_code = None
    try:
        import urllib.request
        payload = json.dumps({"user_id": "default", "content": "R2独立复验：真实 mos 返回体抓取探针"}).encode()
        req = urllib.request.Request("http://localhost:8001/product/add", data=payload,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as r:
            real_code = r.status
            real_body = r.read().decode("utf-8", "replace")
        real_ok, real_err = _body_verdict(real_body.encode(), real_code)
    except Exception as e:
        real_ok, real_err = False, f"{type(e).__name__}:{e}"
    check("ADV-V4-8", "C1: 真实 mos 返回体判 ok（message 不参与失败）",
          real_ok is True and real_code == 200 and "Memory added successfully" in (real_body or ""),
          f"http={real_code} body={real_body!r} verdict_ok={real_ok} err={real_err}")


# ============================================================ A · V5 指纹索引
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_synth`。
# 目的：封装内部步骤 `_synth`，限制实现细节的可见范围
# 输入：`n`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `range`、`rows.append`、`exact_hash`、`simhash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _synth(n):
    rows = []
    for i in range(n):
        t = f"第{i}条记忆：团队决定采用方案{i % 97}作为会话缓存层并持续优化性能"
        rows.append((i + 1, exact_hash(t), simhash(t), t))
    return rows


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_bench`。
# 目的：封装内部步骤 `_bench`，限制实现细节的可见范围
# 输入：`rows`、`query`、`use_index`、`repeats`，默认 `40`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `FingerprintIndex(rows).build`、`FingerprintIndex`、`exact_hash`、`simhash`、`Deduper`、`DedupConfig`、`range`、`time.perf_counter` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _bench(rows, query, use_index, repeats=40):
    idx = FingerprintIndex(rows).build() if use_index else None
    eh, sh = exact_hash(query), simhash(query)
    d = Deduper(DedupConfig())
    lat = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        cand = idx.candidates(query, eh, sh) if idx else rows
        d.is_duplicate(query, eh, sh, cand)
        lat.append((time.perf_counter() - t0) * 1000.0)
    lat.sort()
    return round(lat[len(lat) // 2], 4), round(lat[int(len(lat) * 0.95) - 1], 4)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v5`。
# 目的：实现 `adv_v5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_synth`、`exact_hash`、`simhash`、`FingerprintIndex(rows).build`、`FingerprintIndex`、`idx.candidates`、`check`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v5():
    rows = _synth(1000)
    hit = rows[500][3]
    eh, sh = exact_hash(hit), simhash(hit)
    idx = FingerprintIndex(rows).build()
    cand = idx.candidates(hit, eh, sh)
    check("ADV-V5-1", "命中 query fast path 候选 len==1", len(cand) == 1,
          f"cand_len={len(cand)}")

    # 100 样本召回一致（含命中与扰动未命中）
    mism = 0
    d = Deduper(DedupConfig())
    for i in range(0, 100):
        t = rows[i][3]
        eh_i, sh_i = exact_hash(t), simhash(t)
        v_full = d.is_duplicate(t, eh_i, sh_i, rows) is not None
        v_idx = d.is_duplicate(t, eh_i, sh_i, idx.candidates(t, eh_i, sh_i)) is not None
        mism += (v_full != v_idx)
    check("ADV-V5-2", "100 样本 indexed/full 判定布尔一致", mism == 0,
          f"mismatch={mism}/100")

    # 排序键：未命中 query 前 k 项 hamming 单调不降
    pert = "独立扰动前缀XYZ：" + rows[500][3]
    eh_p, sh_p = exact_hash(pert), simhash(pert)
    cp = idx.candidates(pert, eh_p, sh_p)
    dists = [hamming(sh_p, int(r[2])) for r in cp[:50]]
    mono = all(dists[i] <= dists[i + 1] for i in range(len(dists) - 1))
    check("ADV-V5-3", "未命中候选汉明距离单调不降（排序生效）", mono,
          f"n_cand={len(cp)} first10={dists[:10]}")

    # 随机无关 query 加速（不误伤性能）
    rnd = "完全无关的随机查询：今天天气很好适合出去散步旅行拍照"
    eh_r, sh_r = exact_hash(rnd), simhash(rnd)
    f_p50, f_p95 = _bench(rows, rnd, False)
    i_p50, i_p95 = _bench(rows, rnd, True)
    speedup = round(f_p50 / i_p50, 2) if i_p50 else 0
    check("ADV-V5-4", "随机无关 query 索引加速 >=1x 且判定一致",
          speedup >= 1.0 and i_p50 <= f_p50 * 2,
          f"full_p50={f_p50} indexed_p50={i_p50} speedup={speedup}x")

    # AC-V5-2 独立性质判定：复现"未命中+高度相似扰动"场景的性能张力
    fp, _ = _bench(rows, pert, False)
    ip, _ = _bench(rows, pert, True)
    v_full = d.is_duplicate(pert, eh_p, sh_p, rows) is not None
    v_idx = d.is_duplicate(pert, eh_p, sh_p, cp) is not None
    ratio = round(ip / fp, 1) if fp else 0
    # 分解候选构造成本 vs 全扫描早退点
    t0 = time.perf_counter()
    for _ in range(40):
        idx.candidates(pert, eh_p, sh_p)
    cand_ms = round((time.perf_counter() - t0) / 40 * 1000, 4)
    early = next((j for j, r in enumerate(rows)
                  if hamming(sh_p, int(r[2])) <= 5 or d.is_duplicate(pert, eh_p, sh_p, [r]) is not None), -1)
    check("ADV-V5-5", "AC-V5-2: 扰动 query 判定一致（正确性）", v_full == v_idx,
          f"verdict={v_idx}/{v_full} cand={len(cp)}")
    print(f"      [AC-V5-2 性能探针] full_p50={fp}ms indexed_p50={ip}ms ratio={ratio}x "
          f"候选构造={cand_ms}ms 全扫描早退行={early} 判定一致={v_full == v_idx}", flush=True)
    RECORDS.append({"id": "ADV-V5-2-PERF", "name": "AC-V5-2 性能张力复现", "pass": None,
                    "evidence": f"full={fp} indexed={ip} ratio={ratio} cand_build={cand_ms} early_row={early}"})


# ============================================================ A · V6 top_k
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v6`。
# 目的：实现 `adv_v6` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fresh_brain`、`b.remember`、`check`、`b.recall`、`h.get`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v6():
    b = fresh_brain("adv_v6")
    seeds = [
        "系统决定采用 Redis 作为会话缓存层并持续优化读取吞吐表现",
        "系统决定采用 PostgreSQL 作为主数据库并启用 JSONB 字段索引",
        "团队偏好使用 Kafka 作为消息队列并保证消息持久化与顺序",
        "用户喜欢在报表系统中使用 Elasticsearch 做全文检索加速",
        "项目上个月完成了从 MySQL 到 PostgreSQL 的数据库迁移工作",
    ]
    for s in seeds:
        b.remember(s)
    check("ADV-V6-1", "recall(top_k=0) == []", b.recall("缓存", top_k=0) == [],
          f"result={b.recall('缓存', top_k=0)}")
    check("ADV-V6-2", "recall(top_k=-1) == []", b.recall("缓存", top_k=-1) == [],
          f"result={b.recall('缓存', top_k=-1)}")
    # top_k=None vs 显式 max_results 逐条一致（固定时钟在单次进程内自然一致；seed 固定）
    h_none = b.recall("系统", top_k=None)
    h_expl = b.recall("系统", top_k=b.cfg.fusion.max_results)
    same = ([h.get("id") for h in h_none] == [h.get("id") for h in h_expl]
            and len(h_none) == len(h_expl))
    check("ADV-V6-3", "top_k=None 与显式 max_results 逐条一致", same,
          f"none_ids={[h.get('id') for h in h_none]} expl_ids={[h.get('id') for h in h_expl]}")
    h1 = b.recall("系统", top_k=1)
    check("ADV-V6-4", "top_k=1 返回 1 条（正常语义）", len(h1) == 1,
          f"len={len(h1)}")


# ============================================================ A · V7 correct
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_supersede_count`。
# 目的：封装内部步骤 `_supersede_count`，限制实现细节的可见范围
# 输入：`db`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `scalar`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _supersede_count(db):
    return scalar(db, "SELECT COUNT(*) FROM supersede_log")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `adv_v7`。
# 目的：实现 `adv_v7` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fresh_brain`、`scalar`、`_supersede_count`、`b.correct`、`check`、`mcp.dispatch`、`json.loads`、`obj.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def adv_v7():
    b = fresh_brain("adv_v7")
    total0 = scalar(b.cfg.db_path, "SELECT COUNT(*) FROM memories")
    sl0 = _supersede_count(b.cfg.db_path)
    r = b.correct(999999, "修正一个根本不存在的记忆内容用于验证", "测试")
    total1 = scalar(b.cfg.db_path, "SELECT COUNT(*) FROM memories")
    sl1 = _supersede_count(b.cfg.db_path)
    check("ADV-V7-1", "correct(不存在) → not_found 且零副作用",
          r.status == "not_found" and r.mem_id is None and total1 == total0 and sl1 == sl0,
          f"status={r.status} mem_id={r.mem_id} total {total0}->{total1} log {sl0}->{sl1}")

    # dispatch 出口 schema 兼容
    txt = mcp.dispatch("neuro_correct", {"old_id": 999999, "new_content": "修正不存在记忆的出口验证"})
    try:
        obj = json.loads(txt)
        ok = obj.get("status") == "not_found"
    except Exception:
        obj, ok = {}, False
    check("ADV-V7-2", "dispatch neuro_correct 不存在 → status=not_found JSON", ok,
          f"json={txt[:100]}")

    # 正常纠错链完整
    base = b.remember("旧的结论是系统使用 MySQL 数据库作为主存储", mem_type="fact")
    n0 = _supersede_count(b.cfg.db_path)
    corr = b.correct(base.mem_id, "新的结论是系统改用 PostgreSQL 数据库以获得更好性能", "迁移原因")
    row = b.store.get(base.mem_id)
    n1 = _supersede_count(b.cfg.db_path)
    log = sqlite3.connect(b.cfg.db_path).execute(
        "SELECT old_id,new_id,reason FROM supersede_log ORDER BY id DESC LIMIT 1").fetchone()
    chain_ok = (corr.status == "stored" and row["status"] == "superseded"
                and n1 == n0 + 1 and log[0] == base.mem_id and log[1] == corr.mem_id and log[2] == "迁移原因")
    check("ADV-V7-3", "正常 correct 链：stored+superseded+审计链完整", chain_ok,
          f"corr={corr.status} old_status={row['status']} log {n0}->{n1} row={log}")


# ============================================================ 主流程
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `print`、`adv_v1`、`adv_v2`、`adv_v3`、`adv_v4`、`adv_v5`、`adv_v6`、`adv_v7` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后上下文资源管理，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    print(f"WORKDIR={ROOT} TD={TD} PROD_HASH_START={H0}\n", flush=True)
    adv_v1()
    adv_v2()
    adv_v3()
    adv_v4()
    adv_v5()
    adv_v6()
    adv_v7()

    # B · 零污染首尾哈希（基线=启动时快照 H0）
    H1 = prod_hash()
    check("ADV-B-1", "生产目录哈希首尾零漂移",
          H0 == H1,
          f"start={H0[:12]} end={H1[:12]} match={H0 == H1}")

    print("\n================ 汇总 ================", flush=True)
    print(f"PASS={PASS} FAIL={FAIL} 总计={PASS + FAIL}", flush=True)
    result = {"pass": PASS, "fail": FAIL, "total": PASS + FAIL,
              "prod_hash_start": H0, "prod_hash_end": H1, "records": RECORDS}
    with open(os.path.join(TD, "adversarial_results.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"RESULTS={os.path.join(TD, 'adversarial_results.json')}", flush=True)
    # 清理临时库
    try:
        shutil.rmtree(TD, ignore_errors=True)
    except Exception:
        pass
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
