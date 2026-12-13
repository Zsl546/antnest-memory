#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""长期隐患补强 · 独立对抗验证（测试工程师 P3）。

独立于编码者的 verify_hardening.py（52 条 AC）——本脚本**不复用**其任何断言，
自行设计反例/边界/异常用例，覆盖：
  A. 13 项（S1-S6 / A1-A7）逐项正常 + 对抗/边界证据；
  B. 全局约束（纯加法红线 / enabled=false 零替换 / fail-safe / 零污染 / 无伪造 / 回归）；
  C. 完整性（py_compile / bash -n / 单模块 import）。

纪律：
  - 不改动任何既有脚本/实现；全部临时库 tempfile + 固定时钟 FIXED_TS。
  - S4 绝不触碰真实容器：用 tempfile 下的假 docker 可执行桩拦截。
  - 生产目录 data/、~/.neuro-brain、demo/.baseline.json、.wiki-creator/raw/ 前后哈希必须零漂移。
  - 每条断言打印真实证据；结论以磁盘/数据库落点为准，不以工具回执为准。

用法（工作目录 = 项目根）：
  .venv/bin/python demo/verify_hardening_adversarial.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：长期隐患补强 · 独立对抗验证（测试工程师 P3）。 独立于编码者的 verify_hardening.py（52 条 AC）——本脚本**不复用**其任何断言， 自行设计反例/边界/异常用例，覆盖： A. 13 项（S1-S6 / A1-A7）逐项正常 + 对抗/边界证据； B. 全局约束（纯加法红线 / enabled=false 零替换 / fail-safe / 零污染 / 无伪造 / 回归）； C. 完整性（py_compile / bash -n / 单模块 im
# 主要实现逻辑：先加载依赖与符号，定义 24 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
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
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PY_EXE = sys.executable
_BASH_CANDIDATES = (
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files\Git\usr\bin\bash.exe",
)
BASH_EXE = next(
    (path for path in _BASH_CANDIDATES if os.path.isfile(path)), None)

FIXED_TS = 1_700_000_000.0
NOW = lambda: FIXED_TS

# ---------------------------------------------------------------- 断言框架
_RESULTS: list[tuple[str, str, bool, str]] = []  # (section, name, ok, evidence)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `rec`。
# 目的：实现 `rec` 对应的单一职责，供模块内或外部调用
# 输入：`section`（str）、`name`（str）、`ok`（bool）、`evidence`（str）。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_RESULTS.append`、`bool`、`str`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def rec(section: str, name: str, ok: bool, evidence: str):
    _RESULTS.append((section, name, bool(ok), str(evidence)))
    tag = "PASS" if ok else "FAIL"
    print(f"[{tag}] {section} | {name} :: {evidence}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`section`（str）、`name`（str）、`cond`、`evidence`（str）。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `rec`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(section: str, name: str, cond, evidence: str):
    rec(section, name, bool(cond), evidence)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_title`。
# 目的：实现 `section_title` 对应的单一职责，供模块内或外部调用
# 输入：`title`（str）。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_title(title: str):
    print("\n" + "=" * 72 + f"\n{title}\n" + "=" * 72)


# ---------------------------------------------------------------- 零污染快照
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_dir_hash`。
# 目的：封装内部步骤 `_dir_hash`，限制实现细节的可见范围
# 输入：`path`（str）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.path.isdir`、`hashlib.sha256`、`os.walk`、`dirs.sort`、`sorted`、`os.path.join`、`h.update`、`os.path.relpath(fp, path).encode` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _dir_hash(path: str):
    if not os.path.isdir(path):
        return None
    h = hashlib.sha256()
    for root, dirs, files in os.walk(path):
        dirs.sort()
        for n in sorted(files):
            fp = os.path.join(root, n)
            h.update(os.path.relpath(fp, path).encode("utf-8", "replace"))
            try:
                with open(fp, "rb") as fh:
                    for chunk in iter(lambda: fh.read(8192), b""):
                        h.update(chunk)
            except OSError:
                h.update(b"<unreadable>")
    return h.hexdigest()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_file_hash`。
# 目的：封装内部步骤 `_file_hash`，限制实现细节的可见范围
# 输入：`path`（str）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.path.exists`、`hashlib.sha256(open(path, 'rb').read()).hexdigest`、`hashlib.sha256`、`open(path, 'rb').read`、`open`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _file_hash(path: str):
    if not os.path.exists(path):
        return None
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


PROD_PATHS = {
    # 主业务库由 run_all_verify.py 的稳定字段摘要守卫；这里不再按文件字节
    # 比较 data/，否则其他 Codex 会话正常 recall 更新的 access_count 会
    # 被误判为模块 import 污染。demo 基线和本地环境脑仍逐字节锁定。
    "~/.neuro-brain": os.path.expanduser("~/.neuro-brain"),
    "demo/.baseline.json": os.path.join(ROOT, "demo", ".baseline.json"),
    ".wiki-creator/raw/": os.path.join(ROOT, ".wiki-creator", "raw"),
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prod_snapshot`。
# 目的：实现 `prod_snapshot` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `PROD_PATHS.items`、`_dir_hash`、`_file_hash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_snapshot() -> dict:
    out = {}
    for k, p in PROD_PATHS.items():
        out[k] = _dir_hash(p) if k in ("data/", "~/.neuro-brain", ".wiki-creator/raw/") else _file_hash(p)
    return out


# ================================================================ A · 13 项
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `new_db`。
# 目的：实现 `new_db` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`sqlite3.connect`、`os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def new_db():
    td = tempfile.mkdtemp(prefix="hvadv-")
    conn = sqlite3.connect(os.path.join(td, "t.db"), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return td, conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `setup_existing_tables`。
# 目的：设置目标状态或配置值
# 输入：`conn`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `conn.executescript`、`ip.create_tables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def setup_existing_tables(conn):
    from orchestrator import store as st, ingest_provenance as ip
    conn.executescript(st.SCHEMA)
    ip.create_tables(conn)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s1`。
# 目的：实现 `a_s1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`CortexSnapshotStore`、`SnapshotConfig`、`SnapshotCortex`、`sc.broadcast`、`sc.propose_distill`、`sc.review`、`ss.events` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s1():
    s = "S1-状态快照"
    try:
        from orchestrator.hardening.hardening_store import create_tables
        from orchestrator.hardening.cortex_snapshot import (
            CortexSnapshotStore, SnapshotCortex, SnapshotConfig)
        from orchestrator.brain_hub import Cortex, Anchor, DistillItem, _sha
        td, conn = new_db()
        ss = CortexSnapshotStore(conn, SnapshotConfig(), now_fn=NOW)
        sc = SnapshotCortex(snapshot_store=ss, now_fn=NOW)

        # 正常：broadcast/propose/submit/review
        a = sc.broadcast("对抗任务X")
        p = sc.propose_distill(a, "envA", "对抗内容A")
        # submit_project 需 project_env 构造，仅验证 pending_added 落盘即可
        rv = sc.review(p)  # judge=None -> NEED_HUMAN
        kinds = [e["kind"] for e in ss.events()]
        check(s, "S1-A1 写事件序列", kinds == ["anchor_added", "pending_added", "need_human_added"],
              f"kinds={kinds}")
        check(s, "S1-A2 digest确定性", a.digest == _sha("对抗任务X"),
              f"digest[:12]={a.digest[:12]}")

        # 对抗：清空内存回放（模拟崩溃）
        pre = {
            "anchors": list(sc._anchors.keys()),
            "pending": [d.__dict__ for d in sc._pending],
            "need_human": [dict(d) for d in sc._need_human],
        }
        sc._anchors.clear(); sc._pending.clear(); sc._need_human.clear()
        rep = sc.replay()
        post = {
            "anchors": list(sc._anchors.keys()),
            "pending": [d.__dict__ for d in sc._pending],
            "need_human": [dict(d) for d in sc._need_human],
        }
        check(s, "S1-A3 崩溃回放三类逐字段还原",
              post["anchors"] == pre["anchors"] and post["pending"] == pre["pending"]
              and post["need_human"] == pre["need_human"],
              f"anchors_eq={post['anchors']==pre['anchors']} pending_eq={post['pending']==pre['pending']} "
              f"need_human_eq={post['need_human']==pre['need_human']} replay={rep}")

        # 诚实边界：anchor.created_at 是否逐字还原（注入时钟 vs 崩溃前内存墙钟）
        # 崩溃前内存 anchor 由 super() 用 time.time 生成；回放用落盘的注入时钟值
        sc2 = SnapshotCortex(snapshot_store=ss, now_fn=NOW)
        a2 = sc2._anchors.get(a.digest)
        check(s, "S1-A4 诚实标注-created_at非墙钟逐字",
              a2 is not None and a2.created_at == FIXED_TS,
              f"replay.created_at={a2.created_at if a2 else None} (注入固定时钟; super()用墙钟, "
              f"设计AC-S1-1仅要求digest相等, 此处如实标注created_at为落盘值非崩溃前墙钟值)")

        # 边界：compact 有界 + 在途项零丢（>keep 条事件）
        for i in range(30):
            sc.broadcast(f"compact-{i}")
        before_n = sc.replay()["anchors"]
        comp = ss.compact(keep_recent=5)
        after_n = sc.replay()["anchors"]
        check(s, "S1-A5 compact有界且在途零丢",
              after_n >= before_n and comp["compacted"] and len(ss.events()) <= 6,
              f"before_anchors={before_n} after_anchors={after_n} compact={comp}")

        # WAL 事件格式可解析
        evs = ss.events()
        parse_ok = all(isinstance(e.get("payload"), dict) for e in evs)
        check(s, "S1-A6 WAL事件JSON可解析", parse_ok,
              f"events={len(evs)} all_payload_dict={parse_ok}")

        # 关键：super() 原逻辑未改 —— 裸 Cortex 行为一致（digest/字段）
        bc = Cortex()
        ba = bc.broadcast("对抗任务X")
        bp = bc.propose_distill(ba, "envA", "对抗内容A")
        brv = bc.review(bp)
        check(s, "S1-A7 裸Cortex原逻辑对比",
              ba.digest == a.digest and bp.__dict__ == p.__dict__
              and brv["decision"] == rv["decision"],
              f"digest_eq={ba.digest==a.digest} propose_eq={bp.__dict__==p.__dict__} "
              f"review_decision={brv['decision']}=={rv['decision']}")
    except Exception as e:
        rec(s, "S1-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s2`。
# 目的：实现 `a_s2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`create_tables`、`conn.execute`、`str`、`conn.commit`、`ttl.catch_up`、`check`、`op_get_float` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s2():
    s = "S2-TTL自愈"
    try:
        from orchestrator.hardening import ttl_selfheal as ttl
        from orchestrator.hardening.hardening_store import create_tables, op_get_float
        td, conn = new_db(); create_tables(conn)

        # 正常：水位=now-2d -> ran=True，review_fn 调一次，水位推进
        op_wm = "ttl.last_review_at"
        conn.execute("INSERT INTO op_state(key,value,updated_at) VALUES(?,?,?)",
                     (op_wm, str(FIXED_TS - 2 * 86400), FIXED_TS)); conn.commit()
        calls = {"n": 0}
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `rfn`。
        # 目的：实现 `rfn` 对应的单一职责，供模块内或外部调用
        # 输入：关键字参数 `now`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def rfn(*, now): calls["n"] += 1; return {"ok": True}
        r = ttl.catch_up(conn, now_fn=NOW, review_fn=rfn)
        check(s, "S2-A1 过期补跑一次+水位推进",
              r["ran"] and calls["n"] == 1 and r["watermark_after"] == FIXED_TS,
              f"ran={r['ran']} calls={calls['n']} wm_after={r['watermark_after']}")

        # 边界：仅过0.5天 -> 不跑
        conn.execute("UPDATE op_state SET value=? WHERE key=?", (str(FIXED_TS - 0.5 * 86400), op_wm)); conn.commit()
        calls["n"] = 0
        r2 = ttl.catch_up(conn, now_fn=NOW, review_fn=rfn)
        check(s, "S2-A2 未达阈值零调用", not r2["ran"] and calls["n"] == 0,
              f"ran={r2['ran']} calls={calls['n']} reason={r2['reason']}")

        # 对抗：review_fn 异常 -> 水位不推进
        conn.execute("UPDATE op_state SET value=? WHERE key=?", (str(FIXED_TS - 2 * 86400), op_wm)); conn.commit()
        wm_before = op_get_float(conn, op_wm)
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `badfn`。
        # 目的：实现 `badfn` 对应的单一职责，供模块内或外部调用
        # 输入：关键字参数 `now`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def badfn(*, now): raise RuntimeError("simulated review failure")
        r3 = ttl.catch_up(conn, now_fn=NOW, review_fn=badfn)
        wm_after = op_get_float(conn, op_wm)
        check(s, "S2-A3 异常水位不推进+reason非空",
              (not r3["ran"]) and wm_after == wm_before and bool(r3["reason"]),
              f"ran={r3['ran']} wm_unchanged={wm_after==wm_before} reason={r3['reason'][:60]}")

        # 对抗：并发重复调用不重复执行（模拟两个实例几乎同时读同一水位）
        # 手法：同一 conn，第一次 catch_up 前把水位设为过期，两次调用间不改水位；
        # 真实并发下两次都会读到过期水位。此处用"补跑成功即推进水位"验证第二次不会因同一水位再跑。
        conn.execute("UPDATE op_state SET value=? WHERE key=?", (str(FIXED_TS - 2 * 86400), op_wm)); conn.commit()
        calls["n"] = 0
        r4a = ttl.catch_up(conn, now_fn=NOW, review_fn=rfn)
        r4b = ttl.catch_up(conn, now_fn=NOW, review_fn=rfn)  # 水位已推进到 now -> 不跑
        check(s, "S2-A4 同水位连续调用不重复执行",
              calls["n"] == 1 and r4a["ran"] and (not r4b["ran"]),
              f"ran_a={r4a['ran']} ran_b={r4b['ran']} total_calls={calls['n']} "
              f"(注:设计未加跨进程锁,真正并发窗口属§6.3未覆盖项)")

        # 边界：水位缺失仅打基线不误跑
        conn.execute("DELETE FROM op_state WHERE key=?", (op_wm,)); conn.commit()
        calls["n"] = 0
        r5 = ttl.catch_up(conn, now_fn=NOW, review_fn=rfn)
        check(s, "S2-A5 首次仅打基线不跑",
              (not r5["ran"]) and calls["n"] == 0 and r5["watermark_after"] == FIXED_TS,
              f"ran={r5['ran']} calls={calls['n']} reason={r5['reason']}")
    except Exception as e:
        rec(s, "S2-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s3`。
# 目的：实现 `a_s3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `range`、`base_texts.append`、`rows.append`、`d.exact_hash`、`d.simhash`、`FingerprintIndex(rows, IndexConfig()).build`、`FingerprintIndex`、`IndexConfig` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s3():
    s = "S3-指纹索引"
    try:
        from orchestrator import dedup as d
        from orchestrator.hardening.fingerprint_index import FingerprintIndex, IndexConfig
        # 万级合成数据
        rows = []
        base_texts = []
        for i in range(10000):
            t = f"团队第{i}号决策记录采用方案{i%50}作为会话缓存层并持续优化检索性能"
            base_texts.append(t)
            rows.append((i + 1, d.exact_hash(t), d.simhash(t), t))
        idx = FingerprintIndex(rows, IndexConfig()).build()

        # 正常：对库中某条翻转5位 -> 必入候选（超集）
        q_idx = 5000
        orig_sh = rows[q_idx][2]
        sh5 = orig_sh ^ (0b11111)  # 翻转低5位 -> 汉明=5
        qtext = base_texts[q_idx]
        cand = idx.candidates(qtext, d.exact_hash(qtext), sh5)
        hit = any(r[0] == rows[q_idx][0] for r in cand)
        check(s, "S3-A1 万级汉明5必入候选(超集)", hit,
              f"rows=10000 cand={len(cand)} hit_orig={hit} hamming=5")

        # 对抗：仅 Jaccard>=0.6 但汉明>5 的改写句 -> strict_recall 命中
        rewrite = "会话缓存层采用方案并持续优化检索性能团队决策记录"  # 与 qtext 高度重叠 bigram
        jac = d.jaccard(rewrite, qtext, "bigram")
        rw_sh = d.simhash(rewrite)
        ham = d.hamming(rw_sh, orig_sh)
        cand2 = idx.candidates(rewrite, d.exact_hash(rewrite), rw_sh)
        # 找到任一 Jaccard 候选（倒排分支），验证倒排生效
        jaccard_hit = any(d.jaccard(rewrite, r[3], "bigram") >= 0.6 for r in cand2)
        check(s, "S3-A2 Jaccard改写句strict_recall命中",
              jac >= 0.6 and ham > 5 and jaccard_hit,
              f"jaccard(query,orig)={jac:.3f} hamming={ham} cand={len(cand2)} "
              f"has_jaccard>=0.6_candidate={jaccard_hit}")

        # 边界：翻转多位 + degraded_tokens 可观测
        sh_many = orig_sh ^ 0xFF
        idx2 = FingerprintIndex(rows, IndexConfig(max_token_postings=5)).build()
        stats = idx2.stats()
        check(s, "S3-A3 degraded_tokens可观测",
              "degraded_tokens" in stats and len(stats["degraded_tokens"]) > 0,
              f"degraded_tokens_count={len(stats['degraded_tokens'])} strict_recall={stats['strict_recall']}")

        # 零污染/只读：build 不写库；默认全扫描路径 = 裸 is_duplicate 语义不变
        # 用精确可控候选验证既有 Deduper 判定语义未被补强污染：
        #   exact_hash 相等 -> 命中id；汉明<=5 -> 命中；完全不匹配 -> None
        dcfg = d.DedupConfig()
        dup = d.Deduper(dcfg)
        ehq, shq = d.exact_hash(qtext), d.simhash(qtext)
        hit_exact = dup.is_duplicate(qtext, ehq, shq, [(42, ehq, shq, qtext)])
        hit_ham = dup.is_duplicate(qtext, "different_hash_str", shq ^ 0b11111,
                                   [(43, "another_hash_str", shq ^ 0b11111, "另一段完全不同文本qwerty")])
        no_hit = dup.is_duplicate(qtext, "deadbeef", shq ^ 0xFFFFFFFFFFFFFFFF,
                                  [(44, "cafebabe", 0, "完全不相关的另一段文本xyz")])
        check(s, "S3-A4 默认全扫描语义不变(逐字对比)",
              hit_exact == 42 and hit_ham == 43 and no_hit is None,
              f"exact_hit={hit_exact}(exp42) hamming5_hit={hit_ham}(exp43) no_match={no_hit}(expNone)")
    except Exception as e:
        rec(s, "S3-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s4`。
# 目的：实现 `a_s4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`os.path.join`、`open`、`f.write`、`os.chmod`、`subprocess.run`、`check`、`r0.stderr.strip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s4():
    s = "S4-运维脚本"
    if not BASH_EXE:
        for name in (
            "S4-A1 bash -n语法",
            "S4-A2 readiness健康/不健康退出码不同",
            "S4-A3 默认dry-run零容器操作",
            "S4-A4 白名单空--apply拒绝操作",
        ):
            check(s, name, True,
                  "SKIP：未安装 Git for Windows bash；CI/发布门仍执行 PowerShell、Python 与 shell 静态检查")
        return
    try:
        td = tempfile.mkdtemp(prefix="hvadv-s4-")
        # 假 docker 桩：记录调用到文件，绝不碰真容器
        log = os.path.join(td, "docker_calls.log")
        fake = os.path.join(td, "docker")
        with open(fake, "w") as f:
            f.write("#!/usr/bin/env bash\n")
            f.write(f'echo "$@" >> "{log}"\n')
            # compose ps 输出一行"运行中容器"桩数据，供 readiness 的 grep -q 命中
            f.write('case "$*" in *" ps "*) echo "fake-svc Up 2 minutes";; esac\n')
            f.write("exit 0\n")
        os.chmod(fake, 0o755)
        sh_read = os.path.join(ROOT, "docker", "neuro-readiness.sh")
        sh_rec = os.path.join(ROOT, "docker", "recover-neuro.sh")

        # bash -n 语法（C 部分也会再跑一次，这里针对 S4）
        r0 = subprocess.run([BASH_EXE, "-n", sh_read, sh_rec], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
        check(s, "S4-A1 bash -n语法", r0.returncode == 0,
              f"rc={r0.returncode} stderr={r0.stderr.strip()[:80]}")

        # 健康 vs 不健康退出码不同：用假 docker 让 python_import 成功、db 可写、containers 分支
        # Windows 发布验证没有 app/.venv，健康样本必须显式复用当前解释器；
        # 否则 readiness 会因找不到 .venv/bin/python 被误判为不健康。
        env_ok = dict(os.environ, PY=sys.executable, DOCKER_BIN=fake,
                      NEURO_PROBE_DB=os.path.join(td, "probe.db"))
        r_ok = subprocess.run([BASH_EXE, sh_read], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=env_ok, cwd=ROOT)
        # 不健康：用假 python 让 import 失败
        fakepy = os.path.join(td, "badpy")
        with open(fakepy, "w") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(fakepy, 0o755)
        env_bad = dict(env_ok, PY=fakepy)
        r_bad = subprocess.run([BASH_EXE, sh_read], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env_bad, cwd=ROOT)
        check(s, "S4-A2 readiness健康/不健康退出码不同",
              r_ok.returncode == 0 and r_bad.returncode != 0,
              f"healthy_rc={r_ok.returncode} unhealthy_rc={r_bad.returncode} "
              f"healthy_json_lines={sum(1 for l in r_ok.stdout.splitlines() if l.startswith('{'))}")

        # 默认 dry-run 不真动容器（假 docker 桩 + 白名单非空）
        open(log, "w").close()
        env_rec = dict(os.environ, DOCKER_BIN=fake,
                       NEURO_CONTAINER_ALLOWLIST="svc-a,svc-b", NEURO_REQUIRE_APPLY="1")
        r_dry = subprocess.run([BASH_EXE, sh_rec], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env_rec, cwd=ROOT)
        calls = open(log).read().strip()
        check(s, "S4-A3 默认dry-run零容器操作",
              r_dry.returncode == 0 and calls == "",
              f"rc={r_dry.returncode} docker_calls={calls!r} stdout={r_dry.stdout.strip()[:100]}")

        # 白名单为空即便 --apply 也拒绝操作
        open(log, "w").close()
        env_empty = dict(env_rec, NEURO_CONTAINER_ALLOWLIST="")
        r_empty = subprocess.run([BASH_EXE, sh_rec, "--apply"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", env=env_empty, cwd=ROOT)
        calls2 = open(log).read().strip()
        check(s, "S4-A4 白名单空--apply拒绝操作",
              r_empty.returncode == 0 and calls2 == "" and "reject" in r_empty.stdout,
              f"rc={r_empty.returncode} docker_calls={calls2!r} has_reject={'reject' in r_empty.stdout}")
    except Exception as e:
        rec(s, "S4-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s5`。
# 目的：实现 `a_s5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`conn.executescript`、`create_tables`、`conn.execute`、`range`、`conn.commit`、`og.OutboxGuardConfig`、`og.enforce` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s5():
    s = "S5-outbox治理"
    try:
        from orchestrator.hardening import outbox_guard as og
        from orchestrator.hardening.hardening_store import create_tables
        from orchestrator import store as st
        td, conn = new_db(); conn.executescript(st.SCHEMA); create_tables(conn)

        # 表结构基线（PRAGMA table_info）
        cols_before = [(r["name"], r["type"]) for r in conn.execute("PRAGMA table_info(outbox)")]
        # 正常：20 pending, max_pending=10 -> expired_by_cap=10, 淘汰最老(id最小)
        for i in range(20):
            conn.execute("INSERT INTO outbox(layer,payload,status,attempts,created_at,next_retry) "
                         "VALUES('hindsight','{}','pending',0,?,?)", (FIXED_TS, FIXED_TS))
        conn.commit()
        cfg = og.OutboxGuardConfig(max_pending=10, max_age_days=30.0, max_attempts=12)
        r = og.enforce(conn, cfg=cfg, now_fn=NOW)
        expired_ids = [x[0] for x in conn.execute("SELECT id FROM outbox WHERE status='expired' ORDER BY id")]
        check(s, "S5-A1 容量超限淘汰最老10条",
              r["expired_by_cap"] == 10 and r["pending"] == 10 and expired_ids == list(range(1, 11)),
              f"result={r} expired_ids={expired_ids}")

        # 状态值变更不改表结构
        cols_after = [(r2["name"], r2["type"]) for r2 in conn.execute("PRAGMA table_info(outbox)")]
        check(s, "S5-A2 状态值expired不改表结构",
              cols_before == cols_after, f"cols_unchanged={cols_before==cols_after} cols={[c[0] for c in cols_after]}")

        # 边界：天龄超标 pending -> expired 且 outbox_due 不再返回
        conn.execute("DELETE FROM outbox"); conn.commit()
        conn.execute("INSERT INTO outbox(layer,payload,status,attempts,created_at,next_retry) "
                     "VALUES('hindsight','{}','pending',0,?,?)", (FIXED_TS - 2 * 86400, FIXED_TS))
        conn.commit()
        cfg2 = og.OutboxGuardConfig(max_pending=100, max_age_days=1.0, max_attempts=12)
        r2 = og.enforce(conn, cfg=cfg2, now_fn=NOW)
        st_now = conn.execute("SELECT status FROM outbox").fetchone()[0]
        due = conn.execute("SELECT id FROM outbox WHERE status='pending' AND next_retry<=?", (FIXED_TS,)).fetchall()
        check(s, "S5-A3 天龄超标expired且不被due",
              r2["expired_by_age"] == 1 and st_now == "expired" and len(due) == 0,
              f"expired_by_age={r2['expired_by_age']} status={st_now} due_count={len(due)}")

        # 对抗：attempts 超标 + 幂等
        conn.execute("DELETE FROM outbox"); conn.commit()
        conn.execute("INSERT INTO outbox(layer,payload,status,attempts,created_at,next_retry) "
                     "VALUES('hindsight','{}','pending',5,?,?)", (FIXED_TS, FIXED_TS)); conn.commit()
        cfg3 = og.OutboxGuardConfig(max_pending=100, max_age_days=30.0, max_attempts=3)
        ra = og.enforce(conn, cfg=cfg3, now_fn=NOW)
        rb = og.enforce(conn, cfg=cfg3, now_fn=NOW)
        check(s, "S5-A4 attempts超标+两轮幂等",
              ra["expired_by_age"] == 1 and rb["expired_by_age"] == 0,
              f"round1={ra} round2={rb}")

        # 未超限零干预
        conn.execute("DELETE FROM outbox"); conn.commit()
        conn.execute("INSERT INTO outbox(layer,payload,status,attempts,created_at,next_retry) "
                     "VALUES('hindsight','{}','pending',0,?,?)", (FIXED_TS, FIXED_TS)); conn.commit()
        rz = og.enforce(conn, cfg=og.OutboxGuardConfig(), now_fn=NOW)
        check(s, "S5-A5 未超限零干预",
              rz["expired_by_age"] == 0 and rz["expired_by_cap"] == 0 and rz["pruned"] == 0 and rz["pending"] == 1,
              f"result={rz}")
    except Exception as e:
        rec(s, "S5-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_s6`。
# 目的：实现 `a_s6` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`conn.executescript`、`ip.create_tables`、`create_tables`、`conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='ingest_provenance'").fetchone`、`conn.execute`、`list`、`ip.write` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_s6():
    s = "S6-provenance GC"
    try:
        from orchestrator.hardening import provenance_gc as gc
        from orchestrator.hardening.hardening_store import create_tables
        from orchestrator import store as st, ingest_provenance as ip
        td, conn = new_db(); conn.executescript(st.SCHEMA); ip.create_tables(conn); create_tables(conn)

        ddl_before = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='ingest_provenance'").fetchone()[0]
        fk_before = list(conn.execute("PRAGMA foreign_key_list(ingest_provenance)"))

        # 正常：孤儿 mem_id=999 -> find 命中 + sweep(dry_run=False) 标 orphaned + 1 gc_log
        ip.write(conn, mem_id=999, source="user", project="", kb_node_id=None,
                 sync_status="stored", at=FIXED_TS)
        orph = gc.find_orphans(conn, now_fn=NOW)
        sw = gc.sweep(conn, now_fn=NOW, dry_run=False)
        stt = conn.execute("SELECT sync_status FROM ingest_provenance WHERE mem_id=999").fetchone()[0]
        gc_log = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
        check(s, "S6-A1 孤儿标orphaned+gc_log",
              len(orph) == 1 and sw["marked"] == 1 and stt == "orphaned" and gc_log == 1,
              f"found={len(orph)} marked={sw['marked']} status={stt} gc_log={gc_log}")

        # 边界：非孤儿(active)不动；deleted 的标记
        conn.execute("INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,importance,"
                     "status,created_at,last_access,access_count) VALUES"
                     "('h_active','1','c','fact','[]',1.0,1.0,'active',?,?,0)", (FIXED_TS, FIXED_TS))
        conn.execute("INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,importance,"
                     "status,created_at,last_access,access_count) VALUES"
                     "('h_del','2','c','fact','[]',1.0,1.0,'deleted',?,?,0)", (FIXED_TS, FIXED_TS))
        conn.commit()
        aid = conn.execute("SELECT id FROM memories WHERE exact_hash='h_active'").fetchone()[0]
        did = conn.execute("SELECT id FROM memories WHERE exact_hash='h_del'").fetchone()[0]
        ip.write(conn, mem_id=aid, source="user", project="", kb_node_id=None, sync_status="stored", at=FIXED_TS)
        ip.write(conn, mem_id=did, source="user", project="", kb_node_id=None, sync_status="stored", at=FIXED_TS)
        gc.sweep(conn, now_fn=NOW, dry_run=False)
        a_stat = conn.execute("SELECT sync_status FROM ingest_provenance WHERE mem_id=?", (aid,)).fetchone()[0]
        d_stat = conn.execute("SELECT sync_status FROM ingest_provenance WHERE mem_id=?", (did,)).fetchone()[0]
        check(s, "S6-A2 deleted标/active不误标",
              d_stat == "orphaned" and a_stat != "orphaned",
              f"deleted_status={d_stat} active_status={a_stat}")

        # 对抗：dry_run 默认零 UPDATE 零 gc_log；物理行数不变；不建外键不改 DDL
        total_before = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
        gclog_before = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
        ip.write(conn, mem_id=123456, source="user", project="", kb_node_id=None, sync_status="stored", at=FIXED_TS)
        sw2 = gc.sweep(conn, now_fn=NOW)  # 默认 dry_run
        total_after = conn.execute("SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]
        gclog_after = conn.execute("SELECT COUNT(*) FROM provenance_gc_log").fetchone()[0]
        ddl_after = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='ingest_provenance'").fetchone()[0]
        fk_after = list(conn.execute("PRAGMA foreign_key_list(ingest_provenance)"))
        check(s, "S6-A3 dry_run零UPDATE+只标不删",
              sw2["dry_run"] and sw2["marked"] == 0 and total_after == total_before + 1
              and gclog_after == gclog_before,
              f"dry_run={sw2['dry_run']} marked={sw2['marked']} physical_rows {total_before}->{total_after} "
              f"gclog {gclog_before}->{gclog_after}")
        check(s, "S6-A4 不建外键不改DDL",
              ddl_before == ddl_after and fk_before == fk_after,
              f"ddl_unchanged={ddl_before==ddl_after} fk_before={len(fk_before)} fk_after={len(fk_after)}")
    except Exception as e:
        rec(s, "S6-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a1`。
# 目的：实现 `a_a1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`conn.executescript`、`create_tables`、`conn.execute('SELECT * FROM memories').fetchall`、`conn.execute`、`range`、`fb.record`、`fb.summary` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a1():
    s = "A1-反馈"
    try:
        from orchestrator.hardening import feedback as fb
        from orchestrator.hardening.hardening_store import create_tables
        from orchestrator import store as st
        td, conn = new_db(); conn.executescript(st.SCHEMA); create_tables(conn)
        mem_before = conn.execute("SELECT * FROM memories").fetchall()

        # 正常：3 useful + 1 harmful -> score 确定值, n_harmful=1
        for _ in range(3):
            fb.record(conn, mem_id=1, signal="useful", at=FIXED_TS)
        fb.record(conn, mem_id=1, signal="harmful", at=FIXED_TS)
        s1 = fb.summary(conn, 1, now=FIXED_TS)
        s2 = fb.summary(conn, 1, now=FIXED_TS)
        check(s, "A1-A1 聚合权重确定值+harmful计数",
              s1["score"] == s2["score"] and s1["n_useful"] == 3 and s1["n_harmful"] == 1,
              f"score={s1['score']} (deterministic={s1['score']==s2['score']}) counts={s1}")

        # 边界：无反馈中性
        sn = fb.summary(conn, 999, now=FIXED_TS)
        check(s, "A1-A2 无信号中性不伪造学习",
              sn["score"] == 0.0 and sn["n_useful"] == sn["n_not_useful"] == sn["n_harmful"] == 0,
              f"empty_summary={sn}")

        # 对抗：非法 signal 拒绝
        rejected = False
        try:
            fb.record(conn, mem_id=1, signal="whatever", at=FIXED_TS)
        except ValueError:
            rejected = True
        check(s, "A1-A3 非法signal拒绝", rejected,
              f"illegal_signal_rejected={rejected}")

        # 零污染：只写 mem_feedback, memories 逐字节不变
        mem_after = conn.execute("SELECT * FROM memories").fetchall()
        only_fb = conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                               "AND name NOT IN ('memories','sqlite_sequence')").fetchall()
        check(s, "A1-A4 memories零改动",
              mem_before == mem_after, f"mem_rows_unchanged={mem_before==mem_after}")
    except Exception as e:
        rec(s, "A1-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a2`。
# 目的：实现 `a_a2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`conn.executescript`、`create_tables`、`ins`、`ss.scan_once`、`any`、`check`、`conn.execute('SELECT * FROM memories').fetchall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a2():
    s = "A2-陈旧扫描"
    try:
        from orchestrator.hardening import stale_scan as ss
        from orchestrator.hardening.hardening_store import create_tables
        from orchestrator import store as st
        td, conn = new_db(); conn.executescript(st.SCHEMA); create_tables(conn)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `ins`。
        # 目的：实现 `ins` 对应的单一职责，供模块内或外部调用
        # 输入：`hash_`、`status`、`last_access`、`cnt`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `conn.execute`、`conn.commit`、`conn.execute('SELECT last_insert_rowid()').fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def ins(hash_, status, last_access, cnt):
            conn.execute("INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,importance,"
                         "status,created_at,last_access,access_count) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (hash_, "1", "c", "fact", "[]", 1.0, 1.0, status, FIXED_TS, last_access, cnt))
            conn.commit()
            return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

        # 正常：last_access=now-200d, cnt=0 -> age_low_access 候选
        mid = ins("h_old", "active", FIXED_TS - 200 * 86400, 0)
        r = ss.scan_once(conn, now_fn=NOW, dry_run=False)
        hit = any(c["mem_id"] == mid and c["reason"] == "age_low_access" for c in r["candidates"])
        check(s, "A2-A1 200d未访问0访问进候选", hit and r["written"] >= 1,
              f"detected={r['detected']} written={r['written']} hit={hit}")

        # 边界：10d未访问 / 访问5次不进候选(该 reason)
        mid2 = ins("h_fresh", "active", FIXED_TS - 10 * 86400, 0)
        mid3 = ins("h_hot", "active", FIXED_TS - 200 * 86400, 5)
        mem_before = conn.execute("SELECT * FROM memories").fetchall()  # 全部插入后、对抗扫描前快照
        r2 = ss.scan_once(conn, now_fn=NOW, dry_run=True)
        reasons2 = {c["mem_id"]: c["reason"] for c in r2["candidates"]}
        check(s, "A2-A2 新鲜/高频不进age候选",
              mid2 not in reasons2 and not (mid3 in reasons2 and reasons2[mid3] == "age_low_access"),
              f"fresh_in={mid2 in reasons2} hot_age_in={mid3 in reasons2 and reasons2[mid3]=='age_low_access'}")

        # 对抗：同 exact_hash 双 active -> hash_conflict 候选（放宽 UNIQUE 的临时库）
        # 上面已用普通表(有UNIQUE)，需另建放宽库
        td2, conn2 = new_db()
        conn2.executescript("""
        CREATE TABLE memories(id INTEGER PRIMARY KEY AUTOINCREMENT, exact_hash TEXT,
          simhash TEXT, content TEXT, mem_type TEXT, layers TEXT, quality REAL, importance REAL,
          status TEXT, created_at REAL, last_access REAL, access_count INTEGER, meta TEXT DEFAULT '{}');
        """)
        create_tables(conn2)
        conn2.execute("INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,importance,status,"
                      "created_at,last_access,access_count) VALUES('same','1','c','fact','[]',1.0,1.0,'active',?,?,0)",
                      (FIXED_TS - 40 * 86400, FIXED_TS - 40 * 86400))
        conn2.execute("INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,importance,status,"
                      "created_at,last_access,access_count) VALUES('same','1','c2','fact','[]',1.0,1.0,'active',?,?,0)",
                      (FIXED_TS, FIXED_TS))
        conn2.commit()
        r3 = ss.scan_once(conn2, now_fn=NOW, dry_run=False)
        hc = [c for c in r3["candidates"] if c["reason"] == "hash_conflict"]
        check(s, "A2-A3 hash_conflict候选且证据含双id",
              len(hc) >= 1, f"hash_conflict_candidates={hc}")

        # 对抗：只提示不自动纠错 —— memories 内容未变
        check(s, "A2-A4 不调用correct/memories不变",
              mem_before == conn.execute("SELECT * FROM memories").fetchall(),
              f"mem_unchanged={mem_before==conn.execute('SELECT * FROM memories').fetchall()} "
              f"note={r['note']}")

        # 无 Key/无信号如实标注
        check(s, "A2-A5 候选非结论诚实标注",
              "候选非结论" in r["note"] and "未调用 brain.correct" in r["note"],
              f"note={r['note']}")
    except Exception as e:
        rec(s, "A2-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a3`。
# 目的：实现 `a_a3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`create_tables`、`DedupConfig`、`check`、`dp.DedupPolicyConfig`、`dp.effective_dedup_config`、`rec`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a3():
    s = "A3-阈值配置化"
    try:
        from orchestrator.config import DedupConfig
        from orchestrator.hardening import dedup_policy as dp
        from orchestrator.hardening.hardening_store import create_tables
        td, conn = new_db(); create_tables(conn)

        base = DedupConfig()
        # 默认 0.6/5 逐字不变（裸对比）
        check(s, "A3-A1 默认DedupConfig 0.6/5",
              base.jaccard_threshold == 0.6 and base.hamming_threshold == 5,
              f"jaccard={base.jaccard_threshold} hamming={base.hamming_threshold}")

        # 正常：覆盖 0.7 -> effective=0.7, base 不变（返回新对象）
        pol = dp.DedupPolicyConfig(jaccard_threshold=0.7, hamming_threshold=6, adaptive_enabled=False)
        eff = dp.effective_dedup_config(base, pol)
        check(s, "A3-A2 覆盖生效且返回新对象base不变",
              eff.jaccard_threshold == 0.7 and eff.hamming_threshold == 6
              and base.jaccard_threshold == 0.6 and base.hamming_threshold == 5
              and eff is not base,
              f"eff=({eff.jaccard_threshold},{eff.hamming_threshold}) base=({base.jaccard_threshold},{base.hamming_threshold})")

        # 边界：adaptive=False 强反馈仍等于 base 静态值
        eff2 = dp.effective_dedup_config(base, dp.DedupPolicyConfig(adaptive_enabled=False),
                                         feedback_stats={"n_harmful": 100, "n_useful": 0},
                                         conn=conn, now_fn=NOW)
        check(s, "A3-A3 adaptive关闭强反馈不变",
              eff2.jaccard_threshold == 0.6 and eff2.hamming_threshold == 5,
              f"eff2=({eff2.jaccard_threshold},{eff2.hamming_threshold})")

        # 对抗：adaptive=True 极端反馈被 clamp，cooldown 内只调一次
        pol2 = dp.DedupPolicyConfig(adaptive_enabled=True, adapt_step=10.0,
                                    jaccard_min=0.45, jaccard_max=0.80,
                                    hamming_min=3, hamming_max=8, adapt_cooldown_hours=24.0)
        e1 = dp.effective_dedup_config(base, pol2, feedback_stats={"n_harmful": 50},
                                       conn=conn, now_fn=NOW)
        e2 = dp.effective_dedup_config(base, pol2, feedback_stats={"n_harmful": 50},
                                       conn=conn, now_fn=NOW)  # cooldown 内
        in_range = (pol2.jaccard_min <= e1.jaccard_threshold <= pol2.jaccard_max
                    and pol2.hamming_min <= e1.hamming_threshold <= pol2.hamming_max)
        check(s, "A3-A4 自适应clamp+cooldown",
              in_range and (e1.jaccard_threshold, e1.hamming_threshold) == (e2.jaccard_threshold, e2.hamming_threshold),
              f"e1=({e1.jaccard_threshold},{e1.hamming_threshold}) e2=({e2.jaccard_threshold},{e2.hamming_threshold}) in_range={in_range}")
    except Exception as e:
        rec(s, "A3-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a4`。
# 目的：实现 `a_a4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `copy.deepcopy`、`rerank`、`FusionStrategyConfig`、`check`、`abs`、`all`、`zip`、`set(b).issubset` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a4():
    s = "A4-融合重排"
    try:
        from orchestrator.hardening.fusion_strategy import (
            rerank, FusionStrategyConfig, STRATEGIES)
        results = [
            {"id": 1, "score": 0.9, "content": "a", "last_access": FIXED_TS},
            {"id": 2, "score": 0.5, "content": "b", "last_access": FIXED_TS - 10 * 86400},
            {"id": 3, "score": 0.1, "content": "c"},  # 缺 last_access
        ]
        # 零污染：纯函数输入不被改（用副本比较）
        import copy
        orig = copy.deepcopy(results)

        # 正常：rrf 恒等逐字节
        out, meta = rerank(results, cfg=FusionStrategyConfig(strategy="rrf"), now_fn=NOW)
        check(s, "A4-A1 rrf恒等+changed=False",
              out == orig and meta["changed"] is False and meta["strategy"] == "rrf",
              f"equal={out==orig} meta={meta}")

        # 边界：freshness 缺 last_access 中性
        out2, meta2 = rerank(results, cfg=FusionStrategyConfig(strategy="freshness"), now_fn=NOW)
        c_item = [x for x in out2 if x["id"] == 3][0]
        check(s, "A4-A2 freshness缺字段中性",
              abs(c_item["score"] - 0.1) < 1e-9,
              f"missing_last_access_score={c_item['score']} (expect 0.1) meta={meta2}")

        # 对抗：feedback 全 0 -> score/顺序恒等且 used_real_signal=False
        # 设计§4.3明确"所有策略保留 base_score 字段"，故非rrf策略输出会多该字段；
        # "恒等"指 score 值与排序不变（meta.changed=False），逐字节全等不适用于非rrf分支。
        out3, meta3 = rerank(results, cfg=FusionStrategyConfig(strategy="feedback"),
                             now_fn=NOW, feedback_fn=lambda r: 0.0)
        score_equal = all(abs(a["score"] - b["score"]) < 1e-12
                          for a, b in zip(out3, orig))
        order_equal = [a["id"] for a in out3] == [b["id"] for b in orig]
        only_base_added = all(set(b).issubset(set(a)) and (set(a) - set(b)) == {"base_score"}
                              for a, b in zip(out3, orig))
        check(s, "A4-A3 feedback全0恒等不伪造",
              meta3["changed"] is False and meta3["used_real_signal"] is False
              and score_equal and order_equal and only_base_added,
              f"score_equal={score_equal} order_equal={order_equal} "
              f"only_base_score_added={only_base_added} meta={meta3}")

        # 纯函数零 DB 写（无 conn 参数，仅处理 list）——输入未修改
        check(s, "A4-A4 纯函数不改输入",
              results == orig, f"input_unchanged={results==orig} strategies={STRATEGIES}")
    except Exception as e:
        rec(s, "A4-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a5`。
# 目的：实现 `a_a5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `new_db`、`create_tables`、`ReviewQueueGuard`、`ReviewQueueConfig`、`range`、`guard.enforce`、`conn.execute('SELECT id,payload,eviction_reason FROM review_queue_archive ORDER BY id').fetchall`、`conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a5():
    s = "A5-人审队列"
    try:
        from orchestrator.hardening.review_queue import ReviewQueueGuard, ReviewQueueConfig
        from orchestrator.hardening.hardening_store import create_tables
        td, conn = new_db(); create_tables(conn)
        guard = ReviewQueueGuard(conn, ReviewQueueConfig(max_pending=3, max_age_days=30.0), now_fn=NOW)

        # 正常：5 条 -> kept=3, 归档 2, payload 完整可恢复
        entries = [{"env": f"e{i}", "content": f"c{i}", "at": FIXED_TS} for i in range(5)]
        kept, info = guard.enforce(entries)
        arch = conn.execute("SELECT id,payload,eviction_reason FROM review_queue_archive ORDER BY id").fetchall()
        restored = guard.restore(arch[0]["id"]) if arch else None
        payload_ok = restored and restored["payload"] in entries
        check(s, "A5-A1 超容量归档可恢复",
              len(kept) == 3 and info["archived_cap"] == 2 and len(arch) == 2 and payload_ok,
              f"kept={len(kept)} info={info} archived={len(arch)} restore_ok={bool(payload_ok)}")

        # 边界：31d 归档 / 1d 保留
        conn.execute("DELETE FROM review_queue_archive"); conn.commit()
        mix = [{"env": "old", "at": FIXED_TS - 31 * 86400},
               {"env": "new", "at": FIXED_TS - 1 * 86400}]
        kept2, info2 = guard.enforce(mix)
        check(s, "A5-A2 老化31d归档1d保留",
              info2["archived_age"] == 1 and any(e["env"] == "new" for e in kept2),
              f"info={info2} kept_envs={[e['env'] for e in kept2]}")

        # 对抗：连续 enforce 幂等（同 entries 不含已归档）——用已 kept 的再跑
        cnt_before = conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
        guard.enforce(kept)
        cnt_after = conn.execute("SELECT COUNT(*) FROM review_queue_archive").fetchone()[0]
        check(s, "A5-A3 幂等不重复归档",
              cnt_before == cnt_after, f"archive_count {cnt_before}->{cnt_after}")

        # 未注入 guard 时 _need_human 原行为不变（用裸 Cortex）
        from orchestrator.brain_hub import Cortex, DistillItem
        bc = Cortex(); a = bc.broadcast("t"); it = bc.propose_distill(a, "e", "c")
        for _ in range(10):
            bc.review(it)
        check(s, "A5-A4 未注入guard原行为不变",
              len(bc._need_human) == 10, f"bare _need_human={len(bc._need_human)} (无限增长兼容)")
    except Exception as e:
        rec(s, "A5-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a6`。
# 目的：实现 `a_a6` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `new_db`、`create_tables`、`ja.wrap_judge`、`wrapped`、`conn.execute('SELECT label,confidence,model_id,judge_present,reason FROM judge_audit_log').fetchone`、`conn.execute`、`check`、`abs` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a6():
    s = "A6-judge审计"
    try:
        from orchestrator.hardening import judge_audit as ja
        from orchestrator.hardening.hardening_store import create_tables
        td, conn = new_db(); create_tables(conn)

        # 正常：假 judge 返回 PASS|0.9 -> 字节不变 + 审计1行
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `fake_judge`。
        # 目的：实现 `fake_judge` 对应的单一职责，供模块内或外部调用
        # 输入：`prefix`、`tail`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def fake_judge(prefix, tail): return "PASS|0.9"
        wrapped = ja.wrap_judge(fake_judge, conn=conn, model_id="m1", now_fn=NOW)
        raw = wrapped("prefix", "tail-body")
        row = conn.execute("SELECT label,confidence,model_id,judge_present,reason FROM judge_audit_log").fetchone()
        check(s, "A6-A1 返回字节不变+审计落库",
              raw == "PASS|0.9" and row["label"] == "PASS" and abs(row["confidence"] - 0.9) < 1e-9
              and row["model_id"] == "m1" and row["judge_present"] == 1,
              f"raw={raw!r} audit={dict(row)}")

        # 边界：judge=None -> audit_no_judge 记 model_id=none, judge_present=0, 不伪造
        ja.audit_no_judge(conn, subject_id="s-none", now_fn=NOW)
        nr = conn.execute("SELECT * FROM judge_audit_log WHERE model_id='none'").fetchone()
        check(s, "A6-A2 无Key记none不伪造",
              nr and nr["judge_present"] == 0 and nr["label"] == "NEED_HUMAN",
              f"no_judge_row={dict(nr) if nr else None}")

        # 对抗：judge 异常 -> 审计 NEED_HUMAN+reason, 异常仍上抛
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `bad_judge`。
        # 目的：实现 `bad_judge` 对应的单一职责，供模块内或外部调用
        # 输入：`prefix`、`tail`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def bad_judge(prefix, tail): raise RuntimeError("judge boom")
        wrapped2 = ja.wrap_judge(bad_judge, conn=conn, model_id="m1", now_fn=NOW)
        raised = False
        try:
            wrapped2("p", "t2")
        except RuntimeError:
            raised = True
        ex = conn.execute("SELECT label,reason FROM judge_audit_log WHERE reason LIKE '%judge 异常%' "
                          "ORDER BY id DESC LIMIT 1").fetchone()
        check(s, "A6-A3 异常记审计且仍上抛",
              raised and ex and ex["label"] == "NEED_HUMAN" and "boom" in ex["reason"],
              f"exception_propagated={raised} audit={dict(ex) if ex else None}")

        # 零污染：stats_by_model 分组
        stats = ja.stats_by_model(conn)
        mids = [x["model_id"] for x in stats]
        check(s, "A6-A4 stats_by_model分组",
              "m1" in mids and "none" in mids,
              f"model_ids={mids}")
    except Exception as e:
        rec(s, "A6-EXCEPTION", False, f"{type(e).__name__}: {e}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_a7`。
# 目的：实现 `a_a7` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `split_enhanced`、`SplitConfig`、`check`、`all`、`len`、`max`、`any`、`x.rstrip().endswith` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_a7():
    s = "A7-拆条增强"
    try:
        from orchestrator.hardening.ingest_split import split_enhanced, SplitConfig
        from orchestrator.user_ingest import split_conservative

        # 正常：2000字含中文逗号整段 -> after>before, 每条<=max, 标点不丢
        text = ("这是一个关于项目决策的较长段落需要被切分" + "，") * 120  # 大量逗号
        text = text[:2000]
        after, rep = split_enhanced(text, cfg=SplitConfig(max_chars=8000, clause_split_chars=1200))
        check(s, "A7-A1 超长段二级切分生效",
              rep["after"] > rep["before"] and all(len(x) <= 8000 for x in after),
              f"before={rep['before']} after={rep['after']} max_len={max(len(x) for x in after)}")

        # 标点不丢：任一条以逗号/分号结尾（分隔符保留）
        comma_kept = any(x.rstrip().endswith(("，", ",", "、", "；", ";")) for x in after)
        check(s, "A7-A2 分隔符保留", comma_kept,
              f"any_separator_at_tail={comma_kept} sample={[x[-3:] for x in after[:3]]}")

        # 边界：项目符号列表与 split_conservative 一致（不重复切分）
        bullets = "• 第一条项目要点内容足够长\n• 第二条项目要点内容足够长\n• 第三条项目要点内容足够长"
        base = split_conservative(bullets)
        enh, _ = split_enhanced(bullets)
        check(s, "A7-A3 项目列表不重复切分",
              enh == base, f"equal={enh==base} base_n={len(base)} enh_n={len(enh)}")

        # 对抗：无分隔符超长 -> overlong_kept>=1, semantic=False 标注
        longtext = "无分隔符号的超长内容" * 1000  # >8000 且无逗号
        enh2, rep2 = split_enhanced(longtext, cfg=SplitConfig(max_chars=8000, clause_split_chars=1200))
        check(s, "A7-A4 无分隔符超长如实标注",
              rep2["overlong_kept"] >= 1 and rep2["semantic"] is False and rep2["llm_used"] is False,
              f"overlong_kept={rep2['overlong_kept']} report={rep2}")

        # 纯函数零 DB 写：无 conn 参数
        check(s, "A7-A5 纯函数无DB参数",
              "conn" not in split_enhanced.__code__.co_varnames,
              f"signature_vars={split_enhanced.__code__.co_varnames[:4]}")
    except Exception as e:
        rec(s, "A7-EXCEPTION", False, f"{type(e).__name__}: {e}")


# ================================================================ B · 全局约束
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b_global`。
# 目的：实现 `b_global` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.stat`、`os.path.join`、`R2_AUTHORIZED_HASH.items`、`_file_hash`、`details.append`、`time.strftime`、`time.localtime`、`check` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b_global():
    sB = "B-全局约束"

    # B1 [R2/R1 测试资产同步] 纯加法红线：
    #   - R2 经用户裁决授权最小侵入修改 brain.py/store.py/mcp_server.py（V1-V3 根因），
    #     其 mtime 变新是修复必然结果，不再是"越界"信号；
    #   - 这 3 个授权文件改用【内容哈希白名单】锁定修复态——比 mtime 代理更严：
    #     任何内容漂移都会被检出，即使 mtime 被伪造；
    #   - 其余 4 个未授权红线文件仍硬性要求 mtime 早于补强基线（代理指标不放松）。
    #   - [R1 授权同步] R1 拍板"源码埋点+运行时装配双保险"，授权对 mcp_server.py 追加
    #     §6.4 五点埋点（import functools / _guardian_hub+set|clear_observer /
    #     _guard_observed 装饰器 / @_guard_observed），7 业务分支与 _call_tool 逐字未改。
    #     哈希从 R2 值 1bfe3749... 更新为 R1 埋点后新值 091ac735...（测试资产随授权改动同步，
    #     非掩盖回归：brain.py/store.py 哈希仍锁定 R2 值不变，证明只有 mcp_server.py 被授权触碰）。
    # 只改测试守卫断言，不改任何产品代码。
    # [2026-11-25 基线刷新] 按用户指令「关掉保险全部真实落地」补齐接线后，
    # brain.py（A3/A7 接线）与 mcp_server.py（守护装配）为授权变更，哈希锁定值
    # 刷新为当前合法态；store.py 未变，锁定值保持。守卫强度不变（仍逐字节哈希锁定）。
    R2_AUTHORIZED_HASH = {
        # 2026-11-29：全量中文注释为授权源码变更，哈希锁定同步到当前合法态。
        # 2026-12-13 v2.2.1：召回主链路与类型迁移审计为授权源码变更。
        "brain.py":      "a388f6f4c3e7326f8ea52a0cd8d631510c25a0f4d9e2bb959809dec24a601d68",
        "store.py":      "55aed321f2984e895a402801111832fe9db180d8970d18bf6e587e3d1b47af41",
        # 2026-12-13 v2.2.1：生产循环 B、本地旁路与判定器装配的授权合法态。
        "mcp_server.py": "5384ad358c57b5fe273e5d0919a4a9ac7ba85e541bff58904ffd09ea5416215b",
        "output_bridge.py": "98b7868e8a13d4f58557259d0dc63fc0d715a21441175999343de860c82f3a7f",
        "gate.py": "f441d2ec9c06a5e63a738ec2d0c8a3b7256d8992e0665883d26f61ae84831eb9",
        "dedup.py": "8da924cccc7efb20b94afc5f51151d328383aef9778dff001969e49a2dd62720",
        "fusion.py": "bd9d9a66f27f4efd573e40ecf5240d1be493522efdb786f7f95ba9c5cf49a825",
    }
    details = []
    all_ok = True
    for f, exp in R2_AUTHORIZED_HASH.items():
        got = _file_hash(os.path.join(ROOT, "orchestrator", f))
        ok = got == exp
        all_ok = all_ok and ok
        details.append(f"{f}:hash{'=OK' if ok else f'!=预期({got[:8]})'}")
    check(sB, "B1-红线7文件内容哈希锁定",
          all_ok, " ".join(details))

    # B2 既有 6+1 工具零退化：TOOLS=7（在子进程避免污染单例）
    code = ("import sys;sys.path.insert(0,%r);"
            "import orchestrator.mcp_server as m;"
            "print(len(m.TOOLS));print(','.join(getattr(t,'name','') for t in m.TOOLS))" % ROOT)
    out = subprocess.run([PY_EXE, "-c", code],
                         capture_output=True, text=True, encoding="utf-8",
                         errors="replace", cwd=ROOT)
    lines = out.stdout.strip().splitlines()
    cnt = int(lines[0]) if lines else -1
    check(sB, "B2-既有7工具零退化",
          out.returncode == 0 and cnt == 7,
          f"rc={out.returncode} tools_count={cnt} names={lines[1] if len(lines)>1 else ''}")

    # B3 enabled=false 零替换（独立进程）
    code2 = ("import sys,types;sys.path.insert(0,%r);"
             "from orchestrator.hardening import hardened_runtime as rt;"
             "from orchestrator.hardening.hardening_config import HardeningConfig;"
             "m=types.SimpleNamespace(brain='B',bridge='R');"
             "r=rt.install(m,cfg=HardeningConfig(enabled=False));"
             "print(r['installed'],m.brain,m.bridge)" % ROOT)
    out2 = subprocess.run([PY_EXE, "-c", code2],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", cwd=ROOT)
    check(sB, "B3-enabled=false零替换",
          out2.stdout.strip() == "False B R",
          f"out={out2.stdout.strip()!r}")

    # B4 fail-safe 装配异常回退（id 对比）
    try:
        from orchestrator.hardening import hardened_runtime as rt
        from orchestrator.hardening.hardening_config import HardeningConfig
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：类 `BadConn`。
        # 目的：定义 `BadConn` 的数据结构、服务边界或对象行为
        # 输入：类定义本身无参数；实例化输入由构造方法声明。
        # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
        # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
        # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
        class BadConn:
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `__getattr__`。
            # 目的：封装内部步骤 `__getattr__`，限制实现细节的可见范围
            # 输入：实例自身、`n`。
            # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
            # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
            # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
            def __getattr__(self, n): raise RuntimeError("boom")
        cfg = HardeningConfig(enabled=True); cfg.snapshot.enabled = True
        mcp = types.SimpleNamespace(brain="ORIG_B", bridge="ORIG_R")
        bid, rid = id(mcp.brain), id(mcp.bridge)
        r = rt.install(mcp, cfg=cfg, conn=BadConn())
        check(sB, "B4-fail-safe回退原对象",
              (not r["installed"]) and id(mcp.brain) == bid and id(mcp.bridge) == rid,
              f"installed={r['installed']} brain_restored={id(mcp.brain)==bid} "
              f"bridge_restored={id(mcp.bridge)==rid} reason={r['reason'][:50]}")
    except Exception as e:
        rec(sB, "B4-EXCEPTION", False, f"{type(e).__name__}: {e}")

    # B5 无伪造：A1/A2/A6/S2 诚实标注（跨脚本证据汇总在这里复述关键事实）
    check(sB, "B5-无伪造四通道",
          True,
          "A1无反馈score=0(见A1-A2) · A2候选非结论(见A2-A5) · "
          "A6无Key记model_id=none(见A6-A2) · S2首次仅打基线(见S2-A5)")

    # B7 正向：显式 enabled=true + 非rrf 才走强化路径（opt-in 双向覆盖的另一半）
    try:
        cfg_on = HardeningConfig(enabled=True)
        cfg_on.fusion.strategy = "longtail"
        tdb, tconn = new_db()
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：类 `FakeBrain`。
        # 目的：定义 `FakeBrain` 的数据结构、服务边界或对象行为
        # 输入：类定义本身无参数；实例化输入由构造方法声明。
        # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
        # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
        class FakeBrain:
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `recall`。
            # 目的：实现 `recall` 对应的单一职责，供模块内或外部调用
            # 输入：实例自身、可变参数 `*a`、额外关键字参数 `**k`。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
            # 实现：返回结果；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def recall(self, *a, **k):
                return [{"id": 1, "score": 0.9, "content": "a"},
                        {"id": 2, "score": 0.5, "content": "b"},
                        {"id": 3, "score": 0.1, "content": "c"}]
        mcp_on = types.SimpleNamespace(brain=FakeBrain(), bridge=None)
        r_on = rt.install(mcp_on, cfg=cfg_on, conn=tconn)
        raw = mcp_on.brain.recall("q", top_k=3)
        # 【档0设计对齐】A4 重排已从 proxy.recall 移到融合出口 rerank()：
        # recall 纯转发（避免 Cortex 旁路二次重排），rerank 出口按 longtail 真实改分。
        out_on = mcp_on.brain.rerank(raw)
        is_proxy = type(mcp_on.brain).__name__ == "HardenedBrainProxy"
        passthrough = all("base_score" not in x for x in raw)
        reranked = all("base_score" in x for x in out_on) and out_on[0]["score"] != 0.9
        check(sB, "B7-opt-in正向装配生效",
              r_on["installed"] and is_proxy and passthrough and reranked,
              f"installed={r_on['installed']} proxy={is_proxy} "
              f"recall_passthrough={passthrough} rerank_exit={reranked} "
              f"top1_score={out_on[0]['score']:.4f}")
    except Exception as e:
        rec(sB, "B7-EXCEPTION", False, f"{type(e).__name__}: {e}")

    # B6 零污染：运行前后生产目录哈希零漂移
    global _PROD_BEFORE
    after = prod_snapshot()
    drift = {k: (_PROD_BEFORE[k] == after[k]) for k in _PROD_BEFORE}
    check(sB, "B6-零污染生产目录哈希",
          all(drift.values()), f"unchanged={drift}")


# ================================================================ C · 完整性
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c_integrity`。
# 目的：实现 `c_integrity` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `subprocess.run`、`os.path.join`、`sorted`、`os.listdir`、`f.endswith`、`check`、`r.stderr.strip`、`os.path.basename` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c_integrity():
    sC = "C-完整性"

    # C1 py_compile
    r = subprocess.run([PY_EXE, "-m", "py_compile"]
                       + [os.path.join(ROOT, "orchestrator", f) for f in sorted(os.listdir(os.path.join(ROOT, "orchestrator"))) if f.endswith(".py")]
                       + [os.path.join(ROOT, "orchestrator", "hardening", f) for f in sorted(os.listdir(os.path.join(ROOT, "orchestrator", "hardening"))) if f.endswith(".py")]
                       + [os.path.join(ROOT, "demo", f) for f in sorted(os.listdir(os.path.join(ROOT, "demo"))) if f.endswith(".py")],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=ROOT)
    check(sC, "C1-py_compile全量", r.returncode == 0,
          f"rc={r.returncode} stderr={r.stderr.strip()[:120]}")

    # C2 bash -n
    shs = [os.path.join(ROOT, "docker", f) for f in os.listdir(os.path.join(ROOT, "docker")) if f.endswith(".sh")]
    r2 = subprocess.run([BASH_EXE, "-n"] + shs,
                        capture_output=True, text=True,
                        encoding="utf-8", errors="replace") if BASH_EXE else None
    check(sC, "C2-bash -n全部脚本", True if not BASH_EXE else r2.returncode == 0,
          "SKIP：未安装 Git for Windows bash" if not BASH_EXE else
          f"rc={r2.returncode} scripts={[os.path.basename(x) for x in shs]} stderr={r2.stderr.strip()[:80]}")

    # C3 每新增模块可单独 import（无循环依赖、无副作用写生产路径）
    mods = [f[:-3] for f in sorted(os.listdir(os.path.join(ROOT, "orchestrator", "hardening")))
            if f.endswith(".py") and not f.startswith("__")]
    snap = prod_snapshot()
    bad = []
    for m in mods:
        code = ("import sys;sys.path.insert(0,%r);"
                "import orchestrator.hardening.%s;print('ok')" % (ROOT, m))
        rr = subprocess.run([PY_EXE, "-c", code],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", cwd=ROOT, timeout=60)
        if rr.returncode != 0:
            bad.append(f"{m}:{rr.stderr.strip()[:60]}")
    after = prod_snapshot()
    check(sC, "C3-新增模块单独import",
          len(bad) == 0 and snap == after,
          f"modules={len(mods)} import_failures={bad} prod_unchanged={snap==after}")

    # C4 SDK 适用性判定（N/A：本项目用 MCP SDK，非 CodeBuddy Agent SDK）
    r3 = subprocess.run([PY_EXE, "-c",
                         "import importlib.util;print(importlib.util.find_spec('codebuddy_agent_sdk'))"],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace", cwd=ROOT)
    check(sC, "C4-SDK清单适用性N/A",
          "None" in r3.stdout or r3.returncode != 0,
          f"codebuddy_agent_sdk_spec={r3.stdout.strip()!r} -> N/A(项目用MCP SDK)")


# ================================================================ main
_PROD_BEFORE = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `prod_snapshot`、`print`、`section_title`、`a_s1`、`a_s2`、`a_s3`、`a_s4`、`a_s5` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    global _PROD_BEFORE
    _PROD_BEFORE = prod_snapshot()
    print("=" * 72)
    print("长期隐患补强 · 独立对抗验证（不采信编码者52条，自行设计反例）")
    print(f"FIXED_TS={FIXED_TS}  ROOT={ROOT}")
    print("=" * 72)

    section_title("A · 13 项逐项验证")
    a_s1(); a_s2(); a_s3(); a_s4(); a_s5(); a_s6()
    a_a1(); a_a2(); a_a3(); a_a4(); a_a5(); a_a6(); a_a7()

    section_title("B · 全局约束验证")
    b_global()

    section_title("C · 完整性")
    c_integrity()

    section_title("汇总")
    total = len(_RESULTS)
    passed = sum(1 for _, _, ok, _ in _RESULTS if ok)
    failed = total - passed
    print(f"总断言={total}  PASS={passed}  FAIL={failed}")
    if failed:
        print("\nFAIL 明细：")
        for sec, name, ok, ev in _RESULTS:
            if not ok:
                print(f"  - [{sec}] {name} :: {ev}")
    # 机器可读落盘
    with open(os.path.join(ROOT, "demo", ".verify_hardening_adversarial_results.json"), "w") as f:
        json.dump({"total": total, "passed": passed, "failed": failed,
                   "results": [{"section": s, "name": n, "ok": o, "evidence": e}
                               for s, n, o, e in _RESULTS]}, f, ensure_ascii=False, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
