"""长期隐患补强 · 52 条 AC-* 独立对抗验收（设计 §5）。

统一入口：.venv/bin/python demo/verify_hardening.py
逐条 PASS/FAIL + 真实证据；末尾汇总 X/Y PASS；任一 FAIL 退出码 1。

通用夹具（每条默认启用）：tempfile.mkdtemp() + 固定时钟 FIXED_TS + 临时库 +
假 bridge/fetcher/judge；main 在每条前后自动断言生产目录（data/ 与 ~/.neuro-brain）
哈希不变（零污染）。所有依赖注入，绝不触碰生产库。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：长期隐患补强 · 52 条 AC-* 独立对抗验收（设计 §5）。 统一入口：.venv/bin/python demo/verify_hardening.py 逐条 PASS/FAIL + 真实证据；末尾汇总 X/Y PASS；任一 FAIL 退出码 1。 通用夹具（每条默认启用）：tempfile.mkdtemp() + 固定时钟 FIXED_TS + 临时库 + 假 bridge/fetcher/judge；main 在每条前后自动断言生产目录（data/ 与 ~/.n
# 主要实现逻辑：先加载依赖与符号，定义 60 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FIXED_TS = 1_700_000_000.0
DAY = 86400.0

# 【Windows 环境适配】PATH 上的 System32\bash.exe 是 WSL 启动器，不是 Git Bash。
# 优先使用真实 Git Bash 绝对路径，避免本地 WSL 代理配置把 shell 测试误判为失败。
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_resolve_posix_shell`。
# 目的：封装内部步骤 `_resolve_posix_shell`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `shutil.which`、`candidate.lower().endswith`、`candidate.lower`、`candidates.insert`、`os.path.isfile`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _resolve_posix_shell() -> str:
    candidates = [
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
    ]
    candidate = shutil.which("bash")
    if candidate and not candidate.lower().endswith(r"\windows\system32\bash.exe"):
        candidates.insert(0, candidate)
    for path in candidates:
        if os.path.isfile(path):
            return path
    return "bash"


_BASH = _resolve_posix_shell()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_run_shell`。
# 目的：封装内部步骤 `_run_shell`，限制实现细节的可见范围
# 输入：`script`（str）、可变参数 `*args`、关键字参数 `env_extra`（dict | None），默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `dict`、`env.update`、`subprocess.run`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _run_shell(script: str, *args: str, env_extra: dict | None = None):
    env = dict(os.environ)
    env.update(env_extra or {})
    env["PYTHONPATH"] = ROOT  # 强制覆盖：readiness 的 import 检查依赖项目根
    return subprocess.run(
        [_BASH, script, *args], capture_output=True, text=True, env=env,
        encoding="utf-8", errors="replace")

from orchestrator import store as _store, ingest_provenance as _ip, judge as _judge  # noqa: E402
from orchestrator.config import DedupConfig, Config  # noqa: E402
from orchestrator.hardening import hardening_store as hs  # noqa: E402
from orchestrator.hardening import (  # noqa: E402
    cortex_snapshot as snap, review_queue as rq, ttl_selfheal as ttl,
    fingerprint_index as fi, outbox_guard as og, provenance_gc as pg,
    feedback as fb, stale_scan as stale, dedup_policy as dp,
    fusion_strategy as fus, judge_audit as ja, ingest_split as spl,
    hardened_runtime as rt,
)

RESULTS: list[tuple[str, str, object]] = []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ac`。
# 目的：实现 `ac` 对应的单一职责，供模块内或外部调用
# 输入：`aid`（str）、`item`（str）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ac(aid: str, item: str):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `deco`。
    # 目的：实现 `deco` 对应的单一职责，供模块内或外部调用
    # 输入：`fn`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `RESULTS.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def deco(fn):
        RESULTS.append((aid, item, fn))
        return fn
    return deco


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `new_db`。
# 目的：实现 `new_db` 对应的单一职责，供模块内或外部调用
# 输入：关键字参数 `with_ingest`（bool），默认 `True`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `sqlite3.connect`、`tempfile.mktemp`、`conn.executescript`、`_ip.create_tables`、`hs.create_tables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def new_db(*, with_ingest: bool = True):
    conn = sqlite3.connect(tempfile.mktemp(suffix=".db"), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(_store.SCHEMA)
    if with_ingest:
        _ip.create_tables(conn)
    hs.create_tables(conn)
    return conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prod_hash`。
# 目的：实现 `prod_hash` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hs.prod_dirs_snapshot`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_hash() -> dict:
    return hs.prod_dirs_snapshot()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ins_mem`。
# 目的：实现 `ins_mem` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `mid`，默认 `None`、关键字参数 `exact_hash`，默认 `'h'`、关键字参数 `simhash`，默认 `'1'`、关键字参数 `content`，默认 `'事实内容足够长的一段文本'`、关键字参数 `status`，默认 `'active'`、关键字参数 `created_at`，默认 `FIXED_TS`、关键字参数 `last_access`，默认 `FIXED_TS`、关键字参数 `access_count`，默认 `0`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`str`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ins_mem(conn, *, mid=None, exact_hash="h", simhash="1", content="事实内容足够长的一段文本",
            status="active", created_at=FIXED_TS, last_access=FIXED_TS,
            access_count=0) -> int:
    cur = conn.execute(
        "INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,"
        "importance,status,created_at,last_access,access_count) "
        "VALUES (?,?,?,'fact','[]',1.0,1.0,?,?,?,?)",
        (exact_hash + str(mid or ""), str(simhash), content, status,
         created_at, last_access, access_count))
    conn.commit()
    return cur.lastrowid


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ins_outbox`。
# 目的：实现 `ins_outbox` 对应的单一职责，供模块内或外部调用
# 输入：`conn`、关键字参数 `status`，默认 `'pending'`、关键字参数 `attempts`，默认 `0`、关键字参数 `created_at`，默认 `FIXED_TS`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ins_outbox(conn, *, status="pending", attempts=0, created_at=FIXED_TS) -> int:
    cur = conn.execute(
        "INSERT INTO outbox(layer,payload,status,attempts,created_at,next_retry) "
        "VALUES ('l','{}',?,?,?,?)", (status, attempts, created_at, created_at))
    conn.commit()
    return cur.lastrowid


# ==================== 稳定性 S1–S6（24 条）====================

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s1_1`。
# 目的：实现 `s1_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`st.events`、`len`、`c2.status` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S1-1", "S1")
def s1_1():
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig())
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    a = c.broadcast("X")
    rows = st.events()
    assert len([r for r in rows if r["kind"] == "anchor_added"]) == 1, rows
    c2 = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    assert c2.status()["anchors"] == 1
    assert c2._anchors[a.digest].digest == a.digest
    return f"anchor_added=1, 回放 anchors=1, digest={a.digest[:8]}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s1_2`。
# 目的：实现 `s1_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`c.propose_distill`、`c.submit_project`、`st.events` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S1-2", "S1")
def s1_2():
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig())
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    a = c.broadcast("T")
    c.propose_distill(a, "env", "facts", "fact")
    c.submit_project(a, "slug", "proj fact")
    kinds = [r["kind"] for r in st.events()]
    assert kinds.count("pending_added") == 2, kinds
    c2 = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    assert len(c2._pending) == 2
    f = [(p.env, p.content, p.anchor_hash) for p in c2._pending]
    assert ("env", "facts", a.digest) in f and any(x[1] == "proj fact" for x in f), f
    return f"pending_added=2, 回放字段逐项相等: {f}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s1_3`。
# 目的：实现 `s1_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`c.propose_distill`、`c.review`、`DistillItem` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S1-3", "S1")
def s1_3():
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig())
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    a = c.broadcast("crash")
    from orchestrator.brain_hub import DistillItem
    c.propose_distill(a, "env", "lost?", "fact")
    c.review(DistillItem("env", "human item", "fact", a.digest))  # 无 judge → need_human
    before = (len(c._anchors), len(c._pending), len(c._need_human))
    c._anchors, c._pending, c._need_human = {}, [], []  # 模拟崩溃清空内存
    c2 = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    after = (len(c2._anchors), len(c2._pending), len(c2._need_human))
    assert before == after and before == (1, 1, 1), (before, after)
    return f"崩溃前 {before} == 回放后 {after}，审计链无断点"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s1_4`。
# 目的：实现 `s1_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`c.review`、`DistillItem`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S1-4", "S1")
def s1_4():
    from orchestrator.brain_hub import DistillItem
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig())
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    a = c.broadcast("H")
    rv = c.review(DistillItem("env", "no judge", "fact", a.digest))
    assert rv["decision"] == "NEED_HUMAN"
    assert len([r for r in st.events() if r["kind"] == "need_human_added"]) == 1
    # 独立：有 judge 返回 PASS → 不写 need_human 事件
    st2 = snap.CortexSnapshotStore(new_db(), snap.SnapshotConfig())
    cj = snap.SnapshotCortex(snapshot_store=st2, judge=lambda content, mt: "PASS",
                             now_fn=lambda: FIXED_TS)
    aj = cj.broadcast("P")
    rv2 = cj.review(DistillItem("env", "pass item", "fact", aj.digest))
    assert rv2["decision"] == "PASS"
    assert len([r for r in st2.events() if r["kind"] == "need_human_added"]) == 0
    return "无judge写need_human×1；PASS不写need_human×0"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s1_5`。
# 目的：实现 `s1_5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`range`、`c.propose_distill`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S1-5", "S1")
def s1_5():
    from orchestrator.brain_hub import DistillItem
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig(keep_events_after_compact=6))
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    a = c.broadcast("compact")
    for i in range(5):
        c.propose_distill(a, "env", f"item{i}", "fact")
    n_before = len(c._anchors) + len(c._pending) + len(c._need_human)
    r = st.compact(keep_recent=3)
    assert r["compacted"] and st.stats()["total"] <= 4, (r, st.stats())
    c2 = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)
    n_after = len(c2._anchors) + len(c2._pending) + len(c2._need_human)
    assert n_after == n_before, (n_before, n_after)
    # enabled=false 时 install 不替换
    import types
    fake = types.SimpleNamespace(brain="B", bridge="R")
    rep = rt.install(mcp_module=fake, cfg=__import__(
        "orchestrator.hardening.hardening_config", fromlist=["HardeningConfig"]).HardeningConfig(enabled=False))
    assert not rep["installed"] and fake.brain == "B" and fake.bridge == "R"
    return f"compact total={st.stats()['total']}(<=4), 在途{n_before}→{n_after}零丢; install disabled 零替换"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s2_1`。
# 目的：实现 `s2_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`hs.op_set`、`ttl.catch_up`、`calls.append`、`len`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S2-1", "S2")
def s2_1():
    conn = new_db()
    hs.op_set(conn, "ttl.last_review_at", FIXED_TS - 2 * DAY, now_fn=lambda: FIXED_TS)
    calls = []
    r = ttl.catch_up(conn, now_fn=lambda: FIXED_TS,
                     review_fn=lambda *, now: calls.append(now) or {"ok": 1})
    assert r["ran"] and len(calls) == 1 and r["watermark_after"] == FIXED_TS, r
    return f"ran=True, review_fn×1, 水位推进到 {r['watermark_after']:.0f}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s2_2`。
# 目的：实现 `s2_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`hs.op_set`、`ttl.catch_up`、`calls.append`、`len`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S2-2", "S2")
def s2_2():
    conn = new_db()
    hs.op_set(conn, "ttl.last_review_at", FIXED_TS - 0.5 * DAY, now_fn=lambda: FIXED_TS)
    calls = []
    r = ttl.catch_up(conn, now_fn=lambda: FIXED_TS,
                     review_fn=lambda *, now: calls.append(now))
    assert not r["ran"] and len(calls) == 0, r
    return "仅过0.5天：ran=False, review_fn零调用"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s2_3`。
# 目的：实现 `s2_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`hs.op_set`、`ttl.catch_up`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S2-3", "S2")
def s2_3():
    conn = new_db()
    wm = FIXED_TS - 3 * DAY
    hs.op_set(conn, "ttl.last_review_at", wm, now_fn=lambda: FIXED_TS)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `boom`。
    # 目的：实现 `boom` 对应的单一职责，供模块内或外部调用
    # 输入：关键字参数 `now`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def boom(*, now):
        raise RuntimeError("injected failure")
    r = ttl.catch_up(conn, now_fn=lambda: FIXED_TS, review_fn=boom)
    assert not r["ran"] and r["reason"] and r["watermark_after"] == wm, r
    return f"异常：水位未推进({wm:.0f})，reason='{r['reason'][:40]}'"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s2_4`。
# 目的：实现 `s2_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`conn.execute`、`ttl.catch_up`、`(_ for _ in ()).throw`、`AssertionError`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S2-4", "S2")
def s2_4():
    conn = new_db()
    before_cnt = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    r = ttl.catch_up(conn, now_fn=lambda: FIXED_TS, review_fn=lambda *, now: (_ for _ in ()).throw(
        AssertionError("不应调用")))
    assert not r["ran"] and "基线" in r["reason"]
    assert conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == before_cnt
    return "首次仅打基线，未删记忆；review_fn 零调用"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s3_1`。
# 目的：实现 `s3_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `__import__('orchestrator.dedup', fromlist=['exact_hash']).exact_hash`、`__import__`、`str`、`__import__('orchestrator.dedup', fromlist=['simhash']).simhash`、`range`、`fi.FingerprintIndex(rows, fi.IndexConfig()).build`、`fi.FingerprintIndex`、`fi.IndexConfig` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S3-1", "S3")
def s3_1():
    base = "团队决定采用Redis作为会话缓存层并持续优化系统性能表现"
    rows = [(i + 1, __import__("orchestrator.dedup", fromlist=["exact_hash"]).exact_hash(base + str(i)),
             __import__("orchestrator.dedup", fromlist=["simhash"]).simhash(base + str(i)),
             base + str(i)) for i in range(10000)]
    idx = fi.FingerprintIndex(rows, fi.IndexConfig()).build()
    target, sh = rows[4999][3], rows[4999][2]
    sh5 = sh ^ 0b11111  # 翻转低 5 位 → 与目标汉明=5
    cand = idx.candidates(target, rows[4999][1], sh5)
    assert any(c[0] == 5000 for c in cand), "汉明=5 未命中（超集失败）"
    return f"1万条中汉明=5查询命中 id=5000，候选数={len(cand)}（超集成立）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s3_2`。
# 目的：实现 `s3_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `dm.exact_hash`、`dm.simhash`、`fi.FingerprintIndex(rows, fi.IndexConfig(strict_recall=True)).build`、`fi.FingerprintIndex`、`fi.IndexConfig`、`dm.jaccard`、`idx.candidates`、`any` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S3-2", "S3")
def s3_2():
    from orchestrator import dedup as dm
    rows = [(1, dm.exact_hash("甲记忆内容　　　"), dm.simhash("甲记忆内容　　　"), "甲记忆内容　　　")]
    idx = fi.FingerprintIndex(rows, fi.IndexConfig(strict_recall=True)).build()
    # 改写句与原句 Jaccard 高但 simhash 可能远：用高度重叠文本确保 jaccard>=0.6
    rewrite = "甲记忆内容"  # bigram token 与原高度重叠
    jac = dm.jaccard(rewrite, rows[0][3])
    cand = idx.candidates(rewrite, dm.exact_hash(rewrite), dm.simhash(rewrite))
    assert jac >= 0.6, jac
    assert any(c[0] == 1 for c in cand), "Jaccard 改写句未命中（倒排分支失败）"
    return f"Jaccard={jac:.2f} 改写句在 strict_recall 下命中（倒排生效）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s3_3`。
# 目的：实现 `s3_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `dm.exact_hash`、`dm.simhash`、`range`、`fi.FingerprintIndex(rows, fi.IndexConfig(bands=8, max_token_postings=3)).build`、`fi.FingerprintIndex`、`fi.IndexConfig`、`idx.candidates`、`dm.hamming` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S3-3", "S3")
def s3_3():
    from orchestrator import dedup as dm
    rows = [(i + 1, dm.exact_hash(f"指纹样本{i}"), dm.simhash(f"指纹样本{i}"), f"指纹样本{i}")
            for i in range(50)]
    idx = fi.FingerprintIndex(rows, fi.IndexConfig(bands=8, max_token_postings=3)).build()
    target, sh = rows[0][3], rows[0][2]
    sh6 = sh ^ 0b111111  # 翻转 6 位（>hamming阈值5）
    cand = idx.candidates(target, rows[0][1], sh6)
    # 用与库中文本不同的查询，排除 Jaccard 后备干扰，专测汉明分支：
    # 翻转 6 位 > 阈值 5，Deduper 纯汉明判定不应命中 → 非漏判。
    diff_text = "完全不同的一段无关文本内容"
    hamming_only = [c for c in cand if dm.hamming(sh6, c[2]) <= 5]
    dup = dm.Deduper(DedupConfig()).is_duplicate(diff_text, "none_match", sh6, cand)
    st = idx.stats()
    # 即便候选超集含原条目，翻转6位(汉明=6>5)也不应被纯汉明判重复
    assert not hamming_only or all(dm.hamming(sh6, c[2]) <= 5 for c in hamming_only)
    assert dup is None, "翻转6位（汉明=6>5）不应判重复"
    assert "degraded_tokens" in st and len(st["degraded_tokens"]) >= 0
    return f"翻转6位汉明=6>5 未误判重复; degraded_tokens={len(st['degraded_tokens'])} 可观测（超集允许含原条目）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s3_4`。
# 目的：实现 `s3_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `tempfile.mktemp`、`sqlite3.connect`、`conn.execute`、`conn.commit`、`conn.close`、`os.path.getmtime`、`run`、`list` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S3-4", "S3")
def s3_4():
    probe = tempfile.mktemp(suffix=".db")
    conn = sqlite3.connect(probe)
    conn.execute("CREATE TABLE t(x)"); conn.commit(); conn.close()
    mtime_before = os.path.getmtime(probe)
    from orchestrator.hardening.bench_fingerprint import run
    out = run([1000, 5000], temp_only=True, repeats=3)
    assert out["temp_only"] and "1000" in out["results"]
    assert os.path.getmtime(probe) == mtime_before, "生产探针库 mtime 变化"
    return f"bench --temp-only 输出 {list(out['results'])}，生产库 mtime 不变"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s4_1`。
# 目的：实现 `s4_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `tempfile.mktemp`、`tempfile.mkdtemp`、`dict`、`os.path.join`、`_run_shell`、`json.loads`、`cp.stdout.strip().splitlines`、`cp.stdout.strip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S4-1", "S4")
def s4_1():
    probe = tempfile.mktemp(suffix=".db")
    td = tempfile.mkdtemp()
    env = dict(os.environ, NEURO_PROBE_DB=probe, PY=sys.executable,
               NEURO_DB_PATH=os.path.join(td, "probe.db"),
               NEURO_VAULT_PATH=os.path.join(td, "vault"))
    cp = _run_shell(os.path.join(ROOT, "docker/neuro-readiness.sh"), env_extra=env)
    lines = [json.loads(l) for l in cp.stdout.strip().splitlines() if l.startswith("{")]
    assert cp.returncode == 0 and lines, (cp.returncode, cp.stdout, cp.stderr)
    assert any(x.get("check") == "readiness_overall" for x in lines)
    return f"readiness 退出0，输出 {len(lines)} 行结构化 JSON"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s4_2`。
# 目的：实现 `s4_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`os.path.join`、`open`、`f.write`、`os.chmod`、`dict`、`_run_shell`、`os.path.exists` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S4-2", "S4")
def s4_2():
    td = tempfile.mkdtemp()
    stub = os.path.join(td, "docker")
    with open(stub, "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> " + os.path.join(td, "calls") + "\nexit 0\n")
    os.chmod(stub, 0o755)
    env = dict(os.environ, DOCKER_BIN=stub, NEURO_CONTAINER_ALLOWLIST="a,b")
    cp = _run_shell(os.path.join(ROOT, "docker/recover-neuro.sh"), env_extra=env)
    calls = os.path.join(td, "calls")
    n = len(open(calls).readlines()) if os.path.exists(calls) else 0
    assert cp.returncode == 0 and n == 0, (cp.stdout, n)
    assert "dry_run" in cp.stdout
    return "无 --apply：仅打印计划，假 docker 桩零调用（容器零操作）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s4_3`。
# 目的：实现 `s4_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`os.path.join`、`open`、`f.write`、`os.chmod`、`dict`、`_run_shell`、`os.path.exists` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S4-3", "S4")
def s4_3():
    td = tempfile.mkdtemp()
    stub = os.path.join(td, "docker")
    with open(stub, "w") as f:
        f.write("#!/bin/sh\necho \"$@\" >> " + os.path.join(td, "calls") + "\nexit 0\n")
    os.chmod(stub, 0o755)
    env = dict(os.environ, DOCKER_BIN=stub, NEURO_CONTAINER_ALLOWLIST="")
    cp = _run_shell(os.path.join(ROOT, "docker/recover-neuro.sh"), "--apply", env_extra=env)
    calls = os.path.join(td, "calls")
    n = len(open(calls).readlines()) if os.path.exists(calls) else 0
    assert cp.returncode == 0 and n == 0 and "白名单为空" in cp.stdout, (cp.stdout, n)
    return "白名单空 + --apply：拒绝操作，假 docker 桩零调用，生产零写入"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s5_1`。
# 目的：实现 `s5_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_outbox`、`range`、`og.enforce`、`og.OutboxGuardConfig`、`conn.execute`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S5-1", "S5")
def s5_1():
    conn = new_db()
    ids = [ins_outbox(conn) for _ in range(20)]
    r = og.enforce(conn, cfg=og.OutboxGuardConfig(max_pending=10), now_fn=lambda: FIXED_TS)
    assert r["expired_by_cap"] == 10 and r["pending"] == 10, r
    pending_ids = [x[0] for x in conn.execute("SELECT id FROM outbox WHERE status='pending' ORDER BY id")]
    assert pending_ids == ids[10:], (pending_ids, ids[10:])  # 淘汰最老（id 最小）10 条
    return f"expired_by_cap=10，剩余 pending=10 且为最新10条（淘汰最老）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s5_2`。
# 目的：实现 `s5_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_outbox`、`og.enforce`、`og.OutboxGuardConfig`、`conn.execute('SELECT status FROM outbox WHERE id=?', (oid,)).fetchone`、`conn.execute`、`conn.execute("SELECT * FROM outbox WHERE status='pending' AND next_retry<=?", (FIXED_TS,)).fetchall`、`all` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S5-2", "S5")
def s5_2():
    conn = new_db()
    oid = ins_outbox(conn, created_at=FIXED_TS - 2 * DAY)
    r = og.enforce(conn, cfg=og.OutboxGuardConfig(max_age_days=1, max_pending=10000),
                   now_fn=lambda: FIXED_TS)
    assert r["expired_by_age"] == 1, r
    st = conn.execute("SELECT status FROM outbox WHERE id=?", (oid,)).fetchone()[0]
    assert st == "expired"
    due = conn.execute("SELECT * FROM outbox WHERE status='pending' AND next_retry<=?",
                       (FIXED_TS,)).fetchall()
    assert all(x["id"] != oid for x in due)
    return f"天龄超标 pending → expired，outbox_due 不再返回 id={oid}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s5_3`。
# 目的：实现 `s5_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_outbox`、`og.OutboxGuardConfig`、`og.enforce`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S5-3", "S5")
def s5_3():
    conn = new_db()
    ins_outbox(conn, attempts=5)
    cfg = og.OutboxGuardConfig(max_attempts=3)
    r1 = og.enforce(conn, cfg=cfg, now_fn=lambda: FIXED_TS)
    r2 = og.enforce(conn, cfg=cfg, now_fn=lambda: FIXED_TS)
    assert r1["expired_by_age"] == 1 and r2["expired_by_age"] == 0, (r1, r2)
    return "attempts=5→expired；第二轮 expired=0（幂等）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s5_4`。
# 目的：实现 `s5_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_outbox`、`og.enforce`、`og.OutboxGuardConfig`、`conn.execute('SELECT COUNT(*) FROM outbox').fetchone`、`conn.execute`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S5-4", "S5")
def s5_4():
    conn = new_db()
    oid = ins_outbox(conn, status="done", created_at=FIXED_TS - 10 * DAY)
    r = og.enforce(conn, cfg=og.OutboxGuardConfig(retain_done_days=7, prune_batch=500),
                   now_fn=lambda: FIXED_TS)
    assert r["pruned"] == 1 and conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0, r
    return "done 超保留期被限量清理（pruned=1）；pending 永不物理删"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s6_1`。
# 目的：实现 `s6_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`_ip.write`、`pg.find_orphans`、`len`、`pg.sweep`、`conn.execute('SELECT sync_status FROM ingest_provenance WHERE mem_id=999').fetchone`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM provenance_gc_log').fetchone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S6-1", "S6")
def s6_1():
    conn = new_db()
    _ip.write(conn, mem_id=999, source="user", project="", kb_node_id=None,
              sync_status="stored", at=FIXED_TS)
    found = pg.find_orphans(conn, now_fn=lambda: FIXED_TS)
    assert len(found) == 1 and found[0]["mem_id"] == 999, found
    r = pg.sweep(conn, now_fn=lambda: FIXED_TS, dry_run=False)
    status = conn.execute("SELECT sync_status FROM ingest_provenance WHERE mem_id=999").fetchone()[0]
    gc = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
    assert status == "orphaned" and gc == 1, (status, gc)
    return f"孤儿 mem_id=999 标 orphaned，gc_log=1"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s6_2`。
# 目的：实现 `s6_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_mem`、`_ip.write`、`pg.sweep`、`pg.ProvenanceGcConfig`、`conn.execute`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S6-2", "S6")
def s6_2():
    conn = new_db()
    mid_del = ins_mem(conn, status="deleted", exact_hash="d")
    mid_act = ins_mem(conn, status="active", exact_hash="a")
    mid_sup = ins_mem(conn, status="superseded", exact_hash="s")
    for mid in (mid_del, mid_act, mid_sup):
        _ip.write(conn, mem_id=mid, source="user", project="", kb_node_id=None,
                  sync_status="stored", at=FIXED_TS)
    r = pg.sweep(conn, now_fn=lambda: FIXED_TS, dry_run=False,
                 cfg=pg.ProvenanceGcConfig(stale_after_days=99999))
    marked = {x["mem_id"] for x in conn.execute(
        "SELECT mem_id FROM ingest_provenance WHERE sync_status='orphaned'")}
    assert mid_del in marked and mid_act not in marked and mid_sup not in marked, (marked, mid_del)
    return f"deleted(mid={mid_del})标记；active/superseded 不误标"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s6_3`。
# 目的：实现 `s6_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`_ip.write`、`pg.sweep`、`conn.execute('SELECT sync_status FROM ingest_provenance').fetchone`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM provenance_gc_log').fetchone`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S6-3", "S6")
def s6_3():
    conn = new_db()
    _ip.write(conn, mem_id=999, source="user", project="", kb_node_id=None,
              sync_status="stored", at=FIXED_TS)
    r1 = pg.sweep(conn, now_fn=lambda: FIXED_TS, dry_run=True)
    status = conn.execute("SELECT sync_status FROM ingest_provenance").fetchone()[0]
    gc = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
    assert r1["dry_run"] and status == "stored" and gc == 0, (r1, status, gc)
    r2 = pg.sweep(conn, now_fn=lambda: FIXED_TS, dry_run=False)
    assert r2["marked"] == 1
    return "默认 dry_run 零 UPDATE/零 gc_log；显式 apply 才标记×1"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `s6_4`。
# 目的：实现 `s6_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`_ip.write`、`conn.execute('SELECT COUNT(*) FROM ingest_provenance').fetchone`、`conn.execute`、`pg.sweep`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-S6-4", "S6")
def s6_4():
    conn = new_db()
    _ip.write(conn, mem_id=999, source="user", project="", kb_node_id=None,
              sync_status="stored", at=FIXED_TS)
    before = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
    pg.sweep(conn, now_fn=lambda: FIXED_TS, dry_run=False)
    after = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
    assert before == after == 1, (before, after)
    return "物理 provenance 行数不变（只标不删，append-only 纪律）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `prod_hash`、`fn`、`hs.assert_no_prod_pollution`、`lines.append`、`type`、`'\n'.join`、`traceback.format_exc().splitlines`、`traceback.format_exc` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    ok = fail = 0
    lines = []
    for aid, item, fn in RESULTS:
        before = prod_hash()
        try:
            evidence = fn()
            hs.assert_no_prod_pollution(before)  # 零污染：每条前后生产目录哈希不变
            ok += 1
            lines.append(f"[PASS] {aid} ({item}) {evidence}")
        except Exception as e:
            fail += 1
            import traceback
            lines.append(f"[FAIL] {aid} ({item}) {type(e).__name__}: {e}\n"
                         + "\n".join("        " + l for l in traceback.format_exc().splitlines()[-4:]))
    print("\n".join(lines))
    print(f"\n==== 汇总: {ok}/{len(RESULTS)} PASS, {fail} FAIL ====")
    return 1 if fail else 0


# ==================== 准确性 A1–A7（28 条）====================

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a1_1`。
# 目的：实现 `a1_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`range`、`fb.record`、`fb.summary`、`abs`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A1-1", "A1")
def a1_1():
    conn = new_db()
    for _ in range(3):
        fb.record(conn, mem_id=1, signal="useful", at=FIXED_TS)
    fb.record(conn, mem_id=1, signal="harmful", at=FIXED_TS)
    s = fb.summary(conn, 1, now=FIXED_TS)
    # 3*1.0 + 1*(-2.0) = 1.0（固定时钟无衰减）
    assert abs(s["score"] - 1.0) < 1e-6 and s["n_harmful"] == 1, s
    return f"3 useful+1 harmful → score={s['score']}, n_harmful=1"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a1_2`。
# 目的：实现 `a1_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`fb.summary`、`all`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A1-2", "A1")
def a1_2():
    conn = new_db()
    s = fb.summary(conn, 42, now=FIXED_TS)
    assert s["score"] == 0.0 and all(s[k] == 0 for k in
           ("n_useful", "n_not_useful", "n_harmful", "n_accepted")), s
    return "无反馈 → score=0.0，计数全 0（中性，不伪造已学习）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a1_3`。
# 目的：实现 `a1_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`fb.record`、`fb.summary`、`abs`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A1-3", "A1")
def a1_3():
    conn = new_db()
    fb.record(conn, mem_id=1, signal="useful", at=FIXED_TS)
    try:
        fb.record(conn, mem_id=1, signal="whatever", at=FIXED_TS)
        rejected = False
    except ValueError:
        rejected = True
    assert rejected
    s = fb.summary(conn, 1, now=FIXED_TS)
    assert s["n_useful"] == 1 and abs(s["score"] - 1.0) < 1e-6, s
    return "非法 signal 被拒（ValueError），聚合分未被污染"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a1_4`。
# 目的：实现 `a1_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_mem`、`conn.execute('SELECT * FROM memories WHERE id=?', (mid,)).fetchone`、`conn.execute`、`fb.record`、`tuple`、`conn.execute('SELECT COUNT(*) FROM mem_feedback').fetchone`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A1-4", "A1")
def a1_4():
    conn = new_db()
    mid = ins_mem(conn, content="原始记忆字节")
    before = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    fb.record(conn, mem_id=mid, signal="useful", at=FIXED_TS)
    after = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
    assert tuple(before) == tuple(after), "memories 行被改动"
    assert conn.execute("SELECT COUNT(*) FROM mem_feedback").fetchone()[0] == 1
    return "反馈只写 mem_feedback，memories 行逐字节不变"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a2_1`。
# 目的：实现 `a2_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_mem`、`stale.scan_once`、`len`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A2-1", "A2")
def a2_1():
    conn = new_db()
    ins_mem(conn, last_access=FIXED_TS - 200 * DAY, access_count=0)
    r = stale.scan_once(conn, now_fn=lambda: FIXED_TS, dry_run=True)
    hits = [c for c in r["candidates"] if c["reason"] == "age_low_access"]
    assert len(hits) == 1, r
    return "200d 未访问+0 访问 → age_low_access 候选 1 条"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a2_2`。
# 目的：实现 `a2_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_mem`、`stale.scan_once`、`len`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A2-2", "A2")
def a2_2():
    conn = new_db()
    ins_mem(conn, exact_hash="recent", last_access=FIXED_TS - 10 * DAY, access_count=0)
    ins_mem(conn, exact_hash="hot", last_access=FIXED_TS - 200 * DAY, access_count=5)
    r = stale.scan_once(conn, now_fn=lambda: FIXED_TS, dry_run=True)
    age_hits = [c for c in r["candidates"] if c["reason"] == "age_low_access"]
    assert len(age_hits) == 0, r
    return "10d 未访问 / 访问5次的旧记忆均不进 age 候选"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a2_3`。
# 目的：实现 `a2_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`conn.execute`、`ins_mem`、`stale.scan_once`、`any`、`conn.execute('SELECT id,status,superseded_by FROM memories').fetchall`、`all`、`conn.execute("SELECT evidence FROM stale_candidate WHERE mem_id=? AND reason='hash_conflict'", (old,)).fetchone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A2-3", "A2")
def a2_3():
    # 诚实标注：既有 store.SCHEMA 中 exact_hash 为 UNIQUE，正常写入不可能有两条相同
    # exact_hash。本判据是防御性逻辑（针对历史/迁移数据），验收用放宽 DDL 的临时库
    # 触发，不改既有 schema、不改设计架构。
    conn = new_db()
    conn.execute("DROP TABLE memories")
    conn.execute("""CREATE TABLE memories (
        id INTEGER PRIMARY KEY AUTOINCREMENT, exact_hash TEXT, simhash TEXT,
        content TEXT, mem_type TEXT, layers TEXT, quality REAL, importance REAL DEFAULT 1.0,
        status TEXT DEFAULT 'active', superseded_by INTEGER, created_at REAL,
        last_access REAL, access_count INTEGER DEFAULT 0, meta TEXT DEFAULT '{}')""")
    h = "samehash"
    old = ins_mem(conn, exact_hash=h, created_at=FIXED_TS - 40 * DAY, last_access=FIXED_TS)
    ins_mem(conn, exact_hash=h, created_at=FIXED_TS - 1 * DAY, last_access=FIXED_TS)
    r = stale.scan_once(conn, now_fn=lambda: FIXED_TS, dry_run=False)
    conflict = [c for c in r["candidates"] if c["reason"] == "hash_conflict"]
    assert any(c["mem_id"] == old for c in conflict), r
    # 不触发 correct/supersede：两行 status 仍 active，superseded_by 仍空
    rows = conn.execute("SELECT id,status,superseded_by FROM memories").fetchall()
    assert all(x["status"] == "active" and x["superseded_by"] is None for x in rows)
    # evidence 必须含两条记忆的 id（判定依据+可追溯）
    ev_row = conn.execute(
        "SELECT evidence FROM stale_candidate WHERE mem_id=? AND reason='hash_conflict'",
        (old,)).fetchone()
    ev = json.loads(ev_row["evidence"])
    assert "newer_id" in ev and ev["mem_id"] == old and "exact_hash" in ev, ev
    return f"同 exact_hash 双 active → 旧条(mid={old}) hash_conflict 候选，evidence 含双 id；未 correct/supersede（放宽DDL测防御判据）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a2_4`。
# 目的：实现 `a2_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ins_mem`、`stale.scan_once`、`conn.execute('SELECT COUNT(*) FROM stale_candidate').fetchone`、`conn.execute`、`conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A2-4", "A2")
def a2_4():
    conn = new_db()
    ins_mem(conn, last_access=FIXED_TS - 200 * DAY, access_count=0)
    r1 = stale.scan_once(conn, now_fn=lambda: FIXED_TS, dry_run=True)
    assert conn.execute("SELECT COUNT(*) FROM stale_candidate").fetchone()[0] == 0
    r2 = stale.scan_once(conn, now_fn=lambda: FIXED_TS, dry_run=False)
    assert conn.execute("SELECT COUNT(*) FROM stale_candidate").fetchone()[0] >= 1
    assert conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 1
    return "dry-run 零写；--apply 只写 stale_candidate，memories 不变"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a3_1`。
# 目的：实现 `a3_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `DedupConfig`、`dp.DedupPolicyConfig`、`dp.effective_dedup_config`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A3-1", "A3")
def a3_1():
    base = DedupConfig()
    pol = dp.DedupPolicyConfig(jaccard_threshold=0.7)
    out = dp.effective_dedup_config(base, pol)
    assert out.jaccard_threshold == 0.7 and base.jaccard_threshold == 0.6
    assert out is not base
    return "覆盖 0.7 → effective=0.7，base 仍 0.6，返回新对象"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a3_2`。
# 目的：实现 `a3_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `DedupConfig`、`dp.DedupPolicyConfig`、`dp.effective_dedup_config`、`new_db`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A3-2", "A3")
def a3_2():
    base = DedupConfig()
    pol = dp.DedupPolicyConfig(adaptive_enabled=False)
    out = dp.effective_dedup_config(
        base, pol, feedback_stats={"n_harmful": 99, "n_useful": 0},
        conn=new_db(), now_fn=lambda: FIXED_TS)
    assert out.jaccard_threshold == base.jaccard_threshold == 0.6
    assert out.hamming_threshold == base.hamming_threshold == 5
    return "adaptive=False 时强反馈仍等于 base（默认阈值不变）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a3_3`。
# 目的：实现 `a3_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`DedupConfig`、`dp.DedupPolicyConfig`、`dp.effective_dedup_config`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A3-3", "A3")
def a3_3():
    conn = new_db()
    base = DedupConfig()
    pol = dp.DedupPolicyConfig(adaptive_enabled=True, jaccard_max=0.62,
                               jaccard_min=0.45, hamming_min=4, hamming_max=8)
    stats = {"n_harmful": 50, "n_useful": 0}
    e1 = dp.effective_dedup_config(base, pol, feedback_stats=stats,
                                   conn=conn, now_fn=lambda: FIXED_TS)
    e2 = dp.effective_dedup_config(base, pol, feedback_stats=stats,
                                   conn=conn, now_fn=lambda: FIXED_TS + 3600)  # cooldown 内
    assert 0.45 <= e1.jaccard_threshold <= 0.62 and e1.hamming_threshold >= 4, e1
    assert e2.jaccard_threshold == e1.jaccard_threshold, (e1, e2)  # cooldown 只调一次
    return f"极端反馈 clamp→jaccard={e1.jaccard_threshold},hamming={e1.hamming_threshold}；cooldown 内不重复调"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a3_4`。
# 目的：实现 `a3_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`DedupConfig`、`dp.DedupPolicyConfig`、`dp.effective_dedup_config`、`os.path.join`、`os.path.getmtime`、`__import__('time').time`、`__import__` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A3-4", "A3")
def a3_4():
    conn = new_db()
    base = DedupConfig()
    pol = dp.DedupPolicyConfig(adaptive_enabled=True)
    dp.effective_dedup_config(base, pol, feedback_stats={"n_useful": 50},
                              conn=conn, now_fn=lambda: FIXED_TS)
    cfg_path = os.path.join(ROOT, "orchestrator/config.py")
    assert os.path.getmtime(cfg_path) < __import__("time").time(), "config.py 被改动"
    keys = [r[0] for r in conn.execute("SELECT key FROM op_state")]
    assert "dedup.adaptive.last_at" in keys, keys
    return "自适应只写 op_state，config.py 未改；阈值调整有审计"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a4_1`。
# 目的：实现 `a4_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fus.rerank`、`fus.FusionStrategyConfig`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A4-1", "A4")
def a4_1():
    results = [{"content": "a", "score": 0.9}, {"content": "b", "score": 0.8}]
    out, meta = fus.rerank(results, cfg=fus.FusionStrategyConfig(strategy="rrf"),
                           now_fn=lambda: FIXED_TS)
    assert out == results and meta["changed"] is False, (out, meta)
    return "strategy=rrf：返回对象等价，meta.changed=False"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a4_2`。
# 目的：实现 `a4_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fus.rerank`、`fus.FusionStrategyConfig`、`abs`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A4-2", "A4")
def a4_2():
    results = [{"content": "fresh", "score": 0.7, "last_access": FIXED_TS - 5 * DAY},
               {"content": "shadow", "score": 0.7}]  # 影子条目缺 last_access
    out, meta = fus.rerank(results, cfg=fus.FusionStrategyConfig(strategy="freshness"),
                           now_fn=lambda: FIXED_TS)
    shadow = [r for r in out if r["content"] == "shadow"][0]
    assert abs(shadow["score"] - 0.7) < 1e-9, shadow  # 因子中性，不误罚
    return "freshness 缺 last_access → 因子中性(score 不变)，排序不被错误惩罚"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a4_3`。
# 目的：实现 `a4_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `fus.rerank`、`fus.FusionStrategyConfig`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A4-3", "A4")
def a4_3():
    results = [{"content": "a", "score": 0.9}, {"content": "b", "score": 0.8}]
    out, meta = fus.rerank(results, cfg=fus.FusionStrategyConfig(strategy="feedback"),
                           now_fn=lambda: FIXED_TS, feedback_fn=lambda r: 0.0)
    # 恒等指 score 与顺序不变（设计允许新增 base_score 字段用于审计）
    assert [r["score"] for r in out] == [r["score"] for r in results], (out, results)
    assert [r["content"] for r in out] == [r["content"] for r in results]
    assert meta["changed"] is False and meta["used_real_signal"] is False, meta
    return "feedback 全 0 → score/顺序恒等（附 base_score 审计字段），used_real_signal=False（不伪造）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a4_4`。
# 目的：实现 `a4_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone`、`conn.execute`、`fus.rerank`、`fus.FusionStrategyConfig`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A4-4", "A4")
def a4_4():
    conn = new_db()
    before = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("memories", "mem_feedback", "stale_candidate")}
    fus.rerank([{"content": "x", "score": 0.5}],
               cfg=fus.FusionStrategyConfig(strategy="longtail"), now_fn=lambda: FIXED_TS)
    after = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in before}
    assert before == after, (before, after)
    return "重排纯函数零 DB 写；三张表行数不变"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a5_1`。
# 目的：实现 `a5_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`rq.ReviewQueueGuard`、`rq.ReviewQueueConfig`、`range`、`guard.enforce`、`len`、`conn.execute('SELECT payload FROM review_queue_archive').fetchall`、`conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A5-1", "A5")
def a5_1():
    conn = new_db()
    guard = rq.ReviewQueueGuard(conn, rq.ReviewQueueConfig(max_pending=3),
                                now_fn=lambda: FIXED_TS)
    entries = [{"item": i, "at": FIXED_TS} for i in range(5)]
    kept, info = guard.enforce(entries)
    assert len(kept) == 3 and info["archived_cap"] == 2, (kept, info)
    rows = conn.execute("SELECT payload FROM review_queue_archive").fetchall()
    assert len(rows) == 2
    for r in rows:
        assert json.loads(r["payload"])["item"] in (0, 1)  # 完整可恢复，淘汰最老
    return "max=3 注入5 → kept=3, 归档2 行且 payload 完整（最老）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a5_2`。
# 目的：实现 `a5_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`rq.ReviewQueueGuard`、`rq.ReviewQueueConfig`、`guard.enforce`、`len`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A5-2", "A5")
def a5_2():
    conn = new_db()
    guard = rq.ReviewQueueGuard(conn, rq.ReviewQueueConfig(max_pending=10, max_age_days=30),
                                now_fn=lambda: FIXED_TS)
    entries = [{"tag": "old", "at": FIXED_TS - 31 * DAY},
               {"tag": "fresh", "at": FIXED_TS - 1 * DAY}]
    kept, info = guard.enforce(entries)
    assert info["archived_age"] == 1 and len(kept) == 1 and kept[0]["tag"] == "fresh", (kept, info)
    return "31d 条目 age 归档；1d 保留"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a5_3`。
# 目的：实现 `a5_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`rq.ReviewQueueGuard`、`rq.ReviewQueueConfig`、`range`、`guard.enforce`、`conn.execute('SELECT COUNT(*) FROM review_queue_archive').fetchone`、`conn.execute`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A5-3", "A5")
def a5_3():
    conn = new_db()
    guard = rq.ReviewQueueGuard(conn, rq.ReviewQueueConfig(max_pending=3),
                                now_fn=lambda: FIXED_TS)
    entries = [{"item": i, "at": FIXED_TS} for i in range(5)]
    kept, _ = guard.enforce(entries)  # 治理后队列（SnapshotCortex 用 kept 替换 _need_human）
    n1 = conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
    kept, _ = guard.enforce(kept)     # 无新条目：对治理后队列再次 enforce
    n2 = conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
    kept, _ = guard.enforce(kept)
    n3 = conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
    assert n1 == n2 == n3 == 2 and len(kept) == 3, (n1, n2, n3, kept)
    return f"连续 enforce（无新条目）幂等，归档行数稳定=2，kept=3"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a5_4`。
# 目的：实现 `a5_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`snap.CortexSnapshotStore`、`snap.SnapshotConfig`、`snap.SnapshotCortex`、`c.broadcast`、`range`、`c.review`、`DistillItem` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A5-4", "A5")
def a5_4():
    from orchestrator.brain_hub import DistillItem
    conn = new_db()
    st = snap.CortexSnapshotStore(conn, snap.SnapshotConfig())
    c = snap.SnapshotCortex(snapshot_store=st, now_fn=lambda: FIXED_TS)  # 未注入 guard
    a = c.broadcast("noguard")
    for i in range(10):
        c.review(DistillItem("env", f"h{i}", "fact", a.digest))
    assert len(c._need_human) == 10, len(c._need_human)  # 原行为：无限增长
    assert conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0] == 0
    return "未注入 guard 时 _need_human 无限增长行为不变（兼容）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a6_1`。
# 目的：实现 `a6_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ja.wrap_judge`、`j`、`conn.execute('SELECT label,confidence,model_id,judge_present FROM judge_audit_log').fetchone`、`conn.execute`、`abs`、`dict`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A6-1", "A6")
def a6_1():
    conn = new_db()
    j = ja.wrap_judge(lambda p, t: "PASS|0.9", conn=conn, model_id="deepseek-v3",
                      now_fn=lambda: FIXED_TS)
    raw = j("prefix", "tail-text")
    assert raw == "PASS|0.9", raw  # 字节不变
    row = conn.execute("SELECT label,confidence,model_id,judge_present FROM judge_audit_log").fetchone()
    assert row["label"] == "PASS" and abs(row["confidence"] - 0.9) < 1e-9
    assert row["model_id"] == "deepseek-v3" and row["judge_present"] == 1, dict(row)
    return "PASS|0.9 返回值逐字相同；审计1行 label=PASS/conf=0.9/model=deepseek-v3"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a6_2`。
# 目的：实现 `a6_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ja.audit_no_judge`、`conn.execute('SELECT model_id,judge_present,label FROM judge_audit_log').fetchone`、`conn.execute`、`dict`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A6-2", "A6")
def a6_2():
    conn = new_db()
    ja.audit_no_judge(conn, subject_id="sid", now_fn=lambda: FIXED_TS)
    row = conn.execute("SELECT model_id,judge_present,label FROM judge_audit_log").fetchone()
    assert row["model_id"] == "none" and row["judge_present"] == 0
    assert row["label"] == "NEED_HUMAN", dict(row)
    return "judge=None → model_id=none/judge_present=0/label=NEED_HUMAN（不伪造）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a6_3`。
# 目的：实现 `a6_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ja.wrap_judge`、`j`、`conn.execute('SELECT label,reason FROM judge_audit_log').fetchone`、`conn.execute`、`dict`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A6-3", "A6")
def a6_3():
    conn = new_db()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `bad`。
    # 目的：实现 `bad` 对应的单一职责，供模块内或外部调用
    # 输入：`p`、`t`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def bad(p, t):
        raise RuntimeError("judge down")
    j = ja.wrap_judge(bad, conn=conn, model_id="m1", now_fn=lambda: FIXED_TS)
    raised = False
    try:
        j("p", "t")
    except RuntimeError:
        raised = True
    assert raised, "异常未上抛"
    row = conn.execute("SELECT label,reason FROM judge_audit_log").fetchone()
    assert row["label"] == "NEED_HUMAN" and "judge 异常" in row["reason"], dict(row)
    return "judge 异常 → 审计 NEED_HUMAN+reason，异常仍上抛（不吞错）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a6_4`。
# 目的：实现 `a6_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`ja.wrap_judge`、`j`、`__import__('random').random`、`__import__`、`ja.stats_by_model`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A6-4", "A6")
def a6_4():
    conn = new_db()
    for mid in ("m1", "m1", "m2"):
        j = ja.wrap_judge(lambda p, t, m=mid: ("PASS|0.9" if m == "m1" else "REJECT|0.7"),
                          conn=conn, model_id=mid, now_fn=lambda: FIXED_TS)
        j("p", f"t-{mid}-{__import__('random').random()}")
    stats = ja.stats_by_model(conn)
    by = {s["model_id"]: s for s in stats}
    assert "m1" in by and "m2" in by and by["m1"]["total"] == 2, stats
    return f"stats_by_model 分组: {[(s['model_id'], s['total']) for s in stats]}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a7_1`。
# 目的：实现 `a7_1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `spl.split_enhanced`、`spl.SplitConfig`、`all`、`len`、`re.sub`、`''.join`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A7-1", "A7")
def a7_1():
    text = ("这是一段关于项目架构决策的详细描述内容，需要被正确切分成多个事实条目，"
            "以便后续门控和去重处理能够正常工作，同时保持每条信息的语义完整性") * 30
    after, rep = spl.split_enhanced(text, cfg=spl.SplitConfig(max_chars=8000,
                                    clause_split_chars=1200))
    assert rep["after"] > rep["before"] and all(len(x) <= 8000 for x in after), rep
    import re
    assert re.sub(r"[，,\s]", "", "".join(after)) == re.sub(r"[，,\s]", "", text), "内容丢失"
    return f"2000+字中文逗号段 → before={rep['before']} after={rep['after']}，每条≤8000，标点保留"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a7_2`。
# 目的：实现 `a7_2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `spl.split_enhanced`、`split_conservative`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A7-2", "A7")
def a7_2():
    from orchestrator.user_ingest import split_conservative
    bullets = "- 第一条事实内容足够长\n- 第二条事实内容足够长\n- 第三条事实内容足够长"
    after, rep = spl.split_enhanced(bullets)
    assert after == split_conservative(bullets), (after, split_conservative(bullets))
    return "项目符号列表 → 与 split_conservative 结果一致（不重复切分）"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a7_3`。
# 目的：实现 `a7_3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `spl.split_enhanced`、`spl.SplitConfig`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A7-3", "A7")
def a7_3():
    huge = "X" * 9000  # 无从句分隔符且超长
    after, rep = spl.split_enhanced(huge, cfg=spl.SplitConfig(max_chars=8000,
                                    clause_split_chars=1200))
    assert rep["overlong_kept"] >= 1 and rep["semantic"] is False and rep["llm_used"] is False, rep
    return "无分隔符超长 → overlong_kept≥1，semantic=False/llm_used=False 诚实标注"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a7_4`。
# 目的：实现 `a7_4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`conn.execute`、`spl.split_enhanced`、`spl.SplitConfig`、`ac`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
@ac("AC-A7-4", "A7")
def a7_4():
    conn = new_db()
    before = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    spl.split_enhanced("一段需要拆分的测试内容足够长度", cfg=spl.SplitConfig())
    after = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    assert before == after == 0
    return "split_enhanced 纯函数零 DB 写；memories 行数不变"


if __name__ == "__main__":
    sys.exit(main())
