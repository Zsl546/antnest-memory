"""G8-1 漏观测竞态诊断脚本（临时诊断用，不改变任何验收断言）。

反复执行 G8-1 的核心逻辑，在失败瞬间打印 ContextVar / _seq / _seen /
spy 计数 / db 计数 / 仲裁标志，用于定位真实根因。
用法：.venv/bin/python demo/diagnose_guardian_race.py [N]   (N 默认 50)
"""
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


def _install_trace():
    """给所有 gstore 写函数打桩，捕获被 fail-safe 吞掉的 SQLite 异常。"""
    for fname in ("log_call", "prune_calls", "upsert_incident", "op_set",
                  "set_incident_severity"):
        orig = getattr(gs, fname)

        def make(orig=orig, fname=fname):
            def traced(*a, **kw):
                try:
                    return orig(*a, **kw)
                except Exception as e:
                    TRACE.append((fname, f"{type(e).__name__}: {e}"))
                    raise
            return traced

        setattr(gs, fname, make())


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
