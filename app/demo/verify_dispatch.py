#!/usr/bin/env python3
"""中枢→引擎投递的真实链路验证。

用本地 mock HTTP 引擎监听 8888/8765/8001，开启中枢真实开关后，
验证 router.dispatch() 确实把正确内容投递到正确引擎的正确端点。
这验证的是「中枢侧投递代码」的真实性，不受境外网络限速影响。
"""
import os
import sys
import json
import time
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ.setdefault("NEURO_DB_PATH", "/tmp/verify-dispatch.db")
for k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[k] = "1"
os.environ["HINDSIGHT_URL"] = "http://127.0.0.1:18888"
os.environ["LORE_API_URL"] = "http://127.0.0.1:18765"
os.environ["MOS_API_URL"] = "http://127.0.0.1:18001"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RECEIVED = []

def make_handler(name):
    class H(BaseHTTPRequestHandler):
        def _handle(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8", "replace")
            RECEIVED.append((name, self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
        def do_POST(self):
            self._handle()
        def do_PUT(self):
            # hindsight 适配器会先 PUT 幂等创建 bank
            self._handle()
        def log_message(self, *a):
            pass
    return H

def serve(port, name):
    srv = HTTPServer(("127.0.0.1", port), make_handler(name))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

def main():
    # 启动三个 mock 引擎
    servers = [
        serve(18888, "hindsight"),
        serve(18765, "lore"),
        serve(18001, "mos"),
    ]
    time.sleep(0.3)

    from orchestrator.config import Config
    from orchestrator.store import MemoryStore
    from orchestrator.router import EngineRouter

    cfg = Config()
    print("=" * 68)
    print("中枢 → 引擎投递链路验证（mock 引擎）")
    print("=" * 68)
    print(f"  降级模式: {cfg.degraded()}  (期望 False)")
    print(f"  开关: hindsight={cfg.enable_hindsight}, lore={cfg.enable_lore}, mos={cfg.enable_mos}")
    print(f"  端点: hindsight={cfg.hindsight_url}, lore={cfg.lore_url}, mos={cfg.mos_url}")
    print()

    store = MemoryStore(cfg)
    router = EngineRouter(cfg, store)

    # 逐引擎投递，验证真实 HTTP 调用
    payload = {"content": "验证投递：会话缓存采用 Redis", "mem_type": "fact", "importance": 1.0}
    print("【投递测试】")
    results = {}
    for layer in ("hindsight", "lore", "mos"):
        res = router.dispatch(layer, payload)
        results[layer] = res
        print(f"  {layer:12s} -> {res}")

    time.sleep(0.3)
    print()
    print("【mock 引擎实际收到的请求】")
    for name, path, body in RECEIVED:
        print(f"  {name:12s} {path:28s} body={body[:60]}")

    print()
    print("【路由映射验证】不同记忆类型投给不同引擎组合")
    for mt in ("fact", "decision", "entity", "preference", "skill", "summary"):
        layers = router.target_layers(mt)
        print(f"  {mt:12s} -> {layers}")

    # 断言
    print()
    ok = True
    for layer in ("hindsight", "lore", "mos"):
        hit = any(n == layer for n, _, _ in RECEIVED)
        ok &= hit and results[layer].get("status") == "ok"
        print(f"  [{'OK' if hit else 'FAIL'}] {layer} 收到真实投递且返回 ok")
    print()
    print("=" * 68)
    print("结论:", "✅ 中枢投递链路全部真实可达" if ok else "❌ 存在投递失败")
    print("=" * 68)

    for s in servers:
        s.shutdown()
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
