"""用户资料入库功能 · 独立验收脚本（R1 §5，24 条用例 A1-A14 + B1-B5 + C1-C5）。

纪律（R1 §5 / D6）：
  - tempfile.mkdtemp 临时目录 + NEURO_DB_PATH 指向临时库 + kb_factory 指向临时 KB root；
    零污染生产 ~/.neuro-brain 与 data/knowledge-base（A11 快照校验）。
  - FIXED_NOW = 1_700_000_000.0：注入 now_fn 并 monkeypatch time.time（确定性可复现）。
  - 依赖注入：brain=NeuroBrain(Config(db_path=tmp))、kb_factory=临时 registry.make_brain、
    provenance_store 可替换；不触碰 mcp_server 全局 brain。
  - 逐条打印 PASS/FAIL + 证据，末尾 `X/Y PASS`；任一条失败退出码 1。

用法：.venv/bin/python demo/verify_user_ingest.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：用户资料入库功能 · 独立验收脚本（R1 §5，24 条用例 A1-A14 + B1-B5 + C1-C5）。 纪律（R1 §5 / D6）： - tempfile.mkdtemp 临时目录 + NEURO_DB_PATH 指向临时库 + kb_factory 指向临时 KB root； 零污染生产 ~/.neuro-brain 与 data/knowledge-base（A11 快照校验）。 - FIXED_NOW = 1_700_000_000.0：注入 now_fn 并
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 30 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import inspect
import json
import os
import sys
import tempfile
import time
import types
from dataclasses import asdict

# ---- 零污染：在任何 orchestrator import 之前，把生产默认路径全部重定向到临时目录 ----
_TMP_ROOT = tempfile.mkdtemp(prefix="neuro-ingest-verify-")
os.environ["NEURO_DB_PATH"] = os.path.join(_TMP_ROOT, "memory.db")
os.environ["NEURO_VAULT_PATH"] = os.path.join(_TMP_ROOT, "vault")
os.environ["NEURO_LIBRARY_ROOT"] = os.path.join(_TMP_ROOT, "kb")
for _k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[_k] = "0"

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PROJECT_ROOT)

FIXED_NOW = 1_700_000_000.0
_EIGHT = {"fact", "decision", "preference", "skill",
          "entity", "temporal", "summary", "feedback"}
_HOME_NEURO = os.path.expanduser("~/.neuro-brain")
_PROD_KB = os.path.join(_PROJECT_ROOT, "data", "knowledge-base")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_snapshot`。
# 目的：封装内部步骤 `_snapshot`，限制实现细节的可见范围
# 输入：`path`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `os.path.isdir`、`os.walk`、`os.path.join`、`os.path.relpath`、`open`、`hashlib.sha256(fh.read()).hexdigest`、`hashlib.sha256`、`fh.read`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _snapshot(path: str) -> dict:
    """生成生产目录的稳定文件 SHA-256 快照。

    输入：``path`` 为待检查目录。
    输出：相对路径到 SHA-256 的字典，用于比较测试前后是否发生归因于测试的修改。
    副作用：只读生产文件；不会打开或写入 SQLite 表。
    关键实现：跳过 ``.db-wal``、``.db-shm``、``.db-journal`` 三类 SQLite 瞬时伴随文件；
    它们由当前仍活跃的生产 scheduler/MCP 正常并发改写，不能作为测试污染证据；其余包括
    ``.db`` 主文件在内的全部文件仍逐字节校验。
    """
    out: dict = {}
    if not os.path.isdir(path):
        return out
    for root, _dirs, files in os.walk(path):
        for fname in files:
            # WAL/SHM/journal 是 SQLite 运行期共享文件，生产常驻写入会造成合法哈希漂移。
            if fname.endswith((".db-wal", ".db-shm", ".db-journal")):
                continue
            p = os.path.join(root, fname)
            rel = os.path.relpath(p, path)
            try:
                with open(p, "rb") as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                out[rel] = "READ_ERROR"
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `req`。
# 目的：实现 `req` 对应的单一职责，供模块内或外部调用
# 输入：`cond`、`msg`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `AssertionError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def req(cond, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Sandbox`。
# 目的：每个用例独立的临时库 + 临时 KB root + 固定时钟服务。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`os.path.join`、`Config`、`NeuroBrain`、`ProjectBrainRegistry.from_projects_yaml`、`self.registry.make_brain`、`UserIngestService`、`self.svc.ingest` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class Sandbox:
    """每个用例独立的临时库 + 临时 KB root + 固定时钟服务。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `tempfile.mkdtemp`、`os.path.join`、`Config`、`NeuroBrain`、`ProjectBrainRegistry.from_projects_yaml`、`self.registry.make_brain`、`UserIngestService`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=_TMP_ROOT)
        self.db = os.path.join(self.dir, "memory.db")
        self.kbroot = os.path.join(self.dir, "kb")
        from orchestrator.config import Config
        from orchestrator.brain import NeuroBrain
        from orchestrator.project_brain_registry import ProjectBrainRegistry
        from orchestrator.user_ingest import UserIngestService
        self.cfg = Config(db_path=self.db,
                          vault_path=os.path.join(self.dir, "vault"))
        self.brain = NeuroBrain(self.cfg)
        self.registry = ProjectBrainRegistry.from_projects_yaml(
            os.path.join(_PROJECT_ROOT, "config", "projects.yaml"),
            kb_root=self.kbroot, now_fn=lambda: FIXED_NOW)
        self.kb_factory = lambda slug: self.registry.make_brain(slug)
        self.svc = UserIngestService(self.brain, kb_factory=self.kb_factory,
                                     now_fn=lambda: FIXED_NOW)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ingest`。
    # 目的：实现 `ingest` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、额外关键字参数 `**kw`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self.svc.ingest`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ingest(self, **kw):
        return self.svc.ingest(**kw)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `prov_rows`。
    # 目的：实现 `prov_rows` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`mem_id`（int）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `ip.list_by_mem_id`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def prov_rows(self, mem_id: int) -> list[dict]:
        from orchestrator import ingest_provenance as ip
        return ip.list_by_mem_id(self.brain.store.conn, mem_id)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `prov_count`。
    # 目的：实现 `prov_count` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `self.brain.store.conn.execute('SELECT COUNT(*) FROM ingest_provenance').fetchone`、`self.brain.store.conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def prov_count(self) -> int:
        return self.brain.store.conn.execute(
            "SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]


_RESULTS: list[tuple[str, bool, str]] = []
_PROD_BEFORE: dict = {}
_PROD_BEFORE_KB: dict = {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：`case_id`（str）、`desc`（str）、`fn`。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `fn`、`_RESULTS.append`、`str`、`print`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run(case_id: str, desc: str, fn):
    try:
        evidence = fn() or ""
        _RESULTS.append((case_id, True, str(evidence)))
        print(f"[PASS] {case_id} {desc} :: {evidence}")
    except Exception as e:  # noqa: BLE001 - 验收脚本需捕获一切以逐条判定
        msg = f"{type(e).__name__}: {e}"
        _RESULTS.append((case_id, False, msg))
        print(f"[FAIL] {case_id} {desc} :: {msg}")


# ============================ A 组：原有 14 条 ============================

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a1`。
# 目的：实现 `a1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`len`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a1():
    sb = Sandbox()
    ack = sb.ingest(items=["用户决定缓存层采用一致性哈希，TTL 设为 30 分钟。"])
    req(ack.stored == 1, f"stored={ack.stored} != 1")
    req(len(ack.stored_ids) == 1, "stored_ids 为空")
    d = ack.details[0]
    req(d["mem_type"] in _EIGHT, f"mem_type={d['mem_type']} 非 8 类")
    req(bool(d["layers"]), "layers 为空")
    return f"stored=1 mem_type={d['mem_type']} layers={d['layers']}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a2`。
# 目的：实现 `a2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `open`、`os.path.join`、`f.read`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：上下文资源管理，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a2():
    with open(os.path.join(_PROJECT_ROOT, "AGENTS.md"), encoding="utf-8") as f:
        doc = f.read()
    req("6 个 MCP 工具" in doc, "标题缺『6 个 MCP 工具』")
    for tool in ("neuro_remember", "neuro_recall", "neuro_correct", "neuro_status",
                 "neuro_submit_output", "neuro_get_guidance"):
        req(f"`{tool}`" in doc, f"表格缺工具 {tool}")
    for token in ("帮我把这些存入库中", "neuro_ingest", "同时进两处",
                  "项目库", "ACCEPTED_DIRECT", "user_authoritative", "judge"):
        req(token in doc, f"新增段缺关键词 {token}")
    return "标题/表格 6 工具/新增段落词全部命中"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a3`。
# 目的：实现 `a3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`sb.brain.store.stats`、`sb.brain.store.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a3():
    sb = Sandbox()
    text = "用户决定缓存层采用一致性哈希，TTL 设为 30 分钟。"
    a = sb.ingest(items=[text])
    mid = a.stored_ids[0]
    req(sb.brain.store.stats()["total"] == 1, "首批后行数非 1")
    before = sb.brain.store.get(mid)["access_count"]
    b = sb.ingest(items=[text])
    req(b.duplicate == 1 and b.stored == 0, f"二批 duplicate={b.duplicate} stored={b.stored}")
    req(sb.brain.store.stats()["total"] == 1, "跨批去重后行数变化")
    after = sb.brain.store.get(mid)["access_count"]
    req(after > before, f"touch 未提升计数 {before}->{after}")
    return f"跨批 duplicate=1 行数=1 access {before}->{after}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a4`。
# 目的：实现 `a4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`sb.brain.store.stats`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a4():
    sb = Sandbox()
    ack = sb.ingest(items=[
        "用户决定把缓存层改为一致性哈希方案，超时时间设置为三十分钟。",
        "用户决定把缓存层改为一致性哈希方案，超时时间设置为三十秒钟。",
    ])
    req(ack.stored == 1 and ack.duplicate == 1,
        f"批内 stored={ack.stored} duplicate={ack.duplicate}")
    req(sb.brain.store.stats()["total"] == 1, "批内去重后库内非 1 行")
    return "批内 stored=1 duplicate=1 库内 1 行"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a5`。
# 目的：实现 `a5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`d.get`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a5():
    sb = Sandbox()
    ack = sb.ingest(items=["test", "嗯嗯", "  ", "  好的  "])
    req(ack.rejected == 4 and ack.stored == 0,
        f"rejected={ack.rejected} stored={ack.stored}")
    reasons = [d.get("reason", "") for d in ack.details]
    req(any("过短" in r or "噪音模式" in r for r in reasons), f"原因异常 {reasons}")
    return f"rejected=4 原因样例={reasons[:2]}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a6`。
# 目的：实现 `a6` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a6():
    sb = Sandbox()
    content = (
        "1. 用户决定把缓存层改为一致性哈希方案。\n"
        "2. 团队偏好使用 Redis 作为会话存储组件。\n"
        "3. 系统要求所有接口都必须走网关鉴权。\n"
        "4. 去年我们把单体服务拆分成七个模块。\n"
        "5. 不要再用旧版本的明文传输协议了。"
    )
    ack = sb.ingest(content=content)
    req(ack.total == 5, f"total={ack.total} != 5")
    req(ack.stored == 5, f"stored={ack.stored} != 5")
    for d in ack.details:
        req(d["mem_type"] in _EIGHT, f"类型异常 {d['mem_type']}")
    return f"total=5 stored=5 types={[d['mem_type'] for d in ack.details]}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a7`。
# 目的：实现 `a7` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`route_map.get`、`enabled.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a7():
    sb = Sandbox()
    ack = sb.ingest(items=[
        "我们决定采用一致性哈希作为缓存路由方案。",
        "我偏好用 VS Code 编辑 Python 代码。",
        "不要再用之前那套过时的缓存方案了。",
    ])
    got = [d["mem_type"] for d in ack.details]
    req(got == ["decision", "preference", "feedback"], f"分类={got}")
    route_map = sb.cfg.router.route_map
    enabled = sb.brain.router.enabled
    for d in ack.details:
        expected = [l for l in route_map.get(d["mem_type"], ["hindsight"])
                    if enabled.get(l, False)]
        req(d["layers"] == expected,
            f"{d['mem_type']} layers={d['layers']} != {expected}")
    return f"types={got} layers符合route_map"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a8`。
# 目的：实现 `a8` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`all`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a8():
    sb = Sandbox()
    ack = sb.ingest(items=[
        "缓存集群当前共有十二个节点在对外提供服务。",
        "订单服务的数据库读写分离已经配置完成。",
    ], mem_type="fact")
    req(ack.stored == 2, f"stored={ack.stored}")
    req(all(d["mem_type"] == "fact" for d in ack.details), "存在非 fact")
    return "两条均 fact"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a9`。
# 目的：实现 `a9` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`json.dumps`、`asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a9():
    sb = Sandbox()
    items = [
        "缓存集群部署了十二个节点用于分担读取压力。",
        "订单服务完成了数据库读写分离的改造工作。",
        "用户认证模块迁移到了统一的网关鉴权体系。",
        "日志采集改为异步批量上报以减少主链路延迟。",
        "配置中心新增了灰度发布的开关与回滚机制。",
        "搜索引擎的索引更新频率提升到了每分钟一次。",
    ]
    ack = sb.ingest(items=items, max_items=3)
    req(ack.stored == 3, f"stored={ack.stored}")
    req(ack.truncated == 3, f"truncated={ack.truncated}")
    blob = json.dumps(asdict(ack), ensure_ascii=False)
    for it in items:
        req(it not in blob, f"回执回传了正文全文: {it}")
    return "stored=3 truncated=3 回执无正文"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a10`。
# 目的：实现 `a10` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a10():
    sb = Sandbox()
    original = sb.brain.remember
    calls = {"n": 0}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `flaky`。
    # 目的：实现 `flaky` 对应的单一职责，供模块内或外部调用
    # 输入：可变参数 `*args`、额外关键字参数 `**kwargs`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `RuntimeError`、`original`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("注入的第2条失败")
        return original(*args, **kwargs)

    sb.brain.remember = flaky
    ack = sb.ingest(items=[
        "缓存集群部署了十二个节点用于分担读取压力。",
        "订单服务完成了数据库读写分离的改造工作。",
        "搜索引擎的索引更新频率提升到了每分钟一次。",
    ])
    req(ack.stored == 2, f"stored={ack.stored} != 2")
    req(any("[1]" in e for e in ack.errors), f"errors 缺索引 {ack.errors}")
    return "部分成功 stored=2 errors含[1]"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a11`。
# 目的：实现 `a11` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `_snapshot`、`req`、`sum`、`len`、`os.walk`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a11():
    after = _snapshot(_HOME_NEURO)
    after_kb = _snapshot(_PROD_KB)
    req(_PROD_BEFORE == after, "生产 ~/.neuro-brain 快照变化")
    req(_PROD_BEFORE_KB == after_kb, "生产 data/knowledge-base 快照变化")
    tmp_files = sum(len(files) for _, _, files in os.walk(_TMP_ROOT))
    req(tmp_files > 0, "临时目录无新文件")
    return f"生产两处稳定文件零变化（忽略 SQLite 瞬时 WAL/SHM）；临时目录文件数={tmp_files}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a12`。
# 目的：实现 `a12` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`req`、`sb.cfg.degraded`、`sb.ingest`、`all`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a12():
    sb = Sandbox()
    req(sb.cfg.degraded() is True, "非降级模式")
    ack = sb.ingest(items=["缓存集群部署了十二个节点用于分担读取压力。"])
    req(ack.stored == 1, f"stored={ack.stored}")
    req(ack.degraded is True, "ack.degraded 非 True")
    req(all("整体异常" not in e for e in ack.errors), f"errors={ack.errors}")
    return "零Key stored=1 degraded=True 无异常"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a13`。
# 目的：实现 `a13` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `getattr`、`t.get`、`req`、`len`、`Sandbox`、`mcp_server.dispatch`、`json.loads`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a13():
    from orchestrator import mcp_server
    names = [getattr(t, "name", None) or t.get("name") for t in mcp_server.TOOLS]
    req(len(names) == 7, f"工具数={len(names)} != 7")
    req("neuro_ingest" in names, "TOOLS 缺 neuro_ingest")
    # 注入临时 brain + 临时 kb_factory，避免触碰模块级生产 brain
    sb = Sandbox()
    old_brain, old_factory = mcp_server.brain, mcp_server._kb_factory
    mcp_server.brain = sb.brain
    mcp_server._kb_factory = sb.kb_factory
    try:
        text = mcp_server.dispatch(
            "neuro_ingest", {"items": ["缓存集群部署了十二个节点用于分担读取压力。"]})
    finally:
        mcp_server.brain, mcp_server._kb_factory = old_brain, old_factory
    payload = json.loads(text)
    for key in ("ok", "source", "project", "total", "stored", "duplicate", "rejected",
                "truncated", "stored_ids", "duplicate_ids", "details", "project_sync",
                "summary", "review", "provenance", "degraded", "errors", "at", "note"):
        req(key in payload, f"回执缺字段 {key}")
    return f"TOOLS=7 dispatch可达 字段齐全 stored={payload['stored']}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `a14`。
# 目的：实现 `a14` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def a14():
    sb = Sandbox()
    ack = sb.ingest(items=[
        "团队决定采用一致性哈希算法来做分布式缓存的分片路由",
        "团队决定采用一致性哈希算法来做分布式缓存的分片处理",
    ])
    req(ack.duplicate == 1 and ack.stored == 1,
        f"Jaccard后备未命中 duplicate={ack.duplicate}")
    return "Jaccard>=0.6 精确哈希不同 -> duplicate"


# ============================ B 组：Q2 新增 5 条 ============================

_PROJ = "api-microsaas-chrome"
_FACT = "用户决定缓存层采用一致性哈希，TTL 设为 30 分钟。"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_node_blob`。
# 目的：封装内部步骤 `_node_blob`，限制实现细节的可见范围
# 输入：`sb`、`node_id`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `os.walk`、`f.endswith`、`open`、`os.path.join`、`json.load`、`data.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _node_blob(sb, node_id: str) -> dict:
    for root, _dirs, files in os.walk(sb.kbroot):
        for f in files:
            if not f.endswith(".node.json"):
                continue
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("node_id") == node_id:
                return data
    return {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b1`。
# 目的：实现 `b1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`bool`、`_node_blob`、`str(node.get('source_url', '')).startswith`、`str`、`node.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b1():
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    req(ack.project_sync["status"] == "stored", f"status={ack.project_sync['status']}")
    req(bool(ack.project_sync["node_ids"]), "node_ids 为空")
    req(ack.project_sync["source_kind"] == "user", "source_kind 非 user")
    node = _node_blob(sb, ack.project_sync["node_ids"][0])
    req(bool(node), "临时 kb_root 未找到 .node.json")
    req(str(node.get("source_url", "")).startswith("user://ingest/"),
        f"source_url={node.get('source_url')}")
    req("output-" not in str(node.get("source_url", "")), "source_url 伪装成 output-*")
    return f"node={ack.project_sync['node_ids'][0]} source_url={node['source_url']}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b2`。
# 目的：实现 `b2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`types.ModuleType`、`sys.modules.get`、`sb.ingest`、`sys.modules.pop`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b2():
    sb = Sandbox()
    r = ack = None
    guard = types.ModuleType("orchestrator.output_bridge")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_Boom`。
    # 目的：定义 `_Boom` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `AssertionError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _Boom:
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `__init__`。
        # 目的：初始化对象依赖、内部状态和运行所需资源
        # 输入：实例自身、可变参数 `*a`、额外关键字参数 `**k`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `AssertionError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
        def __init__(self, *a, **k):
            raise AssertionError("OutputBridge 被构造")

    guard.OutputBridge = _Boom
    old = sys.modules.get("orchestrator.output_bridge")
    sys.modules["orchestrator.output_bridge"] = guard
    try:
        ack = sb.ingest(items=[_FACT], project=_PROJ)
    finally:
        if old is not None:
            sys.modules["orchestrator.output_bridge"] = old
        else:
            sys.modules.pop("orchestrator.output_bridge", None)
    rev = ack.review
    req(rev["decision"] == "ACCEPTED_DIRECT", f"decision={rev['decision']}")
    req(rev["reviewer"] == "user_authoritative", f"reviewer={rev['reviewer']}")
    req(rev["pending_id"] is None and rev["pending_count"] == 0, "待审队列被写入")
    req(ack.stored == 1, "OutputBridge guard 下入库失败")
    return "ACCEPTED_DIRECT 免审未触发 OutputBridge 未入队"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b3`。
# 目的：实现 `b3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`' '.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b3():
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT])
    req(ack.stored == 1, "通用库未写")
    req(ack.project_sync["status"] == "deferred", f"status={ack.project_sync['status']}")
    req(ack.summary["status"] == "skipped", f"summary={ack.summary['status']}")
    blob = " ".join(ack.errors) + ack.note
    req("请传 project" in blob, f"缺提示 {blob}")
    return "通用库stored=1 project_sync=deferred 有提示不硬失败"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b4`。
# 目的：实现 `b4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`all`、`getattr`、`UserIngestService`、`_FakePBrain`、`svc.ingest`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b4():
    sb = Sandbox()
    ok_ack = sb.ingest(items=[_FACT], project=_PROJ)
    req(all(getattr(ok_ack, k) for k in ("project_sync", "summary", "review")), "三向段有空")
    req(ok_ack.summary["status"] in ("done", "skipped"),
        f"summary.status={ok_ack.summary['status']}")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_Clip`。
    # 目的：定义 `_Clip` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _Clip:
        ok = True
        node_id = "fake-node"
        error = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_Mgr`。
    # 目的：定义 `_Mgr` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _Mgr:
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `distill`。
        # 目的：实现 `distill` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身、`node_id`、关键字参数 `now`，默认 `None`、关键字参数 `force`，默认 `False`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def distill(self, node_id, *, now=None, force=False):
            raise RuntimeError("distill 注入失败")

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_Spec`。
    # 目的：定义 `_Spec` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _Spec:
        folder_node_id = _PROJ

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_FakePBrain`。
    # 目的：定义 `_FakePBrain` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `_Spec`、`_Mgr`、`_Clip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _FakePBrain:
        spec = _Spec()
        manager = _Mgr()

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `promote`。
        # 目的：实现 `promote` 对应的单一职责，供模块内或外部调用
        # 输入：实例自身、`content`、关键字参数 `target_folder`、关键字参数 `source_url`，默认 `None`。
        # 输出：无显式返回注解；具体结果由 `return` 语句决定。
        # 副作用：函数体直接调用 `_Clip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：返回结果；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def promote(self, content, *, target_folder, source_url=None):
            return _Clip()

    sb2 = Sandbox()
    from orchestrator.user_ingest import UserIngestService
    svc = UserIngestService(sb2.brain, kb_factory=lambda slug: _FakePBrain(),
                            now_fn=lambda: FIXED_NOW)
    bad = svc.ingest(items=[_FACT], project=_PROJ)
    req(bad.summary["failed"] == 1, f"summary.failed={bad.summary['failed']}")
    req(bad.ok is False, "摘要缺段时 ok 伪真")
    return "三向齐全；distill失败->summary.failed=1 ok=False"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_count_node_id`。
# 目的：统计正文中 node_id 精确等于给定值的 .node.json 物理文件数（排除摘要节点）。
# 输入：`sb`、`node_id`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `os.walk`、`f.endswith`、`open`、`os.path.join`、`json.load`、`data.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _count_node_id(sb, node_id: str) -> int:
    """统计正文中 node_id 精确等于给定值的 .node.json 物理文件数（排除摘要节点）。"""
    n = 0
    for root, _dirs, files in os.walk(sb.kbroot):
        for f in files:
            if not f.endswith(".node.json"):
                continue
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                try:
                    data = json.load(fh)
                except ValueError:
                    continue
            if data.get("node_id") == node_id:
                n += 1
    return n


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `b5`。
# 目的：实现 `b5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`_count_node_id`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def b5():
    sb = Sandbox()
    a = sb.ingest(items=[_FACT], project=_PROJ)
    nid1 = a.project_sync["node_ids"][0]
    n1 = _count_node_id(sb, nid1)
    b = sb.ingest(items=[_FACT], project=_PROJ)
    req(b.duplicate == 1, f"二批 duplicate={b.duplicate}")
    req(b.project_sync["node_ids"] == [nid1], "幂等 node_id 不一致")
    n2 = _count_node_id(sb, nid1)
    req(n1 == n2 and n1 >= 1, f"项目库同 node_id 文件数变化 {n1}->{n2}")
    return f"duplicate=1 node_id幂等={nid1} 同节点文件数={n1}未增"


# ============================ C 组：Q4 新增 5 条 ============================

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c1`。
# 目的：实现 `c1` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`sb.prov_rows`、`req`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c1():
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    mid = ack.stored_ids[0]
    rows = sb.prov_rows(mid)
    req(len(rows) == 1, f"行数={len(rows)}")
    row = rows[0]
    req(row["mem_id"] == mid, "mem_id 不符")
    req(row["source"] == "user", f"source={row['source']}")
    req(row["at"] == FIXED_NOW, f"at={row['at']}")
    req(row["sync_status"] == ack.project_sync["status"],
        f"sync_status={row['sync_status']} vs {ack.project_sync['status']}")
    req(row["kb_node_id"] == ack.project_sync["node_ids"][0], "kb_node_id 不符")
    return f"1行 mem_id={mid} sync={row['sync_status']} at={row['at']}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c2`。
# 目的：实现 `c2` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`sb.ingest`、`req`、`sb.prov_rows`、`len`、`all`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c2():
    sb = Sandbox()
    a = sb.ingest(items=[_FACT])
    mid = a.stored_ids[0]
    b = sb.ingest(items=[_FACT])
    req(b.duplicate == 1, f"二批 duplicate={b.duplicate}")
    rows = sb.prov_rows(mid)
    req(len(rows) == 2, f"append-only 行数={len(rows)} != 2")
    req(all(r["mem_id"] == mid for r in rows), "duplicate 未记原 id")
    return f"2行均记原id={mid} append-only"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c3`。
# 目的：实现 `c3` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`ip.create_tables`、`sb.prov_count`、`sb.ingest`、`req`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c3():
    sb = Sandbox()
    # ingest 启动即幂等建表；先建表再取基线，确保 rejected 前后表都存在
    from orchestrator import ingest_provenance as ip
    ip.create_tables(sb.brain.store.conn)
    before = sb.prov_count()
    ack = sb.ingest(items=["test"])
    after = sb.prov_count()
    req(ack.rejected == 1, f"rejected={ack.rejected}")
    req(after == before, f"表行数变化 {before}->{after}")
    req(ack.provenance["skipped"] == 1, f"skipped={ack.provenance['skipped']}")
    return f"rejected=1 表行数不变({before}) skipped=1"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c4`。
# 目的：实现 `c4` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `inspect.signature`、`req`、`Sandbox`、`sb.ingest`、`sb.brain.store.get`、`sb.brain.store.conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c4():
    from orchestrator.brain import NeuroBrain
    from orchestrator import store
    params = inspect.signature(NeuroBrain.remember).parameters
    req("meta" not in params, "remember 签名含 meta")
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT])
    row = sb.brain.store.get(ack.stored_ids[0])
    req(row["meta"] == "{}", f"既有 meta 被污染: {row['meta']}")
    names = [r[0] for r in sb.brain.store.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    req("ingest_provenance" in names, "独立表未建")
    req("ingest_provenance" not in store.SCHEMA, "store.SCHEMA 被并入新表")
    req("CREATE TABLE IF NOT EXISTS memories" in store.SCHEMA, "memories DDL 丢失")
    return "remember无meta meta='{}' 独立表存在 store.SCHEMA未变"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `c5`。
# 目的：实现 `c5` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Sandbox`、`UserIngestService`、`_FailingProv`、`svc.ingest`、`req`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def c5():
    sb = Sandbox()

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `_FailingProv`。
    # 目的：定义 `_FailingProv` 的数据结构、服务边界或对象行为
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class _FailingProv:
        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `create_tables`。
        # 目的：创建新对象、目录、记录或运行环境
        # 输入：实例自身、`conn`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def create_tables(self, conn):
            pass

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `write`。
        # 目的：写入目标结构或持久化载体
        # 输入：实例自身、`conn`、额外关键字参数 `**kw`。
        # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
        # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def write(self, conn, **kw):
            raise RuntimeError("注入的 provenance 写失败")

    from orchestrator.user_ingest import UserIngestService
    svc = UserIngestService(sb.brain, kb_factory=sb.kb_factory,
                            provenance_store=_FailingProv(), now_fn=lambda: FIXED_NOW)
    ack = svc.ingest(items=[_FACT])
    req(ack.stored == 1, f"主写入被破坏 stored={ack.stored}")
    req(ack.provenance["failed"] == 1, f"failed={ack.provenance['failed']}")
    req(ack.provenance["status"] == "partial", f"status={ack.provenance['status']}")
    req(any("provenance 写入失败" in e for e in ack.errors), f"errors={ack.errors}")
    return "主写入保留 provenance.failed=1 partial 不抛异常"


# ============================== 主流程 ==============================

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `_snapshot`、`print`、`run`、`req`、`fn`、`_RESULTS.append`、`str`、`sum` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    global _PROD_BEFORE, _PROD_BEFORE_KB
    _PROD_BEFORE = _snapshot(_HOME_NEURO)
    _PROD_BEFORE_KB = _snapshot(_PROD_KB)

    # 固定时钟：注入 now_fn 已覆盖服务层；此处 monkeypatch time.time 使 store 时间戳也可复现
    orig_time = time.time
    time.time = lambda: FIXED_NOW
    try:
        cases = [
            ("A1", "正常入库", a1), ("A2", "意图/文档", a2), ("A3", "跨批重复", a3),
            ("A4", "批内重复", a4), ("A5", "噪音拦截", a5), ("A6", "批量拆条", a6),
            ("A7", "分类分层", a7), ("A8", "指定类型", a8), ("A9", "控token", a9),
            ("A10", "失败降级", a10), ("A11", "零污染", a11), ("A12", "零Key降级", a12),
            ("A13", "分流/契约", a13), ("A14", "Jaccard后备", a14),
            ("B1", "项目库落点", b1), ("B2", "免审不入队", b2), ("B3", "缺省project降级", b3),
            ("B4", "三向回执齐全", b4), ("B5", "项目库幂等", b5),
            ("C1", "provenance持久化", c1), ("C2", "duplicate记原id", c2),
            ("C3", "rejected不写", c3), ("C4", "不破坏既有签名", c4),
            ("C5", "provenance失败降级", c5),
        ]
        print("=" * 72)
        for cid, desc, fn in cases:
            run(cid, desc, fn)
    finally:
        time.time = orig_time

    _PROD_AFTER = _snapshot(_HOME_NEURO)
    _PROD_AFTER_KB = _snapshot(_PROD_KB)
    print("=" * 72)
    for cid, desc, fn in [("A11b", "生产目录运行前后复核", lambda: (
        req(_PROD_BEFORE == _PROD_AFTER, "~/.neuro-brain 稳定文件变化")
        or req(_PROD_BEFORE_KB == _PROD_AFTER_KB, "data/knowledge-base 变化")
        or "两处生产目录字节一致"))]:
        # 该复核不额外计入 Y，仅作为 A11 的终局确认输出
        try:
            print(f"[INFO] {cid} {desc} :: {fn()}")
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] {cid} {desc} :: {e}")
            _RESULTS.append((cid, False, str(e)))

    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    total = len(_RESULTS)
    print("=" * 72)
    print(f"==== {passed}/{total} PASS ====")
    return 0 if passed == total and total == 24 else 1


if __name__ == "__main__":
    sys.exit(main())
