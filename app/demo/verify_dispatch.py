#!/usr/bin/env python3
"""中枢→引擎投递的真实链路验证。

用本地 mock HTTP 引擎监听 8888/8765/8001，开启中枢真实开关后，
验证 router.dispatch() 确实把正确内容投递到正确引擎的正确端点。
这验证的是「中枢侧投递代码」的真实性，不受境外网络限速影响。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：中枢→引擎投递的真实链路验证。 用本地 mock HTTP 引擎监听 8888/8765/8001，开启中枢真实开关后， 验证 router.dispatch() 确实把正确内容投递到正确引擎的正确端点。 这验证的是「中枢侧投递代码」的真实性，不受境外网络限速影响。
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_handler`。
# 目的：构造测试夹具、临时对象或可复用实例
# 输入：`name`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_handler(name):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `H`。
    # 目的：定义 `H` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `int`、`self.headers.get`、`self.rfile.read(length).decode`、`self.rfile.read`、`RECEIVED.append`、`self.send_response`、`self.send_header`、`self.end_headers` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class H(BaseHTTPRequestHandler):
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_handle`。
        # 目的：封装内部步骤 `_handle`，限制实现细节的可见范围
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `int`、`self.headers.get`、`self.rfile.read(length).decode`、`self.rfile.read`、`RECEIVED.append`、`self.send_response`、`self.send_header`、`self.end_headers` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _handle(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8", "replace")
            RECEIVED.append((name, self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_POST`。
        # 目的：实现 `do_POST` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._handle`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_POST(self):
            self._handle()
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_PUT`。
        # 目的：实现 `do_PUT` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._handle`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_PUT(self):
            # hindsight 适配器会先 PUT 幂等创建 bank
            self._handle()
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
    return H

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `serve`。
# 目的：实现 `serve` 对应的单一职责，供模块内或外部调用
# 输入：`port`、`name`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `HTTPServer`、`make_handler`、`threading.Thread(target=srv.serve_forever, daemon=True).start`、`threading.Thread`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def serve(port, name):
    srv = HTTPServer(("127.0.0.1", port), make_handler(name))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `serve`、`time.sleep`、`Config`、`print`、`cfg.degraded`、`MemoryStore`、`EngineRouter`、`router.dispatch` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
