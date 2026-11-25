#!/usr/bin/env python3
"""满血对抗漏洞挖掘（新用例，不复用既有 52+70 条；临时库 + mock HTTP，零污染）。

覆盖：六道防线边界 / 满血真实环境特有（非200、超时、200+畸形body） /
补强模块 install 幂等 / MCP dispatch 七分支。
用法：.venv/bin/python demo/verify_fullblood_adversarial.py
"""
import os
import sys
import json
import time
import threading
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TD = tempfile.mkdtemp(prefix="neuro-fullblood-adv-")
os.environ["NEURO_DB_PATH"] = os.path.join(TD, "adv.db")
for k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[k] = "0"

from orchestrator.brain import NeuroBrain
from orchestrator.config import Config
from orchestrator.router import EngineRouter
from orchestrator.dedup import Deduper
from orchestrator.gate import QualityGate

out = {}


def call(fn, *a, **kw):
    t0 = time.time()
    try:
        r = fn(*a, **kw)
        return {"ok": True, "value": r, "ms": round((time.time() - t0) * 1000, 2)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:100]}",
                "ms": round((time.time() - t0) * 1000, 2)}


def exp_gate_and_dedup():
    brain = NeuroBrain()
    cases = {
        "empty": "", "spaces": "     ", "noise": "嗯",
        "special": "!@#$%^&*()[]{}<>|\\/", "control": "\x00\x01\x02\x7f",
        "verylong_100k": "A" * 100000, "repeat_char_5k": "好" * 5000,
    }
    gate = {}
    for name, text in cases.items():
        r = call(brain.remember, text)
        gate[name] = {"ok": r["ok"], "status": (r.get("value").status if r["ok"] else r["error"]),
                      "ms": r["ms"]}
    out["gate_boundary"] = gate

    base = "团队决定采用 PostgreSQL 作为主数据库并启用 JSONB 字段"
    brain2 = NeuroBrain()
    brain2.remember(base)
    variants = {
        "identical": base,
        "upper_ascii": base.lower(),
        "pad_spaces": "   " + base + "   ",
        "punct_change": base.replace("并", "，并"),
        "synonym": "团队决定将 PostgreSQL 作为主库并开启 JSONB 字段",
        "truncate": base[:20],
        "append_noise": base + " 另外今天天气不错",
    }
    dedup = {}
    for name, text in variants.items():
        r = call(brain2.remember, text)
        dedup[name] = {"ok": r["ok"], "status": (r.get("value").status if r["ok"] else r["error"])}
    out["dedup_perturbation"] = dedup


def exp_route_correct_fusion():
    brain = NeuroBrain()
    route = {}
    for mt in ("unknown_type", "", None, "__proto__", "../../etc/passwd"):
        r = call(brain.remember, "路由边界测试：采用新缓存方案提升性能", mem_type=mt)
        route[str(mt)] = {"ok": r["ok"],
                          "layers": (r.get("value").layers if r["ok"] else r["error"])}
    out["route_boundary"] = route

    correct = {}
    for oid, newc in ((999999, "修正一个不存在的记忆"), (1, ""), (1, "   ")):
        r = call(brain.correct, oid, newc, "对抗用例")
        correct[f"id={oid},new={newc[:6]!r}"] = {"ok": r["ok"],
                                                 "status": (r.get("value").status if r["ok"] else r["error"])}
    out["correct_boundary"] = correct

    brain.remember("融合边界测试：团队采用 PostgreSQL 作为主数据库并启用 JSONB")
    fusion = {}
    for k in (0, -1, 1, 10 ** 6):
        r = call(brain.recall, "融合边界", k)
        fusion[str(k)] = {"ok": r["ok"], "n": (len(r["value"]) if r["ok"] else r["error"])}
    out["fusion_boundary"] = fusion


def _mock_server(mode):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_PUT(self):
            self._send(200, b'{}')

        def do_POST(self):
            if mode == "500":
                self._send(500, b'{"error":"internal"}')
            elif mode == "garbage":
                self._send(200, b'<html>not json</html>')
            elif mode == "errorbody":
                self._send(200, b'{"error":"rejected_by_engine","code":422}')
            elif mode == "timeout":
                time.sleep(3)
                self._send(200, b'{}')
            else:
                self._send(200, b'{"ok":true}')

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def exp_engine_abnormal():
    res = {}
    for mode in ("500", "garbage", "errorbody", "timeout"):
        srv, url = _mock_server(mode)
        cfg = Config()
        cfg.enable_hindsight = True
        cfg.enable_lore = False
        cfg.enable_mos = False
        cfg.hindsight_url = url
        router = EngineRouter(cfg, None)
        r = call(router.dispatch, "hindsight", {"content": "异常响应对抗", "mem_type": "fact"})
        res[mode] = {"url": url, "ok": r["ok"], "result": (r.get("value") if r["ok"] else r["error"]),
                     "ms": r["ms"]}
        srv.shutdown()
    out["engine_abnormal"] = res


def exp_install_idempotent():
    from orchestrator.hardening import hardened_runtime as rt
    from orchestrator import mcp_server
    before_brain = mcp_server.brain
    before_bridge = mcp_server.bridge
    r1 = call(rt.install, mcp_module=mcp_server)
    r2 = call(rt.install, mcp_module=mcp_server)
    out["install_idempotent"] = {
        "report1": r1.get("value") if r1["ok"] else r1["error"],
        "report2": r2.get("value") if r2["ok"] else r2["error"],
        "brain_unchanged": mcp_server.brain is before_brain,
        "bridge_unchanged": mcp_server.bridge is before_bridge,
    }


def exp_dispatch_branches():
    from orchestrator import mcp_server
    brain = NeuroBrain()
    mcp_server.brain = brain

    class FakeBridge:
        def submit(self, sub):
            return {"ok": True, "kind": "fake_submit"}

        def get_guidance(self, task):
            return {"ok": True, "kind": "fake_guidance", "task": task}

    class FakeKB:
        def __init__(self, slug):
            self.slug = slug

        def remember(self, *a, **kw):
            return None

    mcp_server.bridge = FakeBridge()
    mcp_server._kb_factory = lambda slug: FakeKB(slug)
    args = {
        "neuro_remember": {"content": "dispatch 七分支验证：采用 Redis 作为缓存"},
        "neuro_recall": {"query": "缓存", "top_k": 5},
        "neuro_correct": {"old_id": 1, "new_content": "dispatch 修正内容"},
        "neuro_status": {},
        "neuro_submit_output": {"content": "输出正文", "mem_type": "process_log"},
        "neuro_get_guidance": {"task": "验证"},
        "neuro_ingest": {"items": ["事实一：采用 Redis 缓存", "事实二：使用 PostgreSQL"]},
    }
    branches = {}
    for name, a in args.items():
        r = call(mcp_server.dispatch, name, a)
        val = r.get("value") if r["ok"] else r["error"]
        branches[name] = {"ok": r["ok"], "unknown": (isinstance(val, str) and "unknown tool" in val),
                          "preview": str(val)[:160]}
    r_unknown = call(mcp_server.dispatch, "neuro_not_exist", {})
    branches["unknown_tool_fallback"] = {"preview": str(r_unknown.get("value"))[:80]}
    out["dispatch_branches"] = branches


def main():
    exp_gate_and_dedup()
    exp_route_correct_fusion()
    exp_engine_abnormal()
    exp_install_idempotent()
    exp_dispatch_branches()
    print(json.dumps({"temp_dir": TD, "results": out}, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
