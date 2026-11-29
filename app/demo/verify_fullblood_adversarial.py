#!/usr/bin/env python3
"""满血对抗漏洞挖掘（新用例，不复用既有 52+70 条；临时库 + mock HTTP，零污染）。

覆盖：六道防线边界 / 满血真实环境特有（非200、超时、200+畸形body） /
补强模块 install 幂等 / MCP dispatch 七分支。
用法：.venv/bin/python demo/verify_fullblood_adversarial.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：满血对抗漏洞挖掘（新用例，不复用既有 52+70 条；临时库 + mock HTTP，零污染）。 覆盖：六道防线边界 / 满血真实环境特有（非200、超时、200+畸形body） / 补强模块 install 幂等 / MCP dispatch 七分支。 用法：.venv/bin/python demo/verify_fullblood_adversarial.py
# 主要实现逻辑：先加载依赖与符号，定义 8 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `call`。
# 目的：实现 `call` 对应的单一职责，供模块内或外部调用
# 输入：`fn`、可变参数 `*a`、额外关键字参数 `**kw`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `time.time`、`fn`、`round`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def call(fn, *a, **kw):
    t0 = time.time()
    try:
        r = fn(*a, **kw)
        return {"ok": True, "value": r, "ms": round((time.time() - t0) * 1000, 2)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:100]}",
                "ms": round((time.time() - t0) * 1000, 2)}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_gate_and_dedup`。
# 目的：实现 `exp_gate_and_dedup` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `NeuroBrain`、`cases.items`、`call`、`r.get`、`brain2.remember`、`base.lower`、`base.replace`、`variants.items`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_route_correct_fusion`。
# 目的：实现 `exp_route_correct_fusion` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `NeuroBrain`、`call`、`str`、`r.get`、`brain.remember`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_mock_server`。
# 目的：封装内部步骤 `_mock_server`，限制实现细节的可见范围
# 输入：`mode`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `HTTPServer`、`threading.Thread(target=srv.serve_forever, daemon=True).start`、`threading.Thread`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _mock_server(mode):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `H`。
    # 目的：定义 `H` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `self.send_response`、`self.send_header`、`self.end_headers`、`self.wfile.write`、`self._send`、`time.sleep`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class H(BaseHTTPRequestHandler):
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_send`。
        # 目的：封装内部步骤 `_send`，限制实现细节的可见范围
        # 输入：实例自身、`code`、`body`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self.send_response`、`self.send_header`、`self.end_headers`、`self.wfile.write`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _send(self, code, body):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_PUT`。
        # 目的：实现 `do_PUT` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._send`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def do_PUT(self):
            self._send(200, b'{}')

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `do_POST`。
        # 目的：实现 `do_POST` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self._send`、`time.sleep`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：条件分支；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_engine_abnormal`。
# 目的：实现 `exp_engine_abnormal` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `_mock_server`、`Config`、`EngineRouter`、`call`、`r.get`、`srv.shutdown`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_install_idempotent`。
# 目的：实现 `exp_install_idempotent` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `call`、`r1.get`、`r2.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exp_dispatch_branches`。
# 目的：实现 `exp_dispatch_branches` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `NeuroBrain`、`FakeBridge`、`FakeKB`、`args.items`、`call`、`r.get`、`isinstance`、`str` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exp_dispatch_branches():
    from orchestrator import mcp_server
    brain = NeuroBrain()
    mcp_server.brain = brain

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `FakeBridge`。
    # 目的：定义 `FakeBridge` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class FakeBridge:
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `submit`。
        # 目的：提交任务、输出或变更请求
        # 输入：实例自身、`sub`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def submit(self, sub):
            return {"ok": True, "kind": "fake_submit"}

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `get_guidance`。
        # 目的：获取并返回指定对象、配置或派生值
        # 输入：实例自身、`task`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def get_guidance(self, task):
            return {"ok": True, "kind": "fake_guidance", "task": task}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `FakeKB`。
    # 目的：定义 `FakeKB` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class FakeKB:
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `__init__`。
        # 目的：初始化对象依赖、内部状态和运行所需资源
        # 输入：实例自身、`slug`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：状态准备；关键分支和回退以函数体为准。
        # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
        def __init__(self, slug):
            self.slug = slug

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `remember`。
        # 目的：实现 `remember` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身、可变参数 `*a`、额外关键字参数 `**kw`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `exp_gate_and_dedup`、`exp_route_correct_fusion`、`exp_engine_abnormal`、`exp_install_idempotent`、`exp_dispatch_branches`、`print`、`json.dumps`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
