"""内部守护系统（Guardian）R1 验收：43 条 AC-G*-n（标准库 unittest）。

唯一权威规格：02-design/内部守护系统-设计-R1修订.md §7。
零 Key / 零污染：全部使用 tempfile + 注入 conn + 固定时钟 + 注入 brain；
        生产 data/ 与 ~/.neuro-brain 哈希前后断言不变。
用法：.venv/bin/python demo/verify_guardian.py   （全 PASS 退出码 0，否则 1）
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：内部守护系统（Guardian）R1 验收：43 条 AC-G*-n（标准库 unittest）。 唯一权威规格：02-design/内部守护系统-设计-R1修订.md §7。 零 Key / 零污染：全部使用 tempfile + 注入 conn + 固定时钟 + 注入 brain； 生产 data/ 与 ~/.neuro-brain 哈希前后断言不变。 用法：.venv/bin/python demo/verify_guardian.py （全 PASS 退出码 0，否则
# 主要实现逻辑：先加载依赖与符号，定义 5 个类，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_ensure_aux`。
# 目的：封装内部步骤 `_ensure_aux`，限制实现细节的可见范围
# 输入：`conn`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `conn.executescript`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _ensure_aux(conn):
    conn.executescript(_AUX_DDL)
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FakeCfg`。
# 目的：注入 brain.cfg：全部引擎关闭（零 Key 降级），只读反射字段齐全。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `types.SimpleNamespace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class FakeCfg:
    """注入 brain.cfg：全部引擎关闭（零 Key 降级），只读反射字段齐全。"""

    enable_hindsight = False
    enable_lore = False
    enable_mos = False
    hindsight_url = ""
    lore_url = ""
    mos_url = ""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `degraded`。
    # 目的：实现 `degraded` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def degraded(self):
        return True

    fusion = types.SimpleNamespace(token_budget=1800)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `TestBrain`。
# 目的：注入 brain：确定性返回，不触碰任何真实引擎/生产库。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `FakeCfg`、`types.SimpleNamespace`、`threading.RLock`、`self.calls.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class TestBrain:
    """注入 brain：确定性返回，不触碰任何真实引擎/生产库。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`conn`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `FakeCfg`、`types.SimpleNamespace`、`threading.RLock`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, conn):
        self.cfg = FakeCfg()
        self.store = types.SimpleNamespace(conn=conn, _lock=threading.RLock())
        self.hub = types.SimpleNamespace(_need_human=[], _pending=[])
        self.calls = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `remember`。
    # 目的：实现 `remember` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`content`、额外关键字参数 `**kw`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.calls.append`、`types.SimpleNamespace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def remember(self, content, **kw):
        self.calls.append(("remember", content))
        return types.SimpleNamespace(__dict__={"status": "stored", "content": content})

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall`。
    # 目的：实现 `recall` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`、`top_k`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.calls.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall(self, query, top_k=None):
        self.calls.append(("recall", query))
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
        return {"total": 1, "degraded_mode": True, "engines": {}, "by_status": {},
                "by_type": {}, "db_path": ":test:"}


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
    def __init__(self):
        self.released = 0

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `acquire`。
    # 目的：实现 `acquire` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`blocking`，默认 `False`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def acquire(self, blocking=False):
        return False

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `release`。
    # 目的：实现 `release` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def release(self):
        self.released += 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Collector`。
# 目的：定义 `Collector` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `super().addSuccess`、`super`、`RESULTS.append`、`test.ac_id`、`super().addFailure`、`str(err[1]).splitlines`、`str`、`super().addError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class Collector(unittest.TextTestResult):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `addSuccess`。
    # 目的：实现 `addSuccess` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`test`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `super().addSuccess`、`super`、`RESULTS.append`、`test.ac_id`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def addSuccess(self, test):
        super().addSuccess(test)
        RESULTS.append((test.ac_id(), "PASS", ""))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `addFailure`。
    # 目的：实现 `addFailure` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`test`、`err`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `super().addFailure`、`super`、`RESULTS.append`、`test.ac_id`、`str(err[1]).splitlines`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def addFailure(self, test, err):
        super().addFailure(test, err)
        RESULTS.append((test.ac_id(), "FAIL", str(err[1]).splitlines()[0]))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `addError`。
    # 目的：实现 `addError` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`test`、`err`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `super().addError`、`super`、`RESULTS.append`、`test.ac_id`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def addError(self, test, err):
        super().addError(test, err)
        RESULTS.append((test.ac_id(), "ERROR", f"{err[0].__name__}: {err[1]}"))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `GuardianAC`。
# 目的：定义 `GuardianAC` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `getattr`、`self._testMethodName.replace('test_AC_', 'AC-').replace`、`self._testMethodName.replace`、`rt.uninstall`、`self.hub.stop`、`self.conn.close`、`os.unlink`、`tempfile.mktemp` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class GuardianAC(unittest.TestCase):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ac_id`。
    # 目的：实现 `ac_id` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `getattr`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ac_id(self):
        return getattr(self, "_ac_id", self._testMethodName)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `setUp`。
    # 目的：设置目标状态或配置值
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self._testMethodName.replace('test_AC_', 'AC-').replace`、`self._testMethodName.replace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `tearDown`。
    # 目的：实现 `tearDown` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `rt.uninstall`、`self.hub.stop`、`self.conn.close`、`os.unlink`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级，然后状态准备，然后条件分支，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `new_hub`。
    # 目的：实现 `new_hub` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `overrides`，默认 `None`、关键字参数 `brain`，默认 `None`、关键字参数 `aux`，默认 `False`、关键字参数 `fixed`，默认 `1000.0`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `tempfile.mktemp`、`self._tmps.append`、`sqlite3.connect`、`gs.create_tables`、`_ensure_aux`、`gcfg.load_config`、`float`、`TestBrain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `prod_guardian_snapshot`。
    # 目的：核对生产库中的守护稳定不变量，避免把正常并发心跳误判为污染。
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：只读连接生产库，读取完整性、表结构、守护键名与调用日志统计。
    # 实现：使用 schema SQL、PRAGMA 和键集合作为稳定指纹；不比较 heartbeat_at 等必然变化值。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def prod_guardian_snapshot(self):
        """只核对生产库中的守护状态。

        生产记忆库和知识库会由常驻服务持续写入，行内容和心跳时间必然变化。
        本测试的真实断言是：数据库完整、guard_* 表结构不变、guardian.*
        配置键集合不变，从而区分“测试误写/架构漂移”和“正常业务写入”。
        """
        db = os.path.join(ROOT, "data", "memory.db")
        if not os.path.exists(db):
            return None
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA query_only=ON")
            out = {"integrity": conn.execute("PRAGMA integrity_check").fetchone()[0]}
            for table in ("guard_call_log", "guard_incident", "guard_action_log"):
                try:
                    rows = conn.execute(
                        "SELECT name,type,sql FROM sqlite_master "
                        "WHERE name=? OR name LIKE ? ORDER BY name",
                        (table, table + "%")).fetchall()
                except sqlite3.OperationalError:
                    rows = []
                out[table] = [tuple(row) for row in rows]
            out["guardian_op_state_keys"] = [
                row[0]
                for row in conn.execute(
                    "SELECT key FROM op_state WHERE key LIKE 'guardian.%' ORDER BY key"
                ).fetchall()
            ]
            return out
        finally:
            conn.close()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ob`。
    # 目的：实现 `ob` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`tool`，默认 `'neuro_status'`、`args`，默认 `None`、`latency_ms`，默认 `5`、`outcome`，默认 `'ok'`、`exc`，默认 `None`、`source`，默认 `'runtime'`、`hub`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `h.enter_call`、`h.observe`、`h.exit_call`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ob(self, tool="neuro_status", args=None, latency_ms=5, outcome="ok",
           exc=None, source="runtime", hub=None):
        h = hub or self.hub
        tok = h.enter_call()
        try:
            h.observe(tool=tool, args=args or {}, latency_ms=latency_ms,
                      outcome=outcome, exc=exc, source=source)
        finally:
            h.exit_call(tok)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `install`。
    # 目的：实现 `install` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、额外关键字参数 `**kw`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `kw.setdefault`、`rt.install`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `inc_of`。
    # 目的：实现 `inc_of` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`subtype`、`kind`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.hub.incidents`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def inc_of(self, subtype, kind=None):
        items = self.hub.incidents(state="all", kind=kind or "all", limit=100)["items"]
        return [i for i in items if i["subtype"] == subtype]

    # ================= G0 装配与 fail-safe（4）=================

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G0_1_install_tools`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`list`、`self.install`、`self.assertTrue`、`isinstance`、`self.assertIn`、`self.assertEqual`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G0_2_exact_restore`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.install`、`self.assertIsNot`、`rt.uninstall`、`self.assertIs`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G0_2_exact_restore(self):
        self.new_hub()
        orig_dispatch = mcp.dispatch
        orig_tools = mcp.TOOLS
        self.install()
        self.assertIsNot(mcp.dispatch, orig_dispatch)
        rt.uninstall()
        self.assertIs(mcp.dispatch, orig_dispatch)
        self.assertIs(mcp.TOOLS, orig_tools)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G0_3_fail_safe`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`BadConn`、`self.install`、`self.assertFalse`、`self.assertEqual`、`self.assertIs`、`self.assertIsNotNone`、`mcp.dispatch` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G0_3_fail_safe(self):
        self.new_hub()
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
            # 类型：函数 `executescript`。
            # 目的：实现 `executescript` 对应的单一职责，供模块内或外部调用
            # 输入：实例自身、可变参数 `*a`、额外关键字参数 `**k`。
            # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
            # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
            # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
            # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G0_4_no_entry_zero_behavior`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.assertIsNone`、`self.assertEqual`、`len`、`mcp.dispatch.__wrapped__`、`mcp.dispatch`、`gs.count_calls`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G0_4_no_entry_zero_behavior(self):
        self.new_hub()
        self.assertIsNone(mcp._guardian_hub)
        self.assertEqual(len(mcp.TOOLS), 7)
        expected = mcp.dispatch.__wrapped__("neuro_status", {})
        self.assertEqual(mcp.dispatch("neuro_status", {}), expected)
        self.assertEqual(gs.count_calls(self.conn), 0)

    # ================= G1 监听（4）=================

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G1_1_one_log_per_call`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertEqual`、`gs.count_calls`、`self.conn.execute('SELECT tool,outcome,latency_ms,at FROM guard_call_log LIMIT 1').fetchone`、`self.conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G1_2_no_raw_args`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`'\n'.join`、`str`、`self.conn.execute('SELECT * FROM guard_call_log').fetchall`、`self.conn.execute`、`self.assertNotIn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G1_2_no_raw_args(self):
        self.new_hub()
        self.ob("neuro_remember", {"content": "sk-abcdef123456 敏感正文不应落库"})
        blob = "\n".join(str(r) for r in self.conn.execute(
            "SELECT * FROM guard_call_log").fetchall())
        self.assertNotIn("sk-abcdef", blob)
        self.assertNotIn("敏感正文", blob)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G1_3_ring_bound`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertLessEqual`、`gs.count_calls`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G1_3_ring_bound(self):
        self.new_hub(overrides={"observer.max_call_log": 3})
        for i in range(12):
            self.ob("neuro_status", {"i": i})
        self.assertLessEqual(gs.count_calls(self.conn), 3)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G1_4_memory_only`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`GuardianHub`、`self.ob`、`self.assertEqual`、`h.signals`、`self.assertIsNone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G1_4_memory_only(self):
        self.new_hub()
        h = GuardianHub(cfg=self.cfg, conn=None, now_fn=lambda: self.T[0],
                        brain=self.brain)
        self.ob("neuro_status", {}, hub=h)
        self.assertEqual(h.signals()["persistence"], "memory_only")
        self.assertIsNone(h.conn)

    # ================= G2 报错（4）=================

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G2_1_original_exception_incident`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`mcp.set_observer`、`self.assertRaises`、`mcp.dispatch`、`self.inc_of`、`self.assertTrue`、`self.assertEqual`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G2_1_original_exception_incident(self):
        self.new_hub()
        mcp.set_observer(self.hub)
        self.hub.runtime_observer_active = False
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `boom`。
        # 目的：实现 `boom` 对应的单一职责，供模块内或外部调用
        # 输入：可变参数 `*a`、额外关键字参数 `**k`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def boom(*a, **k):
            raise ValueError("bad thing sk-secret123")
        self.brain.remember = boom
        with self.assertRaises(ValueError):
            mcp.dispatch("neuro_remember", {"content": "whatever content"})
        errs = self.inc_of("error")
        self.assertTrue(errs)
        self.assertEqual(errs[0]["severity"], "warn")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G2_2_call_tool_semantics`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`mcp.set_observer`、`mcp.dispatch`、`self.fail`、`json.dumps`、`str`、`self.assertIn`、`self.assertTrue` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G2_2_call_tool_semantics(self):
        self.new_hub()
        mcp.set_observer(self.hub)
        self.hub.runtime_observer_active = False
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `boom`。
        # 目的：实现 `boom` 对应的单一职责，供模块内或外部调用
        # 输入：可变参数 `*a`、额外关键字参数 `**k`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G2_3_suppress_occurrences`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`ValueError`、`self.inc_of`、`self.assertEqual`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G2_3_suppress_occurrences(self):
        self.new_hub()
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same error"))
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same error"))
        errs = self.inc_of("error")
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0]["occurrences"], 2)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G2_4_redact_and_unknown`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`ValueError`、`self.inc_of`、`json.dumps`、`self.assertNotIn`、`self.assertTrue`、`self.assertEqual`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G3_1_b1_timeout`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`self.assertFalse`、`self.inc_of`、`self.assertTrue`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G3_1_b1_timeout(self):
        self.new_hub()
        self.ob("neuro_correct", {}, latency_ms=3500)
        self.assertFalse(self.inc_of("call_timeout"))
        self.ob("neuro_correct", {}, latency_ms=3500)
        self.assertTrue(self.inc_of("call_timeout"))
        self.new_hub()
        self.ob("neuro_correct", {}, latency_ms=4000)  # 旧 5000ms 边界值单次不触发
        self.assertFalse(self.inc_of("call_timeout"))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G3_2_b2_lock`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `AlwaysLocked`、`TestBrain`、`types.SimpleNamespace`、`self.new_hub`、`self.hub._probe_lock_once`、`self.assertFalse`、`self.inc_of`、`self.assertTrue` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G3_3_b3_outbox`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.conn.execute`、`self.conn.commit`、`self.hub.sample_signals`、`self.assertTrue`、`self.inc_of`、`self.assertFalse`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G3_4_b4_heartbeat_miss`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`gs.op_set`、`self.hub.sample_signals`、`self.assertTrue`、`self.inc_of`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G3_4_b4_heartbeat_miss(self):
        self.new_hub(aux=True)
        gs.op_set(self.conn, "guardian.heartbeat.last", 1000.0, now_fn=lambda: 1000.0)
        self.T[0] = 1025.0  # > 2.0 * 10s
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("heartbeat_miss"))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G3_5_b5_review_backlog`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.hub.sample_signals`、`self.assertFalse`、`self.inc_of`、`self.assertTrue`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G3_5_b5_review_backlog(self):
        self.new_hub(aux=True)
        self.brain.hub._need_human = [{"x": i} for i in range(35)]
        self.hub.sample_signals()
        self.assertFalse(self.inc_of("review_backlog"))
        self.hub.sample_signals()
        self.assertTrue(self.inc_of("review_backlog"))

    # ================= G4 循环（5）=================

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G4_1_l1_tool_repeat`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertFalse`、`self.inc_of`、`self.assertTrue`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G4_1_l1_tool_repeat(self):
        self.new_hub()
        for i in range(5):
            self.ob("neuro_correct", {"old_id": 1, "new_content": "same"})
        self.assertFalse(self.inc_of("tool_repeat"))
        self.ob("neuro_correct", {"old_id": 1, "new_content": "same"})
        self.assertTrue(self.inc_of("tool_repeat"))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G4_2_l4_duplicate_retry`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertFalse`、`self.inc_of`、`self.assertTrue`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G4_2_l4_duplicate_retry(self):
        self.new_hub()
        for i in range(2):
            self.ob("neuro_remember", {"content": "duplicate fact"})
        self.assertFalse(self.inc_of("duplicate_retry"))
        self.ob("neuro_remember", {"content": "duplicate fact"})
        self.assertTrue(self.inc_of("duplicate_retry"))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G4_3_l5_cycle`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`self.assertFalse`、`self.inc_of`、`self.assertTrue`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G4_4_l2_l3_insufficient_or_trigger`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.hub.sample_signals`、`self.hub.detector_coverage`、`self.assertEqual`、`self.assertFalse`、`self.inc_of`、`range`、`self.conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G4_5_fingerprint_suppress`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`ValueError`、`self.inc_of`、`self.assertEqual`、`len`、`set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G4_5_fingerprint_suppress(self):
        self.new_hub()
        for i in range(2):
            self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same"))
        self.ob("neuro_recall", {}, outcome="error", exc=ValueError("other"))
        errs = [i for i in self.inc_of("error")]
        self.assertEqual(len(errs), 2)
        self.assertEqual(len(set(i["fingerprint"] for i in errs)), 2)

    # ================= G5 工具入口 / 白名单 / 确认（6）=================

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_1_tools_list_11`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.install`、`self.assertEqual`、`len`、`isinstance`、`t.get`、`getattr`、`self.assertIsInstance` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G5_1_tools_list_11(self):
        self.new_hub()
        self.install()
        self.assertEqual(len(mcp.TOOLS), 11)
        for t in mcp.TOOLS:
            schema = (t.get("inputSchema") if isinstance(t, dict) else
                      getattr(t, "inputSchema", None) or getattr(t, "input_schema", None))
            self.assertIsInstance(json.dumps(schema), str)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_2_readonly_tools`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`counts`、`json.loads`、`json.dumps`、`gtools.handle_status`、`gtools.handle_incidents`、`gtools.handle_config` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G5_2_readonly_tools(self):
        self.new_hub(aux=True)
        self.ob("neuro_status", {})
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `counts`。
        # 目的：实现 `counts` 对应的单一职责，供模块内或外部调用
        # 输入：无显式参数。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `tuple`、`gs.count_calls`、`gs.count_incidents`、`self.conn.execute('SELECT COUNT(*) FROM guard_action_log').fetchone`、`self.conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def counts():
            return tuple(gs.count_calls(self.conn) for _ in [0]) + (
                gs.count_incidents(self.conn),
                self.conn.execute("SELECT COUNT(*) FROM guard_action_log").fetchone()[0])
        before = counts()
        json.loads(json.dumps(gtools.handle_status(self.hub, {})))
        json.loads(json.dumps(gtools.handle_incidents(self.hub, {})))
        json.loads(json.dumps(gtools.handle_config(self.hub, {})))
        self.assertEqual(counts(), before)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_3_config_rejects_write`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`json.loads`、`json.dumps`、`gtools.handle_config`、`self.assertEqual`、`r.get`、`self.assertIn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G5_3_config_rejects_write(self):
        self.new_hub()
        r = json.loads(json.dumps(gtools.handle_config(
            self.hub, {"set_threshold": {"loop.tool_repeat.threshold": 0}})))
        self.assertEqual(r.get("rejected"), "read_only_tool")
        self.assertIn("neuro_guard_action", r.get("note", ""))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_4_red_action_reject`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`self.conn.execute`、`json.loads`、`json.dumps`、`gtools.handle_action`、`self.assertEqual`、`r.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G5_4_red_action_reject(self):
        self.new_hub(aux=True)
        before = self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        r = json.loads(json.dumps(gtools.handle_action(
            self.hub, {"action": "purge_memories", "reason": "test"})))
        self.assertEqual(r.get("rejected"), "action_not_in_whitelist")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0], before)
        self.assertGreater(r["audit_id"], 0)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_5_two_step_confirm`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`json.loads`、`json.dumps`、`gtools.handle_action`、`dict`、`self.assertTrue`、`r1.get`、`self.assertEqual` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G5_6_audit_and_bounds`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`json.loads`、`json.dumps`、`gtools.handle_action`、`dict`、`self.assertEqual`、`r2.get`、`self.assertIsNone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G6_1_boundary_no_incident`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`range`、`self.hub.sample_signals`、`self.assertFalse`、`self.inc_of`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G6_1_boundary_no_incident(self):
        self.new_hub(aux=True)
        self.ob("neuro_correct", {}, latency_ms=4000)     # 单次慢查询
        for i in range(20):
            self.ob("neuro_recall", {"query": f"q{i}"})   # 合法高频（豁免）
        self.hub.sample_signals()
        self.assertFalse(self.inc_of("call_timeout"))
        self.assertFalse(self.inc_of("tool_repeat"))
        self.assertFalse(self.inc_of("outbox_backlog"))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G6_2_exempt_and_suppress`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertFalse`、`self.inc_of`、`ValueError`、`self.assertEqual`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G6_2_exempt_and_suppress(self):
        self.new_hub()
        for i in range(10):
            self.ob("neuro_status", {"i": i})   # loop_exempt
        self.assertFalse(self.inc_of("tool_repeat"))
        for i in range(2):
            self.ob("neuro_correct", {}, outcome="error", exc=ValueError("same"))
        self.assertEqual(len(self.inc_of("error")), 1)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G6_3_coverage_reflects_switches`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.hub.detector_coverage`、`self.assertFalse`、`self.assertTrue`、`self.assertEqual`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G7_1_prod_hash_stable`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.prod_guardian_snapshot`、`self.new_hub`、`range`、`self.ob`、`self.hub.sample_signals`、`self.assertEqual`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G7_1_prod_hash_stable(self):
        before = self.prod_guardian_snapshot()
        self.new_hub(aux=True)
        for i in range(20):
            self.ob("neuro_status", {"i": i})
        self.hub.sample_signals()
        self.assertEqual(self.prod_guardian_snapshot(), before)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G7_2_fixed_clock`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.ob`、`self.assertEqual`、`self.conn.execute('SELECT at FROM guard_call_log').fetchone`、`self.conn.execute`、`ValueError`、`self.inc_of`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G7_2_fixed_clock(self):
        self.new_hub()
        self.ob("neuro_status", {})
        self.assertEqual(
            self.conn.execute("SELECT at FROM guard_call_log").fetchone()[0], 1000.0)
        self.ob("neuro_correct", {}, outcome="error", exc=ValueError("x"))
        inc = self.inc_of("error")[0]
        self.assertEqual(inc["first_at"], 1000.0)
        self.assertEqual(inc["last_at"], 1000.0)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G7_3_no_key`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`json.loads`、`json.dumps`、`gtools.handle_status`、`self.assertEqual`、`self.assertFalse`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G7_3_no_key(self):
        self.new_hub()
        r = json.loads(json.dumps(gtools.handle_status(self.hub, {})))
        self.assertEqual(r["diagnosis_mode"], "mechanical_rules_only")
        self.assertFalse(r["llm_assisted"])

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G7_4_existing_7_tools_regression`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.assertEqual`、`mcp.dispatch`、`raw`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_1_dual_insurance_dedup`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.new_hub`、`self.install`、`mcp.dispatch`、`self.assertEqual`、`gs.count_calls`、`self.hub.enter_call`、`self.hub.observe`、`self.hub.exit_call`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G8_1_dual_insurance_dedup(self):
        self.new_hub()
        self.install()
        calls = {"n": 0}
        orig_observe = self.hub.observe
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `spy`。
        # 目的：实现 `spy` 对应的单一职责，供模块内或外部调用
        # 输入：额外关键字参数 `**kw`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `orig_observe`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_2_arbitration_switch`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`self.install`、`self.assertTrue`、`mcp.dispatch`、`self.assertEqual`、`rt.uninstall`、`mcp.set_observer`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_3_uninstalled_zero_behavior`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`threading.active_count`、`gs.count_calls`、`gs.count_incidents`、`mcp.dispatch.__wrapped__`、`self.assertEqual`、`mcp.dispatch`、`self.assertLessEqual`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G8_3_uninstalled_zero_behavior(self):
        self.new_hub()
        mcp._guardian_hub = None
        base_threads = threading.active_count()
        before = (gs.count_calls(self.conn), gs.count_incidents(self.conn))
        expected = mcp.dispatch.__wrapped__("neuro_status", {})
        self.assertEqual(mcp.dispatch("neuro_status", {}), expected)
        self.assertEqual((gs.count_calls(self.conn), gs.count_incidents(self.conn)), before)
        self.assertLessEqual(threading.active_count(), base_threads + 1)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_4_aggressive_thresholds`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertTrue`、`self.inc_of`、`self.hub._audit_available.update`、`self.conn.execute`、`self.conn.commit` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_5_thread_lifecycle`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`threading.active_count`、`self.install`、`dict`、`self.assertEqual`、`len`、`self.assertTrue`、`all` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G8_5_thread_lifecycle(self):
        self.new_hub()
        base = threading.active_count()
        self.install()
        threads = dict(self.hub._threads)
        # 2026-12-13 起后台线程统一收敛为一个 coordinator；heartbeat、探活、
        # 锁探测和采样由 coordinator 按节拍择机执行，跨 MCP 再用数据库租约
        # 保证只有一个主实例。这里验证物理线程不累积，逻辑任务仍完整上报。
        self.assertEqual(len(threads), 1)
        self.assertIn("coordinator", threads)
        self.assertTrue(all(t.daemon and t.is_alive() for t in threads.values()))
        logical = self.hub._threads_status()
        self.assertTrue(logical["coordinator"])
        self.assertGreaterEqual(threading.active_count(), base + 1)
        rt.uninstall()
        self.assertTrue(self.hub._stop.is_set())
        self.assertFalse(any(t.is_alive() for t in threads.values()))
        self.assertLessEqual(threading.active_count(), base + 1)
        # 重复 install/uninstall 无累积
        for _ in range(2):
            self.install()
            rt.uninstall()
        self.assertLessEqual(threading.active_count(), base + 1)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_6_thread_zero_pollution`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.prod_guardian_snapshot`、`self.new_hub`、`self.hub._probe_engines_once`、`self.assertEqual`、`self.hub.signals`、`threading.RLock`、`self.hub._probe_lock_once`、`self.assertFalse` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
    def test_AC_G8_6_thread_zero_pollution(self):
        before = self.prod_guardian_snapshot()
        self.new_hub(aux=True)
        orig_urlopen = gcore.urllib.request.urlopen
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `no_net`。
        # 目的：实现 `no_net` 对应的单一职责，供模块内或外部调用
        # 输入：可变参数 `*a`、额外关键字参数 `**k`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `self.fail`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_7_set_threshold_bounds`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`dict`、`json.loads`、`json.dumps`、`gtools.handle_action`、`self.assertEqual`、`r2.get`、`self.assertIsNone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `test_AC_G8_8_overhead_caps`。
    # 目的：验证一项明确的验收条件，并通过测试框架报告成功或失败
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `self.new_hub`、`range`、`self.ob`、`self.assertLessEqual`、`gs.count_calls`、`len`、`ValueError`、`gs.count_incidents` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把单个验收点拆成独立测试，失败边界清晰；相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `unittest.TestSuite`、`unittest.TestLoader`、`suite.addTests`、`loader.loadTestsFromTestCase`、`unittest.TextTestRunner`、`runner.run`、`print`、`sum` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后异常处理或降级，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
