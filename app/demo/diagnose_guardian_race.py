"""G8-1 漏观测竞态诊断脚本（临时诊断用，不改变任何验收断言）。

反复执行 G8-1 的核心逻辑，在失败瞬间打印 ContextVar / _seq / _seen /
spy 计数 / db 计数 / 仲裁标志，用于定位真实根因。
用法：.venv/bin/python demo/diagnose_guardian_race.py [N]   (N 默认 50)
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：G8-1 漏观测竞态诊断脚本（临时诊断用，不改变任何验收断言）。 反复执行 G8-1 的核心逻辑，在失败瞬间打印 ContextVar / _seq / _seen / spy 计数 / db 计数 / 仲裁标志，用于定位真实根因。 用法：.venv/bin/python demo/diagnose_guardian_race.py [N] (N 默认 50)
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "demo"))

import verify_guardian as vg  # noqa: E402  (会设置 env 并 import orchestrator)

mcp = vg.mcp
gcfg = vg.gcfg
gcore = vg.gcore
rt = vg.rt
gs = vg.gs
GuardianHub = vg.GuardianHub
TestBrain = vg.TestBrain

TRACE: list[tuple[str, str]] = []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_install_trace`。
# 目的：给所有 gstore 写函数打桩，捕获被 fail-safe 吞掉的 SQLite 异常。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `getattr`、`setattr`、`make`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _install_trace():
    """给所有 gstore 写函数打桩，捕获被 fail-safe 吞掉的 SQLite 异常。"""
    for fname in ("log_call", "prune_calls", "upsert_incident", "op_set",
                  "set_incident_severity"):
        orig = getattr(gs, fname)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `make`。
        # 目的：构造测试夹具、临时对象或可复用实例
        # 输入：`orig`，默认 `orig`、`fname`，默认 `fname`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def make(orig=orig, fname=fname):
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `traced`。
            # 目的：实现 `traced` 对应的单一职责，供模块内或外部调用
            # 输入：可变参数 `*a`、额外关键字参数 `**kw`。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体直接调用 `orig`、`TRACE.append`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：异常处理或降级；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def traced(*a, **kw):
                try:
                    return orig(*a, **kw)
                except Exception as e:
                    TRACE.append((fname, f"{type(e).__name__}: {e}"))
                    raise
            return traced

        setattr(gs, fname, make())


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `one_run`。
# 目的：实现 `one_run` 对应的单一职责，供模块内或外部调用
# 输入：`idx`（int）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `TRACE.clear`、`tempfile.mktemp`、`sqlite3.connect`、`gs.create_tables`、`gcfg.load_config`、`TestBrain`、`GuardianHub`、`rt.install` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def one_run(idx: int):
    TRACE.clear()
    saved = {
        "dispatch": mcp.dispatch, "tools": mcp.TOOLS,
        "brain": mcp.brain, "observer": mcp._guardian_hub,
    }
    tmp = tempfile.mktemp(prefix="guard-diag-", suffix=".db")
    conn = sqlite3.connect(tmp, check_same_thread=False)
    gs.create_tables(conn)
    cfg = gcfg.load_config()
    T = [1000.0]
    brain = TestBrain(conn)
    mcp.brain = brain
    hub = GuardianHub(cfg=cfg, conn=conn, now_fn=lambda: T[0], brain=brain)
    try:
        rt.install(mcp_module=mcp, conn=conn, cfg=cfg, now_fn=lambda: T[0])
        hub = rt.HUB
        calls = {"n": 0}
        orig = hub.observe

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `spy`。
        # 目的：实现 `spy` 对应的单一职责，供模块内或外部调用
        # 输入：额外关键字参数 `**kw`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `orig`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def spy(**kw):
            calls["n"] += 1
            return orig(**kw)

        hub.observe = spy
        ctx_before = gcore._call_id_ctx.get()
        seq_before = hub._seq
        seen_before = list(hub._seen.keys())
        mcp.dispatch("neuro_status", {})
        dbc = gs.count_calls(conn)
        ok = (calls["n"] == 1 and dbc == 1)
        diag = {
            "idx": idx,
            "ctx_before": ctx_before,
            "ctx_after": gcore._call_id_ctx.get(),
            "seq_before": seq_before,
            "seq_after": hub._seq,
            "seen_before": seen_before,
            "seen_after": list(hub._seen.keys()),
            "spy": calls["n"],
            "db": dbc,
            "active": hub.runtime_observer_active,
            "obs_seen_count": hub._observe_seen_count,
            "degraded": hub._observer_degraded,
            "persistence": hub._persistence,
            "trace": list(TRACE),
        }
    finally:
        try:
            rt.uninstall()
        except Exception:
            pass
        mcp.dispatch = saved["dispatch"]
        mcp.TOOLS = saved["tools"]
        mcp.brain = saved["brain"]
        mcp._guardian_hub = saved["observer"]
        rt.HUB = None
        rt.ORIG_DISPATCH = None
        try:
            conn.close()
        except Exception:
            pass
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return ok, diag


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_install_trace`、`len`、`int`、`range`、`one_run`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    _install_trace()
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    fails = 0
    for i in range(n):
        ok, diag = one_run(i)
        if not ok:
            fails += 1
            print(f"FAIL  {diag}")
    print(f"RESULT: {n - fails}/{n} PASS, {fails}/{n} FAIL")


if __name__ == "__main__":
    main()
