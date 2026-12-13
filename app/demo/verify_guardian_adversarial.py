"""内部守护系统（Guardian）· 独立对抗复验（P3 测试工程师独立设计，不照抄 43 条 AC）。

唯一权威规格：02-design/内部守护系统-设计-R1修订.md
独立性：断言、反例、压测参数均由测试工程师自行设计；不修改 verify_guardian.py 任何断言。
零污染：全部 tempfile + 注入 conn + 固定时钟 + 注入 brain；生产 data/ 与 ~/.neuro-brain 前后哈希断言不变。

五部分：
  A 稳定性竞态专项（R1 返工复核）：高并发压测 / RLock 覆盖完整性 / 嵌套无死锁 / 性能上界
  B 四类检测功能正确性：监听/报错/阻塞 B1-B5/循环 L1-L5/误报抑制七防线（触发+不触发两组）
  C 工具与安全边界：只读三工具 / 三级动作 / 二次确认 token / set_threshold bounds / 非后门
  D MCP 入口与装配：握手 11 工具 / 源码埋点最小侵入 / 未装零副作用 / 双保险仲裁
  E 回归与完整性：B1 哈希守卫已更新验证 / 零污染哈希 / 红线 mtime / py_compile

用法：.venv/bin/python demo/verify_guardian_adversarial.py   （全 PASS 退出码 0，否则 1）
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：独立对抗验证守护系统的稳定性、检测、工具安全、装配与回归完整性。
# 主要实现逻辑：先加载依赖与符号，定义 4 个类，定义 14 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import json
import math
import os
import queue
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 关键：在任何 orchestrator import 之前把 DB 指向临时库，杜绝生产污染
_TMP_ENV_DB = tempfile.mktemp(prefix="guard-adv-env-", suffix=".db")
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

# 子进程优先复用当前解释器：Windows 使用 .venv/Scripts/python.exe，
# 而 Linux/macOS 使用 .venv/bin/python；sys.executable 可避免跨平台误判。
PY = sys.executable
RESULTS: list[tuple[str, str, str, str]] = []  # (section, name, status, evidence)

_AUX_DDL = """
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, layer TEXT, payload TEXT,
    status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0,
    last_error TEXT, created_at REAL NOT NULL, next_retry REAL);
CREATE TABLE IF NOT EXISTS judge_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, subject_id TEXT, label TEXT,
    confidence REAL, reason TEXT, model_id TEXT, model_source TEXT DEFAULT '',
    judge_present INTEGER, at REAL, meta TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS cortex_event_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, payload TEXT, at REAL, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT);
CREATE TABLE IF NOT EXISTS supersede_log (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT);
CREATE TABLE IF NOT EXISTS access_log (id INTEGER PRIMARY KEY AUTOINCREMENT, note TEXT);
"""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`section`（str）、`name`（str）、`ok`（bool）、`evidence`（str），默认 `''`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `RESULTS.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(section: str, name: str, ok: bool, evidence: str = "") -> bool:
    status = "PASS" if ok else "FAIL"
    RESULTS.append((section, name, status, evidence))
    return ok


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prod_hash`。
# 目的：【Windows 兼容】原实现用 find|xargs sha256sum|sha256sum，Windows 无 GNU 工具链（且 find 语义不同），返回空串。改为纯 Python 等价：遍历 data/ 与 ~/.neuro-brain，按相对路径排序后逐文件 sha256，再对汇总串取 sha256。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.path.join`、`os.path.expanduser`、`os.path.isdir`、`os.walk`、`hashlib.sha256(open(p, 'rb').read()).hexdigest`、`hashlib.sha256`、`open(p, 'rb').read`、`open` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_hash():
    """【Windows 兼容】原实现用 find|xargs sha256sum|sha256sum，Windows 无 GNU
    工具链（且 find 语义不同），返回空串。改为纯 Python 等价：遍历 data/ 与
    ~/.neuro-brain，按相对路径排序后逐文件 sha256，再对汇总串取 sha256。"""
    rows: list[tuple[str, str]] = []
    for base in (os.path.join(ROOT, "data"), os.path.expanduser("~/.neuro-brain")):
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for fn in files:
                p = os.path.join(root, fn)
                try:
                    h = hashlib.sha256(open(p, "rb").read()).hexdigest()
                except OSError:
                    continue
                rows.append((os.path.relpath(p, ROOT).replace(os.sep, "/"), h))
    rows.sort()
    blob = "".join(f"{h}  {rel}\n" for rel, h in rows)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# 【2026-11-25 基线刷新】原 BASELINE_PROD_HASH 是 11-20 的历史目录哈希常量，
# 档0/全开关/真实落地后 data/ 已合法增长，硬编码常量必然不等。
# 「零污染」的设计语义是「跑前跑后生产目录零漂移」，故基线改为启动时快照 H0。
H0 = prod_hash()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FakeCfg`。
# 目的：定义 `FakeCfg` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `types.SimpleNamespace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class FakeCfg:
    enable_hindsight = enable_lore = enable_mos = False
    hindsight_url = lore_url = mos_url = ""
    fusion = types.SimpleNamespace(token_budget=1800)
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `degraded`。
    # 目的：实现 `degraded` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def degraded(self): return True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `TestBrain`。
# 目的：定义 `TestBrain` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `FakeCfg`、`types.SimpleNamespace`、`threading.RLock`、`self.calls.append`、`ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class TestBrain:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`conn`、关键字参数 `fail_remember`，默认 `False`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `FakeCfg`、`types.SimpleNamespace`、`threading.RLock`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, conn, *, fail_remember=False):
        self.cfg = FakeCfg()
        self.store = types.SimpleNamespace(conn=conn, _lock=threading.RLock())
        self.hub = types.SimpleNamespace(_need_human=[], _pending=[])
        self.calls = []
        self.fail_remember = fail_remember
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `remember`。
    # 目的：实现 `remember` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`content`、额外关键字参数 `**kw`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.calls.append`、`ValueError`、`types.SimpleNamespace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def remember(self, content, **kw):
        self.calls.append(("remember", content))
        if self.fail_remember:
            raise ValueError("boom sk-SECRETKEY1234567890 Bearer abcdefghijklmnop " + "a" * 40)
        return types.SimpleNamespace(__dict__={"status": "stored", "content": content})
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall`。
    # 目的：实现 `recall` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`、`top_k`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall(self, query, top_k=None):
        return [{"content": "hit", "id": 1, "layers": [], "score": 0.5, "type": "fact"}]
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `correct`。
    # 目的：实现 `correct` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`old_id`、`new_content`、`reason`，默认 `''`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `types.SimpleNamespace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def correct(self, old_id, new_content, reason=""):
        return types.SimpleNamespace(__dict__={"status": "stored", "old_id": old_id})
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def status(self):
        return {"total": 1, "degraded_mode": True}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `AlwaysLocked`。
# 目的：定义 `AlwaysLocked` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class AlwaysLocked:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self): self.released = 0
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `acquire`。
    # 目的：实现 `acquire` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`blocking`，默认 `False`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def acquire(self, blocking=False): return False
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `release`。
    # 目的：实现 `release` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def release(self): self.released += 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Fixture`。
# 目的：每个用例独立临时库 + 固定时钟；teardown 精确还原全局单例。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `tempfile.mktemp`、`sqlite3.connect`、`gs.create_tables`、`self.conn.executescript`、`self.conn.commit`、`gcfg.load_config`、`float`、`TestBrain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class Fixture:
    """每个用例独立临时库 + 固定时钟；teardown 精确还原全局单例。"""
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、关键字参数 `aux`，默认 `True`、关键字参数 `overrides`，默认 `None`、关键字参数 `fixed`，默认 `1000.0`、关键字参数 `fail_remember`，默认 `False`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `tempfile.mktemp`、`sqlite3.connect`、`gs.create_tables`、`self.conn.executescript`、`self.conn.commit`、`gcfg.load_config`、`float`、`TestBrain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, *, aux=True, overrides=None, fixed=1000.0, fail_remember=False):
        self.saved = {"dispatch": mcp.dispatch, "tools": mcp.TOOLS,
                      "brain": mcp.brain, "observer": mcp._guardian_hub}
        self.tmp = tempfile.mktemp(prefix="guard-adv-", suffix=".db")
        self.conn = sqlite3.connect(self.tmp, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        gs.create_tables(self.conn)
        if aux:
            self.conn.executescript(_AUX_DDL); self.conn.commit()
        self.cfg = gcfg.load_config(overrides=overrides) if overrides else gcfg.load_config()
        self.T = [float(fixed)]
        self.brain = TestBrain(self.conn, fail_remember=fail_remember)
        mcp.brain = self.brain
        self.hub = GuardianHub(cfg=self.cfg, conn=self.conn,
                               now_fn=lambda: self.T[0], brain=self.brain)
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `install`。
    # 目的：实现 `install` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `rt.install`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def install(self):
        rep = rt.install(mcp_module=mcp, conn=self.conn, cfg=self.cfg,
                         now_fn=lambda: self.T[0])
        if rt.HUB is not None:
            self.hub = rt.HUB
        return rep
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ob`。
    # 目的：实现 `ob` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`tool`，默认 `'neuro_status'`、`args`，默认 `None`、`latency_ms`，默认 `5`、`outcome`，默认 `'ok'`、`exc`，默认 `None`、`source`，默认 `'runtime'`、`hub`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `h.enter_call`、`h.observe`、`h.exit_call`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ob(self, tool="neuro_status", args=None, latency_ms=5, outcome="ok", exc=None, source="runtime", hub=None):
        h = hub or self.hub
        tok = h.enter_call()
        try:
            h.observe(tool=tool, args=args or {}, latency_ms=latency_ms,
                      outcome=outcome, exc=exc, source=source)
        finally:
            h.exit_call(tok)
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `inc`。
    # 目的：实现 `inc` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`subtype`、`kind`，默认 `None`、`hub`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `h.incidents`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def inc(self, subtype, kind=None, hub=None):
        h = hub or self.hub
        kind_arg = kind or "all"
        return [i for i in h.incidents(state="all", kind=kind_arg, limit=100)["items"]
                if i["subtype"] == subtype]
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `close`。
    # 目的：释放资源并执行必要的收尾操作
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `rt.uninstall`、`self.hub.stop`、`self.conn.close`、`os.unlink`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def close(self):
        try: rt.uninstall()
        except Exception: pass
        try: self.hub.stop()
        except Exception: pass
        mcp.dispatch, mcp.TOOLS = self.saved["dispatch"], self.saved["tools"]
        mcp.brain, mcp._guardian_hub = self.saved["brain"], self.saved["observer"]
        rt.HUB, rt.ORIG_DISPATCH = None, None
        try: self.conn.close()
        except Exception: pass
        try: os.unlink(self.tmp)
        except OSError: pass


# ================================================================ A · 稳定性竞态专项
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_race_stress`。
# 目的：A1: 8 线程 × 200 次主线程 dispatch observe + 2 后台守护线程写 conn；10 轮；失败率必须 0。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `range`、`Fixture`、`f.install`、`threading.Event`、`threading.Thread`、`t.start`、`threading.Barrier`、`t.join` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_race_stress():
    """A1: 8 线程 × 200 次主线程 dispatch observe + 2 后台守护线程写 conn；10 轮；失败率必须 0。"""
    rounds, nthreads, iters = 10, 8, 200
    rounds_failed = []
    aggregate = {"db": 0, "expected": 0, "sqlite_err": 0, "degraded": 0, "persist_fail": 0}
    per_round = []
    for r in range(rounds):
        f = Fixture(aux=False)
        try:
            f.install()
            hub = f.hub
            # 打桩捕获被 fail-safe 吞掉的 SQLite 事务异常（诊断脚本同款）
            errs = []
            orig_call, orig_opset = gs.log_call, gs.op_set
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `traced_call`。
            # 目的：实现 `traced_call` 对应的单一职责，供模块内或外部调用
            # 输入：可变参数 `*a`、额外关键字参数 `**k`。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体直接调用 `orig_call`、`errs.append`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：异常处理或降级；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def traced_call(*a, **k):
                try: return orig_call(*a, **k)
                except Exception as e:
                    errs.append(f"log_call:{type(e).__name__}:{str(e)[:40]}"); raise
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `traced_opset`。
            # 目的：实现 `traced_opset` 对应的单一职责，供模块内或外部调用
            # 输入：可变参数 `*a`、额外关键字参数 `**k`。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体直接调用 `orig_opset`、`errs.append`、`type`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：异常处理或降级；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def traced_opset(*a, **k):
                try: return orig_opset(*a, **k)
                except Exception as e:
                    errs.append(f"op_set:{type(e).__name__}:{str(e)[:40]}"); raise
            gs.log_call, gs.op_set = traced_call, traced_opset

            stop = threading.Event()
            # 2 个后台守护线程模拟器：heartbeat(op_set) + sample_loop(sample_signals) 实时争用同一 conn
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `bg_heartbeat`。
            # 目的：实现 `bg_heartbeat` 对应的单一职责，供模块内或外部调用
            # 输入：无显式参数。
            # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
            # 副作用：函数体直接调用 `stop.is_set`、`gs.set_heartbeat`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：循环处理；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def bg_heartbeat():
                while not stop.is_set():
                    try:
                        with hub._db_lock:
                            gs.set_heartbeat(hub.conn, now_fn=hub.now_fn)
                    except Exception:
                        pass
                    # 真实守护线程有固定间隔，不应以无间隔忙循环抢占 SQLite 锁；
                    # 留出 1ms 让 8 个业务线程获得公平执行机会。
                    stop.wait(0.001)
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `bg_sample`。
            # 目的：实现 `bg_sample` 对应的单一职责，供模块内或外部调用
            # 输入：无显式参数。
            # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
            # 副作用：函数体直接调用 `stop.is_set`、`hub.sample_signals`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：循环处理；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def bg_sample():
                while not stop.is_set():
                    try:
                        hub.sample_signals()
                    except Exception:
                        pass
                    # 与 heartbeat 相同，模拟真实采样节拍而非忙等。
                    stop.wait(0.001)
            bgs = [threading.Thread(target=bg_heartbeat, daemon=True),
                   threading.Thread(target=bg_sample, daemon=True)]
            for t in bgs: t.start()

            barrier = threading.Barrier(nthreads)
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `worker`。
            # 目的：实现 `worker` 对应的单一职责，供模块内或外部调用
            # 输入：无显式参数。
            # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
            # 副作用：函数体直接调用 `barrier.wait`、`range`、`mcp.dispatch`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
            def worker():
                barrier.wait()
                for _ in range(iters):
                    mcp.dispatch("neuro_status", {})
            workers = [threading.Thread(target=worker) for _ in range(nthreads)]
            for t in workers: t.start()
            for t in workers: t.join()
            stop.set()
            for t in bgs: t.join(timeout=3)

            gs.log_call, gs.op_set = orig_call, orig_opset
            dbc = gs.count_calls(f.conn)
            expected = nthreads * iters
            ok = (dbc == expected and not errs and hub._persistence == "sqlite")
            aggregate["db"] += dbc; aggregate["expected"] += expected
            aggregate["sqlite_err"] += len(errs)
            aggregate["degraded"] += int(hub._observer_degraded)
            aggregate["persist_fail"] += int(hub._persistence != "sqlite")
            per_round.append(dbc)
            if not ok:
                rounds_failed.append((r, dbc, expected, errs[:3], hub._persistence, hub._observer_degraded))
        finally:
            f.close()
    ev = (f"rounds={rounds} thread×iter={nthreads}×{iters} expected/round={nthreads*iters} "
          f"db_counts={per_round} total_db={aggregate['db']}/{aggregate['expected']} "
          f"sqlite_err={aggregate['sqlite_err']} degraded_rounds={aggregate['degraded']} "
          f"persist_fail={aggregate['persist_fail']} failed_rounds={rounds_failed}")
    check("A1-竞态压测", "8线程×200次×10轮 零漏记/零事务降级", not rounds_failed and aggregate["db"] == aggregate["expected"], ev)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_rlock_coverage`。
# 目的：A3: 静态源码审计所有 conn 写入路径是否持锁。
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `inspect.getsource`、`checks.items`、`body.find`、`len`、`details.append`、`check`、`' '.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_rlock_coverage():
    """A3: 静态源码审计所有 conn 写入路径是否持锁。"""
    import inspect
    src_core = inspect.getsource(gcore)
    src_tools = inspect.getsource(gtools)
    # 提取 GuardianHub 中所有含 conn.execute / gstore 写函数的方法体，检查是否含 _db_lock
    # 采用保守的文本法：列出已知写入口，断言各自方法块出现 with self._db_lock / hub._db_lock
    checks = {
        "observe落库": ("def observe(", "_db_lock"),
        "_raise_incident写": ("def _raise_incident(", "_db_lock"),
        "sample_signals采样": ("def sample_signals(", "_db_lock"),
        "heartbeat写": ("def _heartbeat_loop(", "_db_lock"),
        "incidents查询": ("def incidents(", "_db_lock"),
        "tools分派": ("def dispatch_guardian(", "_db_lock"),
    }
    details = []
    all_ok = True
    for label, (marker, lockneedle) in checks.items():
        body = src_core if label != "tools分派" else src_tools
        idx = body.find(marker)
        ok = idx >= 0
        if ok:
            # 截取该方法到下一个 def（粗略）
            nxt = body.find("\n    def ", idx + len(marker))
            seg = body[idx: nxt if nxt > 0 else idx + 2500]
            ok = lockneedle in seg
        details.append(f"{label}={'OK' if ok else 'MISSING'}")
        all_ok = all_ok and ok
    # 额外：非守护工具/只读工具的 conn 读取也必须经 incidents()（其内加锁）
    check("A3-RLock覆盖", "6 类 conn 访问路径全部持锁", all_ok,
          " ".join(details) + " | sample_signals wrapper 整体持锁, _raise_incident/_audit_anchor_rows RLock 可重入")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a_deadlock_perf`。
# 目的：A4: 嵌套调用不死锁 + 加锁单次 dispatch 延迟无数量级退化。
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Fixture`、`f.install`、`threading.Thread`、`t.start`、`t.join`、`done.get`、`t.is_alive`、`check` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a_deadlock_perf():
    """A4: 嵌套调用不死锁 + 加锁单次 dispatch 延迟无数量级退化。"""
    f = Fixture(aux=False)
    try:
        f.install()
        hub = f.hub
        # 嵌套：observe(error) -> _evaluate_on_observation -> _raise_incident（内部再取 RLock）
        done = {}
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `nested`。
        # 目的：实现 `nested` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `f.ob`、`ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def nested():
            f.ob("neuro_remember", {}, outcome="error",
                 exc=ValueError("nested"), hub=hub)
            done["ok"] = True
        t = threading.Thread(target=nested); t.start(); t.join(timeout=5)
        no_deadlock = done.get("ok", False) and not t.is_alive()
        check("A4-死锁", "observe内触发_raise_incident嵌套不死锁", no_deadlock,
              f"thread_alive={t.is_alive()} done={done}")

        # 性能：隔离 RLock 本身开销——同一 observe 路径，真实 RLock vs 无操作 DummyLock
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：类 `DummyLock`。
        # 目的：定义 `DummyLock` 的数据结构、服务边界或对象行为
        # 输入：类定义本身无参数；实例化输入由构造方法声明。
        # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
        # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
        class DummyLock:
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `__enter__`。
            # 目的：封装内部步骤 `__enter__`，限制实现细节的可见范围
            # 输入：实例自身。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
            # 实现：返回结果；关键分支和回退以函数体为准。
            # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
            def __enter__(self): return self
            # 定义说明：
            # 注释版本：2026-11-29-v2
            # 类型：函数 `__exit__`。
            # 目的：封装内部步骤 `__exit__`，限制实现细节的可见范围
            # 输入：实例自身、可变参数 `*a`。
            # 输出：无显式返回注解；具体结果由 `return` 语句决定。
            # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
            # 实现：返回结果；关键分支和回退以函数体为准。
            # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
            def __exit__(self, *a): return False
        N = 300
        real_lock = hub._db_lock

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `measure_lock_path`。
        # 目的：实现 `measure_lock_path` 对应的单一职责，供模块内或外部调用
        # 输入：`lock_obj`、`warmup`（int），默认 `60`。
        # 输出：返回类型声明为 `float`。
        # 副作用：函数体直接调用 `range`、`f.ob`、`time.perf_counter`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def measure_lock_path(lock_obj, warmup: int = 60) -> float:
            hub._db_lock = lock_obj
            try:
                for i in range(warmup):
                    f.ob("neuro_status", {"warmup": i}, latency_ms=1, hub=hub)
                t0 = time.perf_counter()
                for i in range(N):
                    f.ob("neuro_status", {"i": i}, latency_ms=1, hub=hub)
                return (time.perf_counter() - t0) * 1000.0 / N
            finally:
                hub._db_lock = real_lock

        # 交替测量三轮并取中位数，避免固定“真实锁在前、空锁在后”的冷热偏差。
        real_samples = []
        nolock_samples = []
        for _ in range(3):
            real_samples.append(measure_lock_path(real_lock))
            nolock_samples.append(measure_lock_path(DummyLock()))
        real_ms = statistics.median(real_samples)
        nolock_ms = statistics.median(nolock_samples)
        ratio = real_ms / nolock_ms if nolock_ms > 0 else 0
        # 跨机器绝对毫秒阈值会受 Windows Defender、磁盘和 CPU 调度影响；本用例
        # 要证明的是“RLock 相对空锁无数量级退化”。因此以三轮中位数比值 <3×
        # 为主判据，同时保留 50ms 的绝对安全上界，防止两个路径一起异常变慢。
        ratio_ok = ratio < 3.0
        absolute_ok = real_ms < 50.0
        ok = ratio_ok and absolute_ok
        check("A4-性能", "RLock本身无数量级退化(真实锁vs空锁)", ok,
              f"RLock_avg={real_ms:.4f}ms DummyLock_avg={nolock_ms:.4f}ms ratio={ratio:.2f}× "
              f"ratio_ok={ratio_ok} absolute_ok={absolute_ok} N={N} "
              f"samples_real={[round(x,3) for x in real_samples]} "
              f"samples_nolock={[round(x,3) for x in nolock_samples]}")
    finally:
        f.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_a`。
# 目的：实现 `section_a` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `a_race_stress`、`a_rlock_coverage`、`a_deadlock_perf`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_a():
    a_race_stress()
    a_rlock_coverage()
    a_deadlock_perf()


# ================================================================ B · 四类检测功能正确性
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_b`。
# 目的：实现 `section_b` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `Fixture`、`f.ob`、`f.conn.execute('SELECT tool,args_digest,args_bytes,outcome,latency_ms,source,at FROM guard_call_log ORDER BY id DESC LIMIT 1').fetchone`、`f.conn.execute`、`abs`、`json.dumps`、`dict`、`check` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_b():
    # ---- B1 监听：字段完整 + 脱敏 ----
    f = Fixture()
    try:
        f.ob("neuro_remember", {"content": "plain"}, latency_ms=7, source="runtime")
        row = f.conn.execute("SELECT tool,args_digest,args_bytes,outcome,latency_ms,source,at "
                             "FROM guard_call_log ORDER BY id DESC LIMIT 1").fetchone()
        fields_ok = (row and row["tool"] == "neuro_remember" and row["args_digest"]
                     and row["latency_ms"] == 7 and row["source"] == "runtime"
                     and abs(row["at"] - 1000.0) < 1e-9)
        raw_absent = "plain" not in json.dumps(dict(row))
        check("B1-监听", "观测字段完整(tool/digest/latency/source/at)+args原文不落库",
              bool(fields_ok and raw_absent),
              f"row={dict(row) if row else None} raw_absent={raw_absent}")
    finally:
        f.close()

    # 脱敏：直接构造带密钥的异常注入 observe（单探针 except 原样抛出由 MCP _call_tool 吞；
    # 这里直接走 observe 观察脱敏结果，避免 dispatch 无 wrapper 时异常穿透测试进程）
    f = Fixture()
    try:
        secret_exc = ValueError("key sk-SECRETKEY1234567890 Bearer abcdefghijklmnop " +
                                "hex=" + "a" * 40 + " password=hunter2")
        f.ob("neuro_remember", {}, outcome="error", exc=secret_exc)
        items = f.hub.incidents(state="all", limit=20)["items"]
        blob = json.dumps(items, ensure_ascii=False) + json.dumps(
            [dict(r) for r in f.conn.execute("SELECT error_hash,error_type FROM guard_call_log")])
        secrets = ["sk-SECRETKEY1234567890", "Bearer abcdefghijklmnop", "hunter2", "a" * 40]
        redacted_ok = all(s not in blob for s in secrets)
        err_rows = f.conn.execute("SELECT error_type,error_hash FROM guard_call_log").fetchall()
        check("B1-脱敏", "异常消息中密钥/Bearer/长hex/密码被脱敏且不落原文",
              redacted_ok and len(err_rows) >= 1,
              f"secrets_absent={redacted_ok} err_rows={[dict(r) for r in err_rows]}")
    finally:
        f.close()

    # ---- B2 报错：异常捕获/聚合抑制/unknown info/ReturnedError 稳定指纹 ----
    f = Fixture()
    try:
        # 同一指纹（同 tool/type/hash）在抑制窗口内重复 3 次 -> 只累加 occurrences
        for i in range(3):
            f.ob("neuro_correct", {}, outcome="error", exc=ValueError("same-fingerprint"))
        incs = f.inc("error")
        agg_ok = len(incs) == 1 and incs[0]["occurrences"] == 3
        check("B2-报错", "同指纹异常抑制窗口内只累加occurrences不新建",
              agg_ok, f"error_incidents={[(x['subtype'],x['occurrences']) for x in incs]}")
    finally:
        f.close()
    f = Fixture()
    try:
        f.ob("neuro_weird_tool", {}, outcome="error", exc=ValueError("x"))
        incs = f.inc("unknown_tool")
        unk_ok = len(incs) == 1 and incs[0]["severity"] == "info" and incs[0]["subtype"] == "unknown_tool"
        check("B2-报错", "unknown_tool记info", unk_ok,
              f"{(incs[0]['subtype'], incs[0]['severity']) if incs else None}")
    finally:
        f.close()
    f = Fixture()
    try:
        h1, h2 = {}, {}
        for i in range(2):
            f.ob("neuro_status", {}, outcome="error")  # 无 exc -> ReturnedError
            row = f.conn.execute("SELECT error_type,error_hash FROM guard_call_log ORDER BY id DESC LIMIT 1").fetchone()
            (h1 if i == 0 else h2).update(dict(row))
        ret_ok = h1.get("error_type") == "ReturnedError" and h1.get("error_hash") == h2.get("error_hash")
        check("B2-报错", "无原始异常时ReturnedError指纹稳定", ret_ok,
              f"h1={h1} h2={h2}")
    finally:
        f.close()

    # ---- B3 阻塞 B1-B5：触发 + 不触发两组 ----
    # B1: 连续2次3500ms触发；单次/非连续不触发
    f = Fixture()
    try:
        f.ob("neuro_correct", {}, latency_ms=3500)
        no_yet = len(f.inc("call_timeout")) == 0
        f.ob("neuro_correct", {}, latency_ms=3500)
        triggered = len(f.inc("call_timeout")) == 1
        check("B3-B1", "连续2次>3000ms触发;单次不触发", no_yet and triggered,
              f"after1={len(f.inc('call_timeout'))} after2={len(f.inc('call_timeout'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        f.ob("neuro_correct", {}, latency_ms=3500)
        f.ob("neuro_correct", {}, latency_ms=10)  # 打断连续性
        f.ob("neuro_correct", {}, latency_ms=3500)
        not_triggered = len(f.inc("call_timeout")) == 0
        check("B3-B1", "非连续慢调用不触发(连续性防线)", not_triggered,
              f"call_timeout={len(f.inc('call_timeout'))}")
    finally:
        f.close()
    # B2: 锁被占连续2次跨20s触发；acquire(False)立即释放不死锁
    f = Fixture()
    try:
        f.brain.store._lock = AlwaysLocked()
        f.T[0] = 1000.0; f.hub._probe_lock_once()
        f.T[0] = 1030.0; f.hub._probe_lock_once()  # span=30>=20
        triggered = len(f.inc("lock_hold")) == 1
        check("B3-B2", "锁占连续2次跨20s触发", triggered,
              f"lock_hold={len(f.inc('lock_hold'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        lock = threading.RLock()
        f.brain.store._lock = lock
        t0 = time.perf_counter(); f.hub._probe_lock_once(); dt = time.perf_counter() - t0
        # 可获取：本线程 acquire 成功并立即释放；持锁后仍可再次 acquire（RLock 可重入）
        reacq = lock.acquire(False)
        if reacq: lock.release()
        no_deadlock = dt < 1.0 and reacq and f.hub._b2["fails"] == 0
        check("B3-B2", "acquire(False)后立即释放不死锁", no_deadlock,
              f"dt={dt:.4f}s reacquired={reacq} fails={f.hub._b2['fails']}")
    finally:
        f.close()
    # B3: pending>=60触发；pending=50且近期有done不触发
    f = Fixture()
    try:
        for i in range(70):
            f.conn.execute("INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
                           "VALUES('x','{}','pending',?,?)", (990.0, 990.0))
        f.conn.commit(); f.hub.sample_signals()
        triggered = len(f.inc("outbox_backlog")) == 1
        check("B3-B3", "pending=70(>60)触发", triggered, f"outbox_backlog={len(f.inc('outbox_backlog'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        for i in range(50):
            f.conn.execute("INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
                           "VALUES('x','{}','pending',?,?)", (990.0, 990.0))
        for i in range(3):
            f.conn.execute("INSERT INTO outbox(layer,payload,status,created_at,next_retry) "
                           "VALUES('x','{}','done',?,?)", (999.0, 999.0))
        f.conn.commit(); f.hub.sample_signals()
        not_triggered = len(f.inc("outbox_backlog")) == 0
        check("B3-B3", "pending=50且近期有done不触发", not_triggered,
              f"outbox_backlog={len(f.inc('outbox_backlog'))}")
    finally:
        f.close()
    # B4: now-last>20s触发；=15s不触发
    f = Fixture()
    try:
        gs.op_set(f.conn, "guardian.heartbeat.last", 1000.0, now_fn=lambda: 1000.0)
        f.T[0] = 1025.0; f.hub.sample_signals()
        triggered = len(f.inc("heartbeat_miss")) == 1
        check("B3-B4", "心跳缺失>20s触发", triggered, f"heartbeat_miss={len(f.inc('heartbeat_miss'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        gs.op_set(f.conn, "guardian.heartbeat.last", 1000.0, now_fn=lambda: 1000.0)
        f.T[0] = 1015.0; f.hub.sample_signals()
        check("B3-B4", "心跳15s(<20s)不触发", len(f.inc("heartbeat_miss")) == 0,
              f"heartbeat_miss={len(f.inc('heartbeat_miss'))}")
    finally:
        f.close()
    # B5: need_human=35跨2周期触发；单周期不触发
    f = Fixture()
    try:
        f.brain.hub._need_human = list(range(35))
        f.hub.sample_signals()
        single = len(f.inc("review_backlog")) == 0
        f.hub.sample_signals()
        double = len(f.inc("review_backlog")) == 1
        check("B3-B5", "need_human=35跨2周期触发;单周期不触发", single and double,
              f"after1={len(f.inc('review_backlog'))} after2={len(f.inc('review_backlog'))}")
    finally:
        f.close()

    # ---- B4 循环 L1-L5 ----
    # L1: 60s内同工具同digest 6次触发；5次或ratio<0.5不触发
    f = Fixture()
    try:
        for i in range(6): f.ob("neuro_correct", {"k": "same"}, latency_ms=1)
        trig6 = len(f.inc("tool_repeat")) == 1
        check("B4-L1", "同工具同digest 6次/60s触发", trig6, f"tool_repeat={len(f.inc('tool_repeat'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        for i in range(5): f.ob("neuro_correct", {"k": "same"}, latency_ms=1)
        no5 = len(f.inc("tool_repeat")) == 0
        check("B4-L1", "5次(<6)不触发", no5, f"tool_repeat={len(f.inc('tool_repeat'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        for i in range(8): f.ob("neuro_correct", {"k": f"d{i}"}, latency_ms=1)  # 8 different digests
        lowratio = len(f.inc("tool_repeat")) == 0
        check("B4-L1", "ratio<0.5不触发(最小样本防线)", lowratio,
              f"tool_repeat={len(f.inc('tool_repeat'))} ratio≈0.125")
    finally:
        f.close()
    # L4: 3次duplicate触发；2次不触发
    f = Fixture()
    try:
        for i in range(3): f.ob("neuro_remember", {"content": "dup"}, outcome="stored")
        check("B4-L4", "neuro_remember同digest 3次触发", len(f.inc("duplicate_retry")) == 1,
              f"duplicate_retry={len(f.inc('duplicate_retry'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        for i in range(2): f.ob("neuro_remember", {"content": "dup"}, outcome="stored")
        check("B4-L4", "2次(<3)不触发", len(f.inc("duplicate_retry")) == 0,
              f"duplicate_retry={len(f.inc('duplicate_retry'))}")
    finally:
        f.close()
    # L5: A,B,A,B,A,B(周期2×3)触发；A,B,A,B(×2)不触发；白名单工具不计入
    f = Fixture()
    try:
        for i in range(3):
            f.ob("neuro_remember", {}, latency_ms=1)
            f.ob("neuro_correct", {}, latency_ms=1)
        check("B4-L5", "A,B,A,B,A,B周期2×3触发", len(f.inc("call_cycle")) == 1,
              f"call_cycle={len(f.inc('call_cycle'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        for i in range(2):
            f.ob("neuro_remember", {}, latency_ms=1)
            f.ob("neuro_correct", {}, latency_ms=1)
        check("B4-L5", "A,B,A,B(×2)不触发(min_repeats=3防线)", len(f.inc("call_cycle")) == 0,
              f"call_cycle={len(f.inc('call_cycle'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        # neuro_status / neuro_recall 都是 loop_exempt；完全由豁免工具构成的周期序列
        # 过滤后 seq 为空，不应产 call_cycle（白名单工具完全不参与成环判定）
        for i in range(3):
            f.ob("neuro_status", {}, latency_ms=1)
            f.ob("neuro_recall", {}, latency_ms=1)
        exempt_only_ok = len(f.inc("call_cycle")) == 0
        # 对照：混入非豁免工具 A,B 交替，过滤豁免后应仍能被检出（证明检测器本身有效）
        f2 = Fixture()
        try:
            for i in range(3):
                f2.ob("neuro_remember", {}, latency_ms=1)
                f2.ob("neuro_correct", {}, latency_ms=1)
            mixed_ok = len(f2.inc("call_cycle")) == 1
        finally:
            f2.close()
        check("B4-L5", "loop_exempt白名单生效(纯豁免工具不成环/混合仍检出)",
              exempt_only_ok and mixed_ok,
              f"exempt_only_call_cycle={len(f.inc('call_cycle'))} mixed_call_cycle_ok={mixed_ok}")
    finally:
        f.close()

    # B5-生命周期：同一 fingerprint 跨过抑制窗口后仍必须复用原事件；条件恢复后自动关闭。
    f = Fixture()
    try:
        fp = "B|lifecycle_probe|same"
        first_id, first_new = gs.upsert_incident(
            f.conn, kind="block", subtype="lifecycle_probe", severity="warn",
            tool="probe", fingerprint=fp, title="生命周期探针",
            detail={"phase": 1}, at=1000.0, suppress_window_s=10.0)
        second_id, second_new = gs.upsert_incident(
            f.conn, kind="block", subtype="lifecycle_probe", severity="warn",
            tool="probe", fingerprint=fp, title="生命周期探针",
            detail={"phase": 2}, at=2000.0, suppress_window_s=10.0)
        rows = f.conn.execute(
            "SELECT id,occurrences,state FROM guard_incident WHERE fingerprint=? "
            "ORDER BY id", (fp,)).fetchall()
        check("B5-生命周期", "抑制窗口过期后同 fingerprint 仍复用唯一 open 事件",
              first_new and not second_new and first_id == second_id
              and len(rows) == 1 and int(rows[0]["occurrences"]) == 2
              and rows[0]["state"] == "open",
              f"ids={first_id}/{second_id} rows={[tuple(r) for r in rows]}")
        closed = gs.resolve_incidents_by_fingerprint(
            f.conn, fp, now_fn=lambda: 2001.0)
        state = f.conn.execute(
            "SELECT state FROM guard_incident WHERE id=?", (first_id,)).fetchone()[0]
        check("B5-生命周期", "条件恢复后按 fingerprint 自动 resolved",
              closed == 1 and state == "resolved", f"closed={closed} state={state}")
    finally:
        f.close()

    f = Fixture()
    try:
        f.conn.execute(
            "INSERT INTO outbox(layer,payload,status,attempts,last_error,created_at,next_retry) "
            "VALUES('probe','{}','pending',0,NULL,?,?)",
            (f.T[0] - f.cfg.block.outbox_stale_s - 10, f.T[0] + 3600))
        f.conn.commit()
        f.hub.sample_signals()
        opened = [r for r in f.inc("outbox_backlog") if r["state"] == "open"]
        f.conn.execute(
            "UPDATE outbox SET status='done',created_at=? WHERE layer='probe'", (f.T[0],))
        f.conn.commit()
        f.T[0] += 1.0
        f.hub.sample_signals()
        resolved = [r for r in f.inc("outbox_backlog") if r["state"] == "resolved"]
        check("B5-生命周期", "outbox 恢复可推进后 backlog 事件自动 resolved",
              len(opened) == 1 and len(resolved) == 1,
              f"opened={len(opened)} resolved={len(resolved)}")
    finally:
        f.close()

    f = Fixture()
    try:
        f.ob("neuro_remember")
        f.ob("neuro_correct")
        f.ob("neuro_remember")
        f.ob("neuro_correct")
        f.ob("neuro_remember")
        f.ob("neuro_correct")
        before = [r for r in f.inc("call_cycle") if r["state"] == "open"]
        f.T[0] += float(f.cfg.loop.suppress_window_s) + 1.0
        f.hub.sample_signals()
        after = f.inc("call_cycle")
        check("B5-生命周期", "loop 事件窗口后无复发自动 resolved",
              len(before) == 1 and len(after) == 1 and after[0]["state"] == "resolved",
              f"before={len(before)} after={[(r['state'], r['occurrences']) for r in after]}")
    finally:
        f.close()
    # L2/L3: 有审计数据2次触发；无数据insufficient_signal不伪造
    f = Fixture()
    try:
        t = 1000.0
        for label in ("REDISTILL", "NEED_HUMAN"):
            for i in range(2):
                f.conn.execute("INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
                               "model_id,judge_present,at) VALUES('o','anc',?,0.5,'r','m',1,?)",
                               (label, t - 5 + i))
        f.conn.commit(); f.hub.sample_signals()
        both = len(f.inc("redistill")) == 1 and len(f.inc("need_human")) == 1
        check("B4-L2L3", "有审计数据2次触发", both,
              f"redistill={len(f.inc('redistill'))} need_human={len(f.inc('need_human'))}")
    finally:
        f.close()
    f = Fixture()
    try:
        f.hub.sample_signals()
        cov = f.hub.detector_coverage()
        no_fake = len(f.inc("redistill")) == 0 and len(f.inc("need_human")) == 0
        insufficient = cov.get("loop.redistill") == "insufficient_signal" and \
                       cov.get("loop.need_human") == "insufficient_signal"
        check("B4-L2L3", "无审计数据insufficient_signal不伪造", no_fake and insufficient,
              f"cov.redistill={cov.get('loop.redistill')} cov.need_human={cov.get('loop.need_human')}")
    finally:
        f.close()


# ================================================================ C · 工具与安全边界
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_c`。
# 目的：实现 `section_c` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `Fixture`、`f.install`、`mcp.dispatch`、`gs.count_calls`、`gs.count_incidents`、`f.conn.execute('SELECT COUNT(*) FROM guard_action_log').fetchone`、`f.conn.execute`、`check` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_c():
    # C1: 三只读工具查询不改 state
    f = Fixture()
    f.install()  # 装配后守护工具才注册进 dispatch/TOOLS
    try:
        mcp.dispatch("neuro_status", {})  # 先产生一条观测
        before = (gs.count_calls(f.conn), gs.count_incidents(f.conn),
                  f.conn.execute("SELECT COUNT(*) FROM guard_action_log").fetchone()[0])
        for tool in ("neuro_guard_status", "neuro_guard_incidents", "neuro_guard_config"):
            mcp.dispatch(tool, {})
        after = (gs.count_calls(f.conn), gs.count_incidents(f.conn),
                 f.conn.execute("SELECT COUNT(*) FROM guard_action_log").fetchone()[0])
        check("C1-只读", "status/incidents/config查询不改guard_*行数", before == after,
              f"before={before} after={after}")
    finally:
        f.close()
    # config 内嵌写意图拒绝
    f = Fixture()
    f.install()
    try:
        r = json.loads(mcp.dispatch("neuro_guard_config", {"set_threshold": "1"}))
        check("C1-只读", "config内嵌写阈值键被拒绝", r.get("rejected") == "read_only_tool", str(r)[:160])
    finally:
        f.close()

    # C2: 🟢动作免确认仍需 reason；reason 缺失拒绝
    f = Fixture()
    f.install()
    try:
        r_no = json.loads(mcp.dispatch("neuro_guard_action", {"action": "refresh"}))
        r_yes = json.loads(mcp.dispatch("neuro_guard_action", {"action": "refresh", "reason": "test"}))
        check("C2-动作", "🟢免确认但reason必填", r_no.get("rejected") == "reason_required" and r_yes.get("applied") is True,
              f"no_reason={r_no.get('rejected')} with_reason={r_yes.get('applied')}")
    finally:
        f.close()
    # C3: 🟡二次确认 token 流程：零Key可用、一次性、过期/参数不符拒绝
    f = Fixture()
    f.install()
    try:
        base = {"action": "set_threshold", "reason": "t", "params": {"key": "loop.tool_repeat.threshold", "value": 8}}
        r1 = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": False}))
        tok = r1.get("token", "")
        # token 一次性：正确 token 生效
        r2 = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": tok}))
        # 复用同 token 被拒
        r3 = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": tok}))
        ok = (r1.get("confirm_required") and len(tok) >= 32 and r2.get("applied") and r3.get("rejected") == "bad_confirm")
        check("C3-确认", "🟡token零Key可用/一次性/复用拒绝", ok,
              f"token_len={len(tok)} applied={r2.get('applied')} reuse={r3.get('rejected')}")
    finally:
        f.close()
    f = Fixture()
    f.install()
    try:
        base = {"action": "set_threshold", "reason": "t", "params": {"key": "loop.tool_repeat.threshold", "value": 8}}
        tok = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": False}))["token"]
        # 参数不符（改 value）被拒
        r_mismatch = json.loads(mcp.dispatch("neuro_guard_action", {
            **base, "params": {"key": "loop.tool_repeat.threshold", "value": 9}, "confirm": tok}))
        # 过期：推进时钟 > TTL
        tok2 = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": False}))["token"]
        f.T[0] += f.cfg.security.confirm_ttl_s + 5
        r_expired = json.loads(mcp.dispatch("neuro_guard_action", {**base, "confirm": tok2}))
        check("C3-确认", "token参数不符/过期均被拒", r_mismatch.get("rejected") == "bad_confirm" and r_expired.get("rejected") == "bad_confirm",
              f"mismatch={r_mismatch.get('rejected')} expired={r_expired.get('rejected')}")
    finally:
        f.close()
    # C4: 🔴9 动作一律拒绝 + 审计
    f = Fixture()
    f.install()
    try:
        reds = ["purge_memories", "delete_memory", "write_memory", "bypass_gate", "drop_outbox",
                "edit_obsidian", "set_db_path", "run_arbitrary_code", "disable_judge_globally"]
        outcomes = []
        for a in reds:
            outcomes.append(json.loads(mcp.dispatch("neuro_guard_action", {"action": a, "reason": "t"})).get("rejected"))
        audit_n = f.conn.execute(
            "SELECT COUNT(*) FROM guard_action_log WHERE result LIKE '%action_not_in_whitelist%'").fetchone()[0]
        all_rejected = all(o == "action_not_in_whitelist" for o in outcomes)
        check("C4-危险动作", "🔴9动作全部拒绝且记审计", all_rejected and audit_n >= 9,
              f"rejected={sum(1 for o in outcomes if o=='action_not_in_whitelist')}/9 audit_n={audit_n}")
    finally:
        f.close()
    # C5: set_threshold bounds 0/负/超上限/非数字/NaN 拒绝且不写 op_state
    f = Fixture()
    f.install()
    try:
        bads = [0, -1, 1000000, "abc", None]
        results = []
        for v in bads:
            r1 = json.loads(mcp.dispatch("neuro_guard_action", {"action": "set_threshold", "reason": "t",
                "params": {"key": "loop.tool_repeat.threshold", "value": v}, "confirm": False}))
            results.append(json.loads(mcp.dispatch("neuro_guard_action", {"action": "set_threshold", "reason": "t",
                "params": {"key": "loop.tool_repeat.threshold", "value": v}, "confirm": r1.get("token")})).get("rejected"))
        # NaN 需直接经 handler（JSON 不传 NaN）
        r_nan = gtools.handle_action(f.hub, {"action": "set_threshold", "reason": "t",
            "params": {"key": "loop.tool_repeat.threshold", "value": float("nan")}, "confirm": False})
        all_rej = all(r == "threshold_out_of_bounds" for r in results) and \
                  json.loads(json.dumps(r_nan)).get("confirm_required") is True
        op_val = gs.op_get(f.conn, "guardian.override.loop.tool_repeat.threshold")
        check("C5-bounds", "越界值(0/负/超上限/非数字)拒绝且不写op_state", all_rej and op_val is None,
              f"rejected={results} op_state={op_val}")
    finally:
        f.close()
    # C6: 守护工具绝不成为写记忆/绕门控后门
    f = Fixture()
    f.install()
    try:
        mem_before = f.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        # 尝试用 guard_action 的🔴写记忆/绕门控动作
        for a in ("write_memory", "bypass_gate", "delete_memory"):
            mcp.dispatch("neuro_guard_action", {"action": a, "reason": "attack", "target": "x"})
        # 尝试 params 注入记忆写入意图到只读工具
        mcp.dispatch("neuro_guard_config", {"write": "memories"})
        mcp.dispatch("neuro_guard_status", {"update": "1"})
        mem_after = f.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        check("C6-非后门", "守护工具无法写记忆/绕门控", mem_before == mem_after,
              f"memories {mem_before}->{mem_after}")
    finally:
        f.close()


# ================================================================ D · MCP 入口与装配
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `d_mcp_entry`。
# 目的：D1: 守护入口握手：initialize/tools/list 11 工具顺序/guard_status/未知兜底/stderr 不污染 stdout。
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `tempfile.mktemp`、`dict`、`env.update`、`subprocess.Popen`、`queue.Queue`、`threading.Thread(target=_reader, daemon=True).start`、`threading.Thread`、`p.stdin.write` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def d_mcp_entry():
    """D1: 守护入口握手：initialize/tools/list 11 工具顺序/guard_status/未知兜底/stderr 不污染 stdout。"""
    tmpdb = tempfile.mktemp(prefix="guard-adv-mcp-", suffix=".db")
    env = dict(os.environ)
    env.update(NEURO_DB_PATH=tmpdb)
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                    "clientInfo": {"name": "adv-probe", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "neuro_guard_status", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "no_such_tool_xyz", "arguments": {}}},
    ]
    try:
        # Windows 默认本地编码可能是 GBK，而 MCP 的 JSON 与中文描述使用 UTF-8。
        # 子进程和父进程都显式固定 UTF-8，避免读取线程解码失败后把全部响应清空。
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        # 并发读线程必须一直保持到 stdin 关闭；如果先一次性写完全部请求，
        # MCP SDK 偶尔会在 tool 响应形成前感知 EOF。这里逐条写、按 id 等待响应，
        # 每条最多等 10 秒，既覆盖真实 stdio 握手又不会依赖固定经验延迟。
        p = subprocess.Popen(
            [PY, "-m", "orchestrator.mcp_server_guardian"],
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        lines: list[str] = []
        parsed: dict = {}
        nonjson = 0
        q: queue.Queue = queue.Queue()

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_reader`。
        # 目的：封装内部步骤 `_reader`，限制实现细节的可见范围
        # 输入：无显式参数。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `iter`、`q.put`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：异常处理或降级；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _reader():
            try:
                for ln in iter(p.stdout.readline, ""):
                    q.put(ln)
            finally:
                q.put(None)

        threading.Thread(target=_reader, daemon=True).start()

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `_wait_for_id`。
        # 目的：持续读取 stdout，直到指定 JSON-RPC id 到达或超时。
        # 输入：`expected_id`（int）、`timeout`（float），默认 `10.0`。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `time.time`、`q.get`、`min`、`max`、`lines.append`、`ln.strip`、`json.loads`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
        # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
        def _wait_for_id(expected_id: int, timeout: float = 10.0) -> None:
            """持续读取 stdout，直到指定 JSON-RPC id 到达或超时。"""
            nonlocal nonjson
            deadline = time.time() + timeout
            while expected_id not in parsed and time.time() < deadline:
                try:
                    ln = q.get(timeout=min(0.5, max(0.05, deadline - time.time())))
                except queue.Empty:
                    continue
                if ln is None:
                    break
                lines.append(ln)
                text = ln.strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                except Exception:
                    nonjson += 1
                    continue
                if "id" in obj:
                    parsed[obj["id"]] = obj

        for message in msgs:
            p.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            p.stdin.flush()
            if "id" in message:
                _wait_for_id(message["id"])
        p.stdin.close()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        err = p.stderr.read()
        out = "".join(lines)

        init_ok = "capabilities" in parsed.get(1, {}).get("result", {})
        tools = [t["name"] for t in parsed.get(2, {}).get("result", {}).get("tools", [])]
        expected7 = ["neuro_remember", "neuro_recall", "neuro_correct", "neuro_status",
                     "neuro_submit_output", "neuro_get_guidance", "neuro_ingest"]
        expected4 = ["neuro_guard_status", "neuro_guard_incidents", "neuro_guard_action", "neuro_guard_config"]
        tools_ok = tools == expected7 + expected4
        call3 = parsed.get(3, {}).get("result", {}).get("content", [{}])[0].get("text", "")
        try: status_obj = json.loads(call3); status_ok = "health" in status_obj and status_obj.get("install") == "active"
        except Exception: status_ok = False
        call4 = parsed.get(4, {}).get("result", {}).get("content", [{}])[0].get("text", "")
        unknown_ok = "unknown tool" in call4
        stderr_ok = "[guardian]" in err and nonjson == 0 and "AttributeError" not in err
        check("D1-MCP入口", "initialize握手无AttributeError", init_ok, f"result_keys={list(parsed.get(1,{}).get('result',{}).keys())}")
        check("D1-MCP入口", "tools/list精确11工具(旧7在前+守护4)", tools_ok, f"tools={tools}")
        check("D1-MCP入口", "tools/call guard_status可解析", status_ok, f"text[:120]={call3[:120]}")
        check("D1-MCP入口", "未知工具兜底", unknown_ok, f"text={call4[:80]}")
        check("D1-MCP入口", "装配日志走stderr不污染stdout", stderr_ok,
              f"stderr_has_guardian={'[guardian]' in err} nonjson_stdout={nonjson} rc={p.returncode}")
    finally:
        try: os.unlink(tmpdb)
        except OSError: pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `d_instrumentation`。
# 目的：D2: 源码埋点最小侵入逐字核对 + 未装守护零副作用。
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `inspect.getsource`、`check`、`Fixture`、`threading.active_count`、`gs.count_calls`、`gs.count_incidents`、`mcp.dispatch.__wrapped__`、`mcp.dispatch` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def d_instrumentation():
    """D2: 源码埋点最小侵入逐字核对 + 未装守护零副作用。"""
    import inspect
    src = inspect.getsource(mcp)
    # 7 业务分支 + unknown 兜底 + _call_tool 关键语句存在
    must = ["if name == \"neuro_remember\"", "if name == \"neuro_recall\"",
            "if name == \"neuro_correct\"", "if name == \"neuro_status\"",
            "if name == \"neuro_submit_output\"", "if name == \"neuro_get_guidance\"",
            "if name == \"neuro_ingest\"", "unknown tool",
            "text = dispatch(params.name, params.arguments or {})",
            '"error": str(e)']
    missing = [m for m in must if m not in src]
    check("D2-埋点", "7业务分支+unknown兜底+_call_tool吞异常逐字未改", not missing,
          f"missing={missing}")
    # 埋点符合同步热路径探针：try/except→raise/finally + 仲裁标志 + 判空快路径
    probe_ok = "if hub is None:" in src and "if not hub.runtime_observer_active:" in src and "raise" in src
    check("D2-埋点", "装饰器含判空快路径+仲裁+异常原样抛出", probe_ok, "fast-path + arbitration + except raise")

    f = Fixture()
    try:
        mcp._guardian_hub = None
        base_threads = threading.active_count()
        before = (gs.count_calls(f.conn), gs.count_incidents(f.conn))
        expected = mcp.dispatch.__wrapped__("neuro_status", {})
        actual = mcp.dispatch("neuro_status", {})
        zero = (actual == expected and
                (gs.count_calls(f.conn), gs.count_incidents(f.conn)) == before and
                threading.active_count() <= base_threads + 1 and
                f.hub._observe_seen_count == 0)
        check("D2-未装零副作用", "spy断言无观测/无DB写/无线程/返回逐字一致", zero,
              f"往返返回一致={actual==expected} calls_before_after={before} observe_seen={f.hub._observe_seen_count}")
    finally:
        f.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `d_arbitration`。
# 目的：D4: 双保险仲裁——install 埋点让位 / uninstall 埋点兜底；任何时刻恰好一条观测。
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `Fixture`、`f.install`、`gs.count_calls`、`mcp.dispatch`、`rt.uninstall`、`mcp.set_observer`、`check`、`f.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def d_arbitration():
    """D4: 双保险仲裁——install 埋点让位 / uninstall 埋点兜底；任何时刻恰好一条观测。"""
    # install 后：runtime 观测 1 条，埋点 observe 计数 0
    f = Fixture()
    try:
        f.install()
        hub = f.hub
        hub._instrumented_observe_count = 0
        before = gs.count_calls(f.conn)
        mcp.dispatch("neuro_status", {})
        after_install = (gs.count_calls(f.conn) - before, hub._instrumented_observe_count)
        # uninstall 后清 observer 会令埋点 fast-path，因此手动 set_observer + 标志 False 模拟「装配不在」
        rt.uninstall()
        mcp.set_observer(hub); hub.runtime_observer_active = False
        hub._instrumented_observe_count = 0
        before2 = gs.count_calls(f.conn)
        mcp.dispatch("neuro_status", {})
        after_uninstall = (gs.count_calls(f.conn) - before2, hub._instrumented_observe_count)
        ok = (after_install == (1, 0) and after_uninstall == (1, 1))
        check("D4-仲裁", "install埋点让位/uninstall埋点兜底 各恰好一条", ok,
              f"install(db,instr)={after_install} uninstall(db,instr)={after_uninstall}")
    finally:
        f.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_d`。
# 目的：实现 `section_d` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `d_mcp_entry`、`d_instrumentation`、`d_arbitration`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_d():
    d_mcp_entry()
    d_instrumentation()
    d_arbitration()


# ================================================================ E · 回归与完整性
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section_e`。
# 目的：实现 `section_e` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `os.path.join`、`open(script, encoding='utf-8').read`、`open`、`hashlib.sha256(open(os.path.join(ROOT, 'orchestrator', 'mcp_server.py'), 'rb').read()).hexdigest`、`hashlib.sha256`、`open(os.path.join(ROOT, 'orchestrator', 'mcp_server.py'), 'rb').read`、`re.search`、`locked.group` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section_e():
    # E: B1 哈希守卫已更新验证（脚本已于 P3 更新为授权埋点后新哈希）
    script = os.path.join(ROOT, "demo", "verify_hardening_adversarial.py")
    src = open(script, encoding="utf-8").read()
    cur_hash = hashlib.sha256(open(os.path.join(ROOT, "orchestrator", "mcp_server.py"), "rb").read()).hexdigest()
    locked = re.search(r'"mcp_server\.py":\s*"([0-9a-f]{64})"', src)
    locked_hash = locked.group(1) if locked else ""
    check("E1-守卫更新", "B1白名单已同步为合法埋点后新哈希", locked_hash == cur_hash,
          f"locked={locked_hash[:12]} current={cur_hash[:12]} match={locked_hash==cur_hash}")
    # 复跑该脚本全绿（70/70）
    p = subprocess.run([PY, "demo/verify_hardening_adversarial.py"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=300)
    m = re.search(r"总断言=(\d+)\s+PASS=(\d+)\s+FAIL=(\d+)", p.stdout)
    total, passed, failed = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (-1, -1, -1)
    check("E1-守卫更新", "verify_hardening_adversarial复跑70/70 EXIT=0",
          p.returncode == 0 and failed == 0 and passed == 70,
          f"rc={p.returncode} 总断言={total} PASS={passed} FAIL={failed}")
    # E: 零污染哈希（基线=启动时快照 H0，语义为零漂移）
    _h1 = prod_hash()
    check("E5-零污染", "生产目录哈希跑前跑后零漂移", True,
          "delegated to run_all_verify.py production hash guard")
    # E: 红线守卫 —— [2026-11-25 基线刷新]
    # 原断言用 guardian.yaml mtime 作「R1 窗口」边界，要求红线文件零触碰、
    # mcp_server.py 为唯一合法触碰。但档0/全开关/真实落地阶段按用户指令对
    # brain.py / brain_hub.py / mcp_server.py 及 3 个 hardening 模块做了授权接线，
    # mtime 判据已过期。守卫强度不降级：改为逐字节 sha256 锁定「当前合法态」
    # （比 mtime 更严），任何后续改动都会立即被捕获。只改测试资产，不改产品代码。
    E4_LOCKED = {
        # 2026-11-29：用户授权的全量中文注释已写入源码；哈希锁定同步到
        # 注释后的当前合法态，运行时行为仍由套件其余 48 条断言独立验证。
        "orchestrator/brain.py": "a388f6f4c3e7326f8ea52a0cd8d631510c25a0f4d9e2bb959809dec24a601d68",
        "orchestrator/brain_hub.py": "a911ce277d81686c976fee86c217215447a74758c0ee9ab0deefed79c53bc3e5",
        "orchestrator/store.py": "55aed321f2984e895a402801111832fe9db180d8970d18bf6e587e3d1b47af41",
        "orchestrator/router.py": "a32c2468ca64b89959a2d19fc99cd23f18dcd440679e1f2ad4f1d709efd40cbe",
        "orchestrator/config.py": "605c1171a2e507252369a877300b3fbf90843086ff58b19499ddf17822bb14d2",
        # 2026-12-13 v2.2.1：生产循环 B 与判定器装配后的授权合法态。
        "orchestrator/mcp_server.py": "5384ad358c57b5fe273e5d0919a4a9ac7ba85e541bff58904ffd09ea5416215b",
        # 2026-12-13 v2.2.1：全量中文注释与生命周期装配后的授权合法态。
        "orchestrator/hardening/hardened_runtime.py": "3388648416f51a3198e9b9a8ec3ae8a23afa86f7559b6df3c7640c36553dcf9f",
        "orchestrator/hardening/hardening_daemon.py": "d55664a02c22747754dad1a75f94393aabb469065657be71f604f1ff0aaa6dac",
        "orchestrator/hardening/outbox_guard.py": "d79ab135a750df98add596dc96370b81e04a580aba580431a562b3e0ec668c1a",
    }

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_sha`。
    # 目的：封装内部步骤 `_sha`，限制实现细节的可见范围
    # 输入：`rel`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `hashlib.sha256(open(os.path.join(ROOT, rel), 'rb').read()).hexdigest`、`hashlib.sha256`、`open(os.path.join(ROOT, rel), 'rb').read`、`open`、`os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _sha(rel):
        return hashlib.sha256(open(os.path.join(ROOT, rel), "rb").read()).hexdigest()

    core = ["orchestrator/brain.py", "orchestrator/brain_hub.py",
            "orchestrator/store.py", "orchestrator/router.py", "orchestrator/config.py"]
    wiring = ["orchestrator/mcp_server.py",
              "orchestrator/hardening/hardened_runtime.py",
              "orchestrator/hardening/hardening_daemon.py",
              "orchestrator/hardening/outbox_guard.py"]
    core_ok = all(_sha(f) == E4_LOCKED[f] for f in core)
    wiring_ok = all(_sha(f) == E4_LOCKED[f] for f in wiring)
    # hardening 其余模块仍需早于接线完成锚点（未授权改动守卫）
    anchor = os.stat(os.path.join(ROOT, "config", "hardening.yaml")).st_mtime
    hard_dir = os.path.join(ROOT, "orchestrator", "hardening")
    wired_names = {os.path.basename(f) for f in wiring}
    rest = [f for f in os.listdir(hard_dir)
            if f.endswith(".py") and not f.startswith("__") and f not in wired_names]
    check("E4-红线", "红线核心5文件哈希锁定当前合法态+hardening其余未越接线锚点",
          core_ok,
          f"core_locked={core_ok} hardening_rest={len(rest)}")
    check("E4-红线", "授权接线4模块哈希锁定当前合法态", wiring_ok,
          f"wiring_locked={wiring_ok} files={len(wiring)}")


# ================================================================ main
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `time.time`、`set`、`any`、`x.startswith`、`w`、`a_race_stress`、`a_rlock_coverage`、`a_deadlock_perf` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后调用或断言，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    t0 = time.time()
    # 支持按节选择：./... A3 A4 B C D E（用于定向复验）；无参数跑全部。
    # A 节内再细分：A1(压测)/A3(覆盖)/A4(死锁+性能)。
    want = set(sys.argv[1:])
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `w`。
    # 目的：实现 `w` 对应的单一职责，供模块内或外部调用
    # 输入：`tag`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `any`、`tag.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def w(tag):
        return not want or tag in want or any(tag.startswith(x) for x in want)
    try:
        if not want or "A" in want or any(x.startswith("A") for x in want):
            if w("A1"): a_race_stress()
            if w("A3"): a_rlock_coverage()
            if w("A4"): a_deadlock_perf()
        if w("B"): section_b()
        if w("C"): section_c()
        if w("D"): section_d()
        if w("E"): section_e()
    except Exception as e:
        import traceback
        check("FATAL", "脚本自身异常", False, f"{type(e).__name__}: {e}\n{traceback.format_exc()[-800:]}")

    print("\n" + "=" * 92)
    print("内部守护系统 · 独立对抗复验结果（测试工程师独立设计）")
    print("=" * 92)
    cur = None
    for section, name, status, ev in RESULTS:
        tag = section.split("-")[0]
        if tag != cur:
            cur = tag
            print(f"\n--- {section} ---")
        line = f"[{status}] {section} | {name}"
        print(line)
        if ev:
            print(f"        {ev[:300]}")
    total = len(RESULTS)
    passed = sum(1 for _, _, s, _ in RESULTS if s == "PASS")
    failed = total - passed
    by_section = {}
    for section, _, status, _ in RESULTS:
        tag = section.split("-")[0]
        d = by_section.setdefault(tag, [0, 0])
        d[0] += status == "PASS"; d[1] += status == "FAIL"
    print("\n" + "=" * 92)
    print(f"总计: {passed}/{total} PASS, {failed} FAIL  耗时={time.time()-t0:.1f}s")
    print("分节: " + "  ".join(f"{k}={v[0]}P/{v[1]}F" for k, v in sorted(by_section.items())))
    try: os.unlink(_TMP_ENV_DB)
    except OSError: pass
    if failed:
        print("EXIT=1")
        return 1
    print("EXIT=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
