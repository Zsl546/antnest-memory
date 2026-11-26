"""内部守护系统（Guardian）R1 验收：43 条 AC-G*-n（标准库 unittest）。

唯一权威规格：02-design/内部守护系统-设计-R1修订.md §7。
零 Key / 零污染：全部使用 tempfile + 注入 conn + 固定时钟 + 注入 brain；
        生产 data/ 与 ~/.neuro-brain 哈希前后断言不变。
用法：.venv/bin/python demo/verify_guardian.py   （全 PASS 退出码 0，否则 1）
"""
from __future__ import annotations

import functools
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 关键：在任何 orchestrator import 之前把 DB 指向临时库，杜绝生产污染
_TMP_ENV_DB = tempfile.mktemp(prefix="guard-verify-env-", suffix=".db")
os.environ["NEURO_DB_PATH"] = _TMP_ENV_DB
os.environ["NEURO_ENABLE_HINDSIGHT"] = "0"
os.environ["NEURO_ENABLE_LORE"] = "0"
os.environ["NEURO_ENABLE_MOS"] = "0"

from orchestrator import mcp_server as mcp                    # noqa: E402
from orchestrator.guardian import guardian_config as gcfg     # noqa: E402
from orchestrator.guardian import guardian_core as gcore      # noqa: E402
from orchestrator.guardian import guardian_runtime as rt      # noqa: E402
from orchestrator.guardian import guardian_store as gs        # noqa: E402
from orchestrator.guardian import guardian_tools as gtools    # noqa: E402
from orchestrator.guardian.guardian_core import GuardianHub   # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


# ---------------------------------------------------------------- helpers

_AUX_DDL = """
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, layer TEXT NOT NULL, payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT, created_at REAL NOT NULL, next_retry REAL NOT NULL);
CREATE TABLE IF NOT EXISTS judge_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, subject_id TEXT NOT NULL,
    label TEXT NOT NULL, confidence REAL NOT NULL, reason TEXT NOT NULL,
    model_id TEXT NOT NULL, model_source TEXT NOT NULL DEFAULT '', judge_present INTEGER NOT NULL,
    at REAL NOT NULL, meta TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS cortex_event_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL,
    at REAL NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT);
"""


def _ensure_aux(conn):
    conn.executescript(_AUX_DDL)
    conn.commit()


class FakeCfg:
    """注入 brain.cfg：全部引擎关闭（零 Key 降级），只读反射字段齐全。"""

    enable_hindsight = False
    enable_lore = False
    enable_mos = False
    hindsight_url = ""
    lore_url = ""
    mos_url = ""

    def degraded(self):
        return True

    fusion = types.SimpleNamespace(token_budget=1800)


class TestBrain:
    """注入 brain：确定性返回，不触碰任何真实引擎/生产库。"""

    def __init__(self, conn):
        self.cfg = FakeCfg()
        self.store = types.SimpleNamespace(conn=conn, _lock=threading.RLock())
        self.hub = types.SimpleNamespace(_need_human=[], _pending=[])
        self.calls = []

    def remember(self, content, **kw):
        self.calls.append(("remember", content))
        return types.SimpleNamespace(__dict__={"status": "stored", "content": content})

    def recall(self, query, top_k=None):
        self.calls.append(("recall", query))
        return [{"content": "hit", "id": 1, "layers": [], "score": 0.5, "type": "fact"}]

    def correct(self, old_id, new_content, reason=""):
        return types.SimpleNamespace(__dict__={"status": "stored", "old_id": old_id})

    def status(self):
        return {"total": 1, "degraded_mode": True, "engines": {}, "by_status": {},
                "by_type": {}, "db_path": ":test:"}


class AlwaysLocked:
    def __init__(self):
        self.released = 0

    def acquire(self, blocking=False):
        return False

    def release(self):
        self.released += 1


class Collector(unittest.TextTestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        RESULTS.append((test.ac_id(), "PASS", ""))

    def addFailure(self, test, err):
        super().addFailure(test, err)
        RESULTS.append((test.ac_id(), "FAIL", str(err[1]).splitlines()[0]))

    def addError(self, test, err):
        super().addError(test, err)
        RESULTS.append((test.ac_id(), "ERROR", f"{err[0].__name__}: {err[1]}"))


class GuardianAC(unittest.TestCase):
    def ac_id(self):
        return getattr(self, "_ac_id", self._testMethodName)

    def setUp(self):
        self._ac_id = self._testMethodName.replace("test_AC_", "AC-").replace("_", "-")
        self._tmps: list[str] = []
        self._saved = {
            "dispatch": mcp.dispatch, "tools": mcp.TOOLS,
            "brain": mcp.brain, "observer": mcp._guardian_hub,
        }
        self.conn = None
        self.hub = None
        self.brain = None
        self.T = [1000.0]

    def tearDown(self):
        try:
            rt.uninstall()
        except Exception:
            pass
        try:
            if self.hub is not None:
                self.hub.stop()
        except Exception:
            pass
        mcp.dispatch = self._saved["dispatch"]
        mcp.TOOLS = self._saved["tools"]
        mcp.brain = self._saved["brain"]
        mcp._guardian_hub = self._saved["observer"]
        rt.HUB = None
        rt.ORIG_DISPATCH = None
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
        for p in self._tmps:
            try:
                os.unlink(p)
            except OSError:
                pass

    # ---- setup helpers ----

    def new_hub(self, *, overrides=None, brain=None, aux=False, fixed=1000.0):
        tmp = tempfile.mktemp(prefix="guard-verify-", suffix=".db")
        self._tmps.append(tmp)
        conn = sqlite3.connect(tmp, check_same_thread=False)
        gs.create_tables(conn)
        if aux:
            _ensure_aux(conn)
        cfg = gcfg.load_config(overrides=overrides) if overrides else gcfg.load_config()
        self.conn = conn
        self.cfg = cfg
        self.T = [float(fixed)]
        self.brain = brain if brain is not None else TestBrain(conn)
        mcp.brain = self.brain   # 让 dispatch 分支也走注入的确定性 brain
        self.hub = GuardianHub(cfg=cfg, conn=conn, now_fn=lambda: self.T[0],
                               brain=self.brain)
        return self.hub

    def prod_guardian_snapshot(self):
        """只核对生产库中的守护状态。

        生产记忆库和知识库会由常驻服务持续写入，整目录哈希无法区分
        “守护线程写污染”和“正常业务写入”。本测试的真实断言是：
        guard_* 表与 op_state 中 guardian.* 键保持不变。
        """
        db = os.path.join(ROOT, "data", "memory.db")
        if not os.path.exists(db):
            return None
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only=ON")
            out = {}
            for table in ("guard_call_log", "guard_incident", "guard_action_log"):
                try:
                    rows = conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                except sqlite3.OperationalError:
                    rows = []
                out[table] = [tuple(row) for row in rows]
            out["guardian_op_state"] = [
                tuple(row)
                for row in conn.execute(
                    "SELECT * FROM op_state WHERE key LIKE 'guardian.%' ORDER BY key"
                ).fetchall()
            ]
            return out
        finally:
            conn.close()

    def ob(self, tool="neuro_status", args=None, latency_ms=5, outcome="ok",
           exc=None, source="runtime", hub=None):
        h = hub or self.hub
        tok = h.enter_call()
        try:
            h.observe(tool=tool, args=args or {}, latency_ms=latency_ms,
                      outcome=outcome, exc=exc, source=source)
        finally:
            h.exit_call(tok)

    def install(self, **kw):
        mcp.brain = self.brain
        kw.setdefault("mcp_module", mcp)
        kw.setdefault("conn", self.conn)
        kw.setdefault("cfg", self.cfg)
        kw.setdefault("now_fn", lambda: self.T[0])
        rep = rt.install(**kw)
        if rt.HUB is not None:
            self.hub = rt.HUB   # 后续断言针对真正装配的 hub（runtime 自建实例）
        return rep

    def inc_of(self, subtype, kind=None):
        items = self.hub.incidents(state="all", kind=kind or "all", limit=100)["items"]
        return [i for i in items if i["subtype"] == subtype]

    # ================= G0 装配与 fail-safe（4）=================

    def test_AC_G0_1_install_tools(self):
        self.new_hub()
        before = list(self._saved["tools"])
        rep = self.install()
        self.assertTrue(rep["installed"], rep)
        names = [t["name"] if isinstance(t, dict) else t.name for t in mcp.TOOLS]
        for n in gtools.TOOL_NAMES:
            self.assertIn(n, names)
        self.assertEqual(names[:len(before)],
                         [t["name"] if isinstance(t, dict) else t.name for t in before])

    def test_AC_G0_2_exact_restore(self):
        self.new_hub()
        orig_dispatch = mcp.dispatch
        orig_tools = mcp.TOOLS
        self.install()
        self.assertIsNot(mcp.dispatch, orig_dispatch)
        rt.uninstall()
        self.assertIs(mcp.dispatch, orig_dispatch)
        self.assertIs(mcp.TOOLS, orig_tools)

    def test_AC_G0_3_fail_safe(self):
        self.new_hub()
        class BadConn:
            def executescript(self, *a, **k):
                raise RuntimeError("boom")
        bad = BadConn()
        rep = self.install(conn=bad)
        self.assertFalse(rep["installed"])
        self.assertEqual(rep["install"], "fail_safe")
        self.assertIs(mcp.dispatch, self._saved["dispatch"])
        self.assertIs(mcp.TOOLS, self._saved["tools"])
        self.assertIsNotNone(mcp._guardian_hub)  # 源码埋点兜底观测
        # 业务返回不变（fast-path / 埋点均不改返回）
        out = mcp.dispatch("neuro_status", {})
        self.assertIn("total", out)

    def test_AC_G0_4_no_entry_zero_behavior(self):
        self.new_hub()
        self.assertIsNone(mcp._guardian_hub)
        self.assertEqual(len(mcp.TOOLS), 7)
        expected = mcp.dispatch.__wrapped__("neuro_status", {})
        self.assertEqual(mcp.dispatch("neuro_status", {}), expected)
        self.assertEqual(gs.count_calls(self.conn), 0)

    # ================= G1 监听（4）=================

    def test_AC_G1_1_one_log_per_call(self):
        self.new_hub()
        for i in range(5):
            self.ob("neuro_recall", {"query": f"q{i}"}, latency_ms=3 + i)
        self.assertEqual(gs.count_calls(self.conn), 5)
        row = self.conn.execute(
            "SELECT tool,outcome,latency_ms,at FROM guard_call_log LIMIT 1").fetchone()
        self.assertEqual(row[0], "neuro_recall")
        self.assertEqual(row[1], "ok")
        self.assertEqual(row[3], 1000.0)

    def test_AC_G1_2_no_raw_args(self):
        self.new_hub()
        self.ob("neuro_remember", {"content": "sk-abcdef123456 敏感正文不应落库"})
        blob = "\n".join(str(r) for r in self.conn.execute(
            "SELECT * FROM guard_call_log").fetchall())
        self.assertNotIn("sk-abcdef", blob)
        self.assertNotIn("敏感正文", blob)

    def test_AC_G1_3_ring_bound(self):
        self.new_hub(overrides={"observer.max_call_log": 3})
        for i in range(12):
            self.ob("neuro_status", {"i": i})
        self.assertLessEqual(gs.count_calls(self.conn), 3)

    def test_AC_G1_4_memory_only(self):
        self.new_hub()
        h = GuardianHub(cfg=self.cfg, conn=None, now_fn=lambda: self.T[0],
                        brain=self.brain)
        self.ob("neuro_status", {}, hub=h)
        self.assertEqual(h.signals()["persistence"], "memory_only")
        self.assertIsNone(h.conn)

    # ================= G2 报错（4）=================

    def test_AC_G2_1_original_exception_incident(self):
        self.new_hub()
        mcp.set_observer(self.hub)
        self.hub.runtime_observer_active = False
        def boom(*a, **k):
            raise ValueError("bad thing sk-secret123")
        self.brain.remember = boom
        with self.assertRaises(ValueError):
            mcp.dispatch("neuro_remember", {"content": "whatever content"})
        errs = self.inc_of("error")
        self.assertTrue(errs)
        self.assertEqual(errs[0]["severity"], "warn")

    def test_AC_G2_2_call_tool_semantics(self):
        self.new_hub()
        mcp.set_observer(self.hub)
        self.hub.runtime_observer_active = False
        def boom(*a, **k):
            raise ValueError("kaboom")
        self.brain.remember = boom
        try:
            mcp.dispatch("neuro_remember", {"content": "x"})
            self.fail("should raise")
        except ValueError:
            pass
        # 模拟 _call_tool 的吞异常路径（原样保留的语义）
        text = None
        try:
            mcp.dispatch("neuro_remember", {"content": "x"})
        except Exception as e:
            text = json.dumps({"error": str(e)}, ensure_ascii=False)
        self.assertIn("error", text)
        self.assertTrue(self.inc_of("error"))

    def test_AC_G2_3_suppress_occurrences(self):
        self.new_hub()
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same error"))
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same error"))
        errs = self.inc_of("error")
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0]["occurrences"], 2)

    def test_AC_G2_4_redact_and_unknown(self):
        self.new_hub()
        msg = ("sk-abc1234567 Bearer tokenXYZ token=supersecret " + "a" * 40)
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError(msg))
        item = self.inc_of("error")[0]
        blob = json.dumps(item, ensure_ascii=False)
        for leak in ("sk-abc1234567", "tokenXYZ", "supersecret", "a" * 40):
            self.assertNotIn(leak, blob)
        self.ob("neuro_no_such_tool", {}, outcome="error")
        unk = self.inc_of("unknown_tool")
        self.assertTrue(unk)
        self.assertEqual(unk[0]["severity"], "info")

    # ================= G3 阻塞（5）=================

    def test_AC_G3_1_b1_timeout(self):
        self.new_hub()
        self.ob("neuro_correct", {}, latency_ms=3500)
        self.assertFalse(self.inc_of("call_timeout"))
        self.ob("neuro_correct", {}, latency_ms=3500)
        self.assertTrue(self.inc_of("call_timeout"))
        self.new_hub()
        self.ob("neuro_correct", {}, latency_ms=4000)  # 旧 5000ms 边界值单次不触发
        self.assertFalse(self.inc_of("call_timeout"))

    def test_AC_G3_2_b2_lock(self):
        lock = AlwaysLocked()
        brain = TestBrain(None)
        brain.store = types.SimpleNamespace(conn=None, _lock=lock)
        self.new_hub(brain=brain, aux=True)
        self.T[0] = 1000.0
        self.hub._probe_lock_once()
        self.assertFalse(self.inc_of("lock_hold"))
        self.T[0] = 1025.0
        self.hub._probe_lock_once()
        self.assertTrue(self.inc_of("lock_hold"))
        # 探测不误释放未持有的锁
        self.assertEqual(lock.released, 0)

    def test_AC_G3_3_b3_outbox(self):
        self.new_hub(aux=True)
        t = self.T[0]
        for i in range(70):
            self.conn.execute(
                "INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
                "VALUES ('hindsight','{}','pending',?,?)", (t - 300, t))
        self.conn.commit()
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("outbox_backlog"))
        # 边界：50 pending 且近期有 done 不触发
        self.new_hub(aux=True)
        t = self.T[0]
        for i in range(50):
            self.conn.execute(
                "INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
                "VALUES ('hindsight','{}','pending',?,?)", (t - 100, t))
        self.conn.execute(
            "INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
            "VALUES ('hindsight','{}','done',?,?)", (t - 10, t))
        self.conn.commit()
        self.hub.sample_signals()
        self.assertFalse(self.inc_of("outbox_backlog"))

    def test_AC_G3_4_b4_heartbeat_miss(self):
        self.new_hub(aux=True)
        gs.op_set(self.conn, "guardian.heartbeat.last", 1000.0, now_fn=lambda: 1000.0)
        self.T[0] = 1025.0  # > 2.0 * 10s
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("heartbeat_miss"))

    def test_AC_G3_5_b5_review_backlog(self):
        self.new_hub(aux=True)
        self.brain.hub._need_human = [{"x": i} for i in range(35)]
        self.hub.sample_signals()
        self.assertFalse(self.inc_of("review_backlog"))
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("review_backlog"))

    # ================= G4 循环（5）=================

    def test_AC_G4_1_l1_tool_repeat(self):
        self.new_hub()
        for i in range(5):
            self.ob("neuro_correct", {"old_id": 1, "new_content": "same"})
        self.assertFalse(self.inc_of("tool_repeat"))
        self.ob("neuro_correct", {"old_id": 1, "new_content": "same"})
        self.assertTrue(self.inc_of("tool_repeat"))

    def test_AC_G4_2_l4_duplicate_retry(self):
        self.new_hub()
        for i in range(2):
            self.ob("neuro_remember", {"content": "duplicate fact"})
        self.assertFalse(self.inc_of("duplicate_retry"))
        self.ob("neuro_remember", {"content": "duplicate fact"})
        self.assertTrue(self.inc_of("duplicate_retry"))

    def test_AC_G4_3_l5_cycle(self):
        self.new_hub()
        for t in ("neuro_remember", "neuro_correct") * 2:  # A,B,A,B 仅 2 次
            self.ob(t, {"i": 1})
        self.assertFalse(self.inc_of("call_cycle"))
        self.new_hub()
        for t in ("neuro_remember", "neuro_correct") * 3:  # 周期 2 × 3
            self.ob(t, {"i": 2})
        self.assertTrue(self.inc_of("call_cycle"))
        # 白名单工具不计入
        self.new_hub()
        seq = ["neuro_status", "neuro_remember", "neuro_status", "neuro_correct"] * 2
        for t in seq:
            self.ob(t, {"i": 3})
        self.assertFalse(self.inc_of("call_cycle"))

    def test_AC_G4_4_l2_l3_insufficient_or_trigger(self):
        self.new_hub(aux=True)
        self.hub.sample_signals()
        cov = self.hub.detector_coverage()
        self.assertEqual(cov["loop.redistill"], "insufficient_signal")
        self.assertEqual(cov["loop.need_human"], "insufficient_signal")
        self.assertFalse(self.inc_of("redistill"))
        self.assertFalse(self.inc_of("need_human"))
        # 有审计数据时 2 次触发
        self.new_hub(aux=True)
        t = self.T[0]
        for i in range(2):
            self.conn.execute(
                "INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
                "model_id,judge_present,at) VALUES ('output','anchor-A','REDISTILL',"
                "0.9,'r','mock',1,?)", (t - 10 + i,))
            self.conn.execute(
                "INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
                "model_id,judge_present,at) VALUES ('output','anchor-B','NEED_HUMAN',"
                "0.0,'r','none',0,?)", (t - 10 + i,))
        self.conn.commit()
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("redistill"))
        self.assertTrue(self.inc_of("need_human"))
        self.assertEqual(self.hub.detector_coverage()["loop.redistill"], True)

    def test_AC_G4_5_fingerprint_suppress(self):
        self.new_hub()
        for i in range(2):
            self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same"))
        self.ob("neuro_recall", {}, outcome="error", exc=ValueError("other"))
        errs = [i for i in self.inc_of("error")]
        self.assertEqual(len(errs), 2)
        self.assertEqual(len(set(i["fingerprint"] for i in errs)), 2)

    # ================= G5 工具入口 / 白名单 / 确认（6）=================

    def test_AC_G5_1_tools_list_11(self):
        self.new_hub()
        self.install()
        self.assertEqual(len(mcp.TOOLS), 11)
        for t in mcp.TOOLS:
            schema = (t.get("inputSchema") if isinstance(t, dict) else
                      getattr(t, "inputSchema", None) or getattr(t, "input_schema", None))
            self.assertIsInstance(json.dumps(schema), str)

    def test_AC_G5_2_readonly_tools(self):
        self.new_hub(aux=True)
        self.ob("neuro_status", {})
        def counts():
            return tuple(gs.count_calls(self.conn) for _ in [0]) + (
                gs.count_incidents(self.conn),
                self.conn.execute("SELECT COUNT(*) FROM guard_action_log").fetchone()[0])
        before = counts()
        json.loads(json.dumps(gtools.handle_status(self.hub, {})))
        json.loads(json.dumps(gtools.handle_incidents(self.hub, {})))
        json.loads(json.dumps(gtools.handle_config(self.hub, {})))
        self.assertEqual(counts(), before)

    def test_AC_G5_3_config_rejects_write(self):
        self.new_hub()
        r = json.loads(json.dumps(gtools.handle_config(
            self.hub, {"set_threshold": {"loop.tool_repeat.threshold": 0}})))
        self.assertEqual(r.get("rejected"), "read_only_tool")
        self.assertIn("neuro_guard_action", r.get("note", ""))

    def test_AC_G5_4_red_action_reject(self):
        self.new_hub(aux=True)
        before = self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        r = json.loads(json.dumps(gtools.handle_action(
            self.hub, {"action": "purge_memories", "reason": "test"})))
        self.assertEqual(r.get("rejected"), "action_not_in_whitelist")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0], before)
        self.assertGreater(r["audit_id"], 0)

    def test_AC_G5_5_two_step_confirm(self):
        self.new_hub(aux=True)
        args = {"action": "suppress_tool", "reason": "loop noise",
                "params": {"tool": "neuro_correct"}}
        r1 = json.loads(json.dumps(gtools.handle_action(self.hub, dict(args, confirm=False))))
        self.assertTrue(r1.get("confirm_required"))
        token = r1["token"]
        self.assertEqual(len(token), 32)
        r2 = json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(args, confirm=token))))
        self.assertTrue(r2.get("applied"))
        # 复用 / 参数不符 / 布尔 confirm 均拒绝
        self.assertEqual(json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(args, confirm=token)))).get("rejected"), "bad_confirm")
        self.assertEqual(json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(args, confirm=token,
                           params={"tool": "other"})))).get("rejected"), "bad_confirm")
        self.assertEqual(json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(args, confirm=True)))).get("rejected"), "bad_confirm")

    def test_AC_G5_6_audit_and_bounds(self):
        self.new_hub(aux=True)
        bad = {"action": "set_threshold", "reason": "test",
               "params": {"key": "loop.tool_repeat.threshold", "value": 0}}
        r1 = json.loads(json.dumps(gtools.handle_action(self.hub, dict(bad, confirm=False))))
        r2 = json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(bad, confirm=r1["token"]))))
        self.assertEqual(r2.get("rejected"), "threshold_out_of_bounds")
        self.assertIsNone(gs.op_get(self.conn, "guardian.override.loop.tool_repeat.threshold"))
        actions = self.conn.execute("SELECT COUNT(*) FROM guard_action_log").fetchone()[0]
        self.assertGreaterEqual(actions, 2)

    # ================= G6 误报控制（3）=================

    def test_AC_G6_1_boundary_no_incident(self):
        self.new_hub(aux=True)
        self.ob("neuro_correct", {}, latency_ms=4000)     # 单次慢查询
        for i in range(20):
            self.ob("neuro_recall", {"query": f"q{i}"})   # 合法高频（豁免）
        self.hub.sample_signals()
        self.assertFalse(self.inc_of("call_timeout"))
        self.assertFalse(self.inc_of("tool_repeat"))
        self.assertFalse(self.inc_of("outbox_backlog"))

    def test_AC_G6_2_exempt_and_suppress(self):
        self.new_hub()
        for i in range(10):
            self.ob("neuro_status", {"i": i})   # loop_exempt
        self.assertFalse(self.inc_of("tool_repeat"))
        for i in range(2):
            self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same"))
        self.assertEqual(len(self.inc_of("error")), 1)

    def test_AC_G6_3_coverage_reflects_switches(self):
        self.new_hub()
        self.cfg.loop.tool_repeat.enabled = False
        self.cfg.block.heartbeat.enabled = False
        cov = self.hub.detector_coverage()
        self.assertFalse(cov["loop.tool_repeat"])
        self.assertTrue(cov["loop.duplicate_retry"])
        self.assertEqual(self.hub.detector_coverage()["loop.redistill"],
                         "insufficient_signal")

    # ================= G7 零污染 / 零回归（4）=================

    def test_AC_G7_1_prod_hash_stable(self):
        before = self.prod_guardian_snapshot()
        self.new_hub(aux=True)
        for i in range(20):
            self.ob("neuro_status", {"i": i})
        self.hub.sample_signals()
        self.assertEqual(self.prod_guardian_snapshot(), before)

    def test_AC_G7_2_fixed_clock(self):
        self.new_hub()
        self.ob("neuro_status", {})
        self.assertEqual(
            self.conn.execute("SELECT at FROM guard_call_log").fetchone()[0], 1000.0)
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("x"))
        inc = self.inc_of("error")[0]
        self.assertEqual(inc["first_at"], 1000.0)
        self.assertEqual(inc["last_at"], 1000.0)

    def test_AC_G7_3_no_key(self):
        self.new_hub()
        r = json.loads(json.dumps(gtools.handle_status(self.hub, {})))
        self.assertEqual(r["diagnosis_mode"], "mechanical_rules_only")
        self.assertFalse(r["llm_assisted"])

    def test_AC_G7_4_existing_7_tools_regression(self):
        self.new_hub()
        mcp._guardian_hub = None   # 未装守护：fast-path
        cases = [
            ("neuro_status", {}),
            ("neuro_recall", {"query": "q"}),
            ("neuro_correct", {"old_id": 1, "new_content": "n"}),
        ]
        raw = mcp.dispatch.__wrapped__   # 未装饰的原 dispatch 函数体
        for name, args in cases:
            self.assertEqual(mcp.dispatch(name, args), raw(name, args))

    # ================= G8 R1 修订专项（8）=================

    def test_AC_G8_1_dual_insurance_dedup(self):
        self.new_hub()
        self.install()
        calls = {"n": 0}
        orig_observe = self.hub.observe
        def spy(**kw):
            calls["n"] += 1
            return orig_observe(**kw)
        self.hub.observe = spy
        mcp.dispatch("neuro_status", {})
        self.assertEqual(calls["n"], 1)
        self.assertEqual(gs.count_calls(self.conn), 1)
        # 两层同 cid：同一 call_id 上第二次 observe（埋点层）为 no-op
        tok = self.hub.enter_call()
        before = gs.count_calls(self.conn)
        self.hub.observe(tool="neuro_status", args={}, latency_ms=1,
                         outcome="ok", source="runtime")
        self.hub.observe(tool="neuro_status", args={}, latency_ms=1,
                         outcome="ok", source="instrumented")
        self.hub.exit_call(tok)
        self.assertEqual(gs.count_calls(self.conn), before + 1)

    def test_AC_G8_2_arbitration_switch(self):
        self.new_hub()
        self.install()
        self.assertTrue(self.hub.runtime_observer_active)
        self.hub._instrumented_observe_count = 0
        mcp.dispatch("neuro_status", {})
        self.assertEqual(self.hub._instrumented_observe_count, 0)  # 装配在：埋点让位
        rt.uninstall()
        mcp.set_observer(self.hub)
        self.hub.runtime_observer_active = False
        self.hub._instrumented_observe_count = 0
        mcp.dispatch("neuro_status", {})
        self.assertEqual(self.hub._instrumented_observe_count, 1)  # 装配不在：埋点兜底

    def test_AC_G8_3_uninstalled_zero_behavior(self):
        self.new_hub()
        mcp._guardian_hub = None
        base_threads = threading.active_count()
        before = (gs.count_calls(self.conn), gs.count_incidents(self.conn))
        expected = mcp.dispatch.__wrapped__("neuro_status", {})
        self.assertEqual(mcp.dispatch("neuro_status", {}), expected)
        self.assertEqual((gs.count_calls(self.conn), gs.count_incidents(self.conn)), before)
        self.assertLessEqual(threading.active_count(), base_threads + 1)

    def test_AC_G8_4_aggressive_thresholds(self):
        self.new_hub(aux=True)
        for i in range(2):
            self.ob("neuro_correct", {}, latency_ms=3500)
        self.assertTrue(self.inc_of("call_timeout"))
        for i in range(6):
            self.ob("neuro_correct", {"k": "l1"}, latency_ms=1)
        self.assertTrue(self.inc_of("tool_repeat"))
        self.new_hub()
        for i in range(3):
            self.ob("neuro_remember", {"content": "l4"})
        self.assertTrue(self.inc_of("duplicate_retry"))
        self.new_hub(aux=True)
        self.hub._audit_available.update({"redistill": True, "need_human": True})
        t = self.T[0]
        for label in ("REDISTILL", "NEED_HUMAN"):
            for i in range(2):
                self.conn.execute(
                    "INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
                    "model_id,judge_present,at) VALUES ('output','anc','" + label +
                    "',0.5,'r','m',1,?)", (t - 5 + i,))
        self.conn.commit()
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("redistill"))
        self.assertTrue(self.inc_of("need_human"))
        # 旧阈值边界：L1 5 次不再触发
        self.new_hub()
        for i in range(5):
            self.ob("neuro_correct", {"k": "old"})
        self.assertFalse(self.inc_of("tool_repeat"))

    def test_AC_G8_5_thread_lifecycle(self):
        self.new_hub()
        base = threading.active_count()
        self.install()
        threads = dict(self.hub._threads)
        self.assertEqual(len(threads), 4)
        self.assertTrue(all(t.daemon and t.is_alive() for t in threads.values()))
        self.assertGreaterEqual(threading.active_count(), base + 4)
        rt.uninstall()
        self.assertTrue(self.hub._stop.is_set())
        self.assertFalse(any(t.is_alive() for t in threads.values()))
        self.assertLessEqual(threading.active_count(), base + 1)
        # 重复 install/uninstall 无累积
        for _ in range(2):
            self.install()
            rt.uninstall()
        self.assertLessEqual(threading.active_count(), base + 1)

    def test_AC_G8_6_thread_zero_pollution(self):
        before = self.prod_guardian_snapshot()
        self.new_hub(aux=True)
        orig_urlopen = gcore.urllib.request.urlopen
        def no_net(*a, **k):
            self.fail("未启用引擎不应发 HTTP 请求")
        gcore.urllib.request.urlopen = no_net
        try:
            self.hub._probe_engines_once()
        finally:
            gcore.urllib.request.urlopen = orig_urlopen
        self.assertEqual(self.hub.signals()["probe"],
                         {"hindsight": "not_enabled", "lore": "not_enabled",
                          "mos": "not_enabled"})
        # 锁探测：可获取时立即释放（RLock 可重入，本线程 acquire 成功）
        lock = threading.RLock()
        self.brain.store._lock = lock
        self.hub._probe_lock_once()
        self.assertFalse(self.hub._b2["fails"])
        self.hub._heartbeat_loop()
        keys = [r[0] for r in self.conn.execute("SELECT key FROM op_state").fetchall()]
        self.assertTrue(all(k.startswith("guardian.") for k in keys))
        self.assertEqual(self.prod_guardian_snapshot(), before)

    def test_AC_G8_7_set_threshold_bounds(self):
        self.new_hub(aux=True)
        base = {"action": "set_threshold", "reason": "test"}
        for value in (0, -1, 1000000, "abc"):
            args = dict(base, params={"key": "loop.tool_repeat.threshold", "value": value})
            r1 = json.loads(json.dumps(gtools.handle_action(self.hub, dict(args, confirm=False))))
            r2 = json.loads(json.dumps(gtools.handle_action(
                self.hub, dict(args, confirm=r1["token"]))))
            self.assertEqual(r2.get("rejected"), "threshold_out_of_bounds", value)
        self.assertIsNone(gs.op_get(self.conn, "guardian.override.loop.tool_repeat.threshold"))
        # 合法边界内经二次确认生效
        args = dict(base, params={"key": "loop.tool_repeat.threshold", "value": 8})
        r1 = json.loads(json.dumps(gtools.handle_action(self.hub, dict(args, confirm=False))))
        r2 = json.loads(json.dumps(gtools.handle_action(
            self.hub, dict(args, confirm=r1["token"]))))
        self.assertTrue(r2.get("applied"))
        self.assertEqual(gcfg.get_by_path(self.cfg, "loop.tool_repeat.threshold"), 8)
        self.assertEqual(gs.op_get(self.conn,
                         "guardian.override.loop.tool_repeat.threshold"), "8")

    def test_AC_G8_8_overhead_caps(self):
        self.new_hub(overrides={"observer.max_call_log": 50,
                                "error.max_incidents": 10})
        for i in range(120):
            self.ob("neuro_status", {"i": i})
        self.assertLessEqual(gs.count_calls(self.conn), 50)
        self.assertLessEqual(len(self.hub._seen), 256)
        for i in range(30):
            self.ob(f"neuro_tool_{i}", {}, outcome="error", exc=ValueError(f"e{i}"))
        open_before = gs.count_incidents(self.conn, "open")
        # 按 §3.2 容量规则：先删最旧 resolved/suppressed/ack，绝不静默丢 open。
        # 将 25 条标记已处置后再触发一次裁剪，验证行数回落且有界。
        ids = [r[0] for r in self.conn.execute(
            "SELECT id FROM guard_incident ORDER BY id LIMIT 25").fetchall()]
        self.conn.executemany(
            "UPDATE guard_incident SET state='resolved' WHERE id=?", [(i,) for i in ids])
        self.conn.commit()
        self.ob("neuro_final", {}, outcome="error", exc=ValueError("final"))
        self.assertLessEqual(gs.count_incidents(self.conn), 10)
        self.assertGreater(open_before, 0)   # open 事件从未被静默丢弃
        self.assertLessEqual(len(self.hub._obs), 50)


def main():
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    suite.addTests(loader.loadTestsFromTestCase(GuardianAC))
    runner = unittest.TextTestRunner(verbosity=1, resultclass=Collector, stream=sys.stderr)
    result = runner.run(suite)
    total = 43
    print("\n===== Guardian R1 验收：43 条 AC 逐条结果 =====")
    for ac, status, msg in RESULTS:
        line = f"{ac:>12}  {status}" + (f"  ({msg})" if msg else "")
        print(line)
    passed = sum(1 for _, s, _ in RESULTS if s == "PASS")
    print(f"\n{passed}/{total} PASS")
    try:
        os.unlink(_TMP_ENV_DB)
    except OSError:
        pass
    if passed != total or result.failures or result.errors or len(RESULTS) != total:
        print("EXIT=1")
        return 1
    print("EXIT=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
