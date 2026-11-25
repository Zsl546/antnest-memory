"""本地 mock 验证 LlmJudge 协议与降级链（不是真实 DeepSeek 调用，无 Key 未测真网）。

用 http.server 模拟 OpenAI 兼容 chat completions 端点，断言：
  ① 请求体 system=stable_prefix（两次调用字节相同）/ user=variable_tail（片段变化）
  ② 正确解析 mock 返回 "REJECT|0.8"
  ③ 低置信度 / 超时 / HTTP 错误 / 坏 JSON → NEED_HUMAN|0.0，不崩溃
  ④ 无 DEEPSEEK_API_KEY 构造 LlmJudge 抛明确错误；none 选择 → HumanJudge
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from orchestrator import judge as judge_mod  # noqa: E402
from orchestrator.judge_llm import HumanJudge, LlmJudge, make_judge  # noqa: E402


class _MockChatHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            self.server.calls.append(body)
            spec = self.server.next_response
            if spec.get("_delay"):
                time.sleep(spec["_delay"])
            status = int(spec.get("_status", 200))
            if status != 200:
                data = b'{"error":"mock failure"}'
            elif "_raw" in spec:
                data = str(spec["_raw"]).encode("utf-8")
            else:
                data = json.dumps(spec["_body"], ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception:
            pass  # 客户端超时断开时静默，避免 mock 服务端污染断言输出

    def log_message(self, *args):
        pass


def _verdict_body(content: str) -> dict:
    return {"_body": {"choices": [{"message": {"content": content}}]}}


def _start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockChatHandler)
    srv.daemon_threads = True
    srv.calls = []
    srv.next_response = _verdict_body("PASS|0.9")
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, th


def _no_proxy_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def run() -> dict:
    checks: list[dict] = []

    def check(name: str, ok: bool, evidence: str) -> None:
        checks.append({"name": name, "pass": bool(ok), "evidence": evidence})

    srv, th = _start_server()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        judge = LlmJudge(api_key="mock-key-not-real", base_url=base,
                         timeout=1.0, opener=_no_proxy_opener())
        prefix_a, tail_a = judge_mod.build_prompt(judge_mod.RELEVANCE_CRITERIA, "片段甲：向量检索")
        prefix_b, tail_b = judge_mod.build_prompt(judge_mod.RELEVANCE_CRITERIA, "片段乙：生命周期")

        # ① 前缀字节级稳定 + 请求体分区
        srv.next_response = _verdict_body("PASS|0.9")
        r1 = judge(prefix_a, tail_a)
        r2 = judge(prefix_b, tail_b)
        c1, c2 = srv.calls[0], srv.calls[1]
        check("prefix_byte_stable", prefix_a == prefix_b,
              f"build_prompt 两次前缀相同={prefix_a == prefix_b}, len={len(prefix_a.encode('utf-8'))}")
        check("request_system_is_prefix", c1["messages"][0] == {"role": "system", "content": prefix_a},
              f"system 消息字节级等于 stable_prefix={c1['messages'][0]['content'] == prefix_a}")
        check("request_user_is_tail", c1["messages"][1] == {"role": "user", "content": tail_a},
              f"user 消息等于 variable_tail={c1['messages'][1]['content'] == tail_a}")
        check("prefix_sent_verbatim_twice",
              c1["messages"][0]["content"] == c2["messages"][0]["content"]
              and c2["messages"][1]["content"] == tail_b,
              "两次调用 system 前缀逐字节相同，只有 user 尾部变化（缓存友好）")
        check("request_model_and_tokens", c1.get("model") == "deepseek-flash" and c1.get("stream") is False,
              f"model={c1.get('model')}, stream={c1.get('stream')}")

        # ② 解析 REJECT|0.8（经 judge.py 契约解析）
        srv.next_response = _verdict_body("REJECT|0.8")
        raw = judge(prefix_a, tail_a)
        v = judge_mod._parse_verdict(raw)
        check("parse_reject_0_8", raw == "REJECT|0.8" and v.label == "REJECT"
              and abs(v.confidence - 0.8) < 1e-9,
              f"judge 返回={raw!r}, Verdict={v.label}/{v.confidence}")

        # ③ 降级链：低置信度 / 超时 / HTTP 500 / 坏 JSON
        srv.next_response = _verdict_body("PASS|0.3")
        raw = judge(prefix_a, tail_a)
        check("low_confidence_fallback", raw == "NEED_HUMAN|0.0" and "低置信度" in (judge.last_error or ""),
              f"返回={raw}, last_error={judge.last_error}")

        srv.next_response = dict(_verdict_body("PASS|0.9"), _delay=0.6)
        slow = LlmJudge(api_key="mock-key-not-real", base_url=base,
                        timeout=0.1, opener=_no_proxy_opener())
        raw = slow(prefix_a, tail_a)
        check("timeout_fallback", raw == "NEED_HUMAN|0.0" and "timeout" in (slow.last_error or "").lower(),
              f"返回={raw}, last_error={slow.last_error}")

        srv.next_response = {"_status": 500}
        raw = judge(prefix_a, tail_a)
        check("http_error_fallback", raw == "NEED_HUMAN|0.0" and "HTTPError" in (judge.last_error or ""),
              f"返回={raw}, last_error={judge.last_error}")

        srv.next_response = {"_raw": "not-a-json"}
        raw = judge(prefix_a, tail_a)
        check("bad_json_fallback", raw == "NEED_HUMAN|0.0",
              f"返回={raw}, last_error={judge.last_error}")

        # ④ 无 Key 明确失败 + HumanJudge / make_judge
        saved = os.environ.pop("DEEPSEEK_API_KEY", None)
        try:
            raised = False
            msg = ""
            try:
                LlmJudge()
            except ValueError as e:
                raised, msg = True, str(e)
            check("no_key_raises_valueerror", raised and "DEEPSEEK_API_KEY" in msg,
                  f"抛错={raised}, msg={msg[:90]}")
            with warnings.catch_warnings(record=True) as ws:
                warnings.simplefilter("always")
                made = make_judge({"judge": "llm"})
            check("make_judge_no_key_degrades",
                  isinstance(made, HumanJudge) and any("降级 HumanJudge" in str(w.message) for w in ws),
                  f"类型={type(made).__name__}, warnings={len(ws)}")
        finally:
            if saved is not None:
                os.environ["DEEPSEEK_API_KEY"] = saved

        check("human_judge_default", HumanJudge()(prefix_a, tail_a) == "NEED_HUMAN|0.0"
              and isinstance(make_judge({"judge": "none"}), HumanJudge),
              "HumanJudge 与 judge=none 均返回 NEED_HUMAN|0.0")
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)

    return {"checks": checks, "passed": sum(1 for c in checks if c["pass"]),
            "total": len(checks),
            "boundary": "mock 端点验证；真实 DeepSeek 未测（本环境无 DEEPSEEK_API_KEY）"}


if __name__ == "__main__":
    rep = run()
    for c in rep["checks"]:
        print(("PASS " if c["pass"] else "FAIL ") + c["name"] + " | " + c["evidence"])
    print(f"\n判定器 mock 验证：{rep['passed']}/{rep['total']} PASS")
    print("边界：" + rep["boundary"])
    sys.exit(0 if rep["passed"] == rep["total"] else 1)
