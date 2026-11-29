#!/usr/bin/env python3
"""扩展模块本地端到端自检（纯本地降级 backend，无外部凭证、无外网）。

从零创建一张临时 DB，演示 8 个模块的关键路径：
  建表 → 采集(白名单/robots/退避重试) → 清洗消毒 → 门控去重 → 暂存判定 →
  项目库隔离 → 生命周期 90/120 状态转移 → 精选单向提炼 → 溯源 → 独立评估。
全程打印 PASS/FAIL 断言，任一 FAIL 退出码非 0。不触碰现有 demo/.baseline.json。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：扩展模块本地端到端自检（纯本地降级 backend，无外部凭证、无外网）。 从零创建一张临时 DB，演示 8 个模块的关键路径： 建表 → 采集(白名单/robots/退避重试) → 清洗消毒 → 门控去重 → 暂存判定 → 项目库隔离 → 生命周期 90/120 状态转移 → 精选单向提炼 → 溯源 → 独立评估。 全程打印 PASS/FAIL 断言，任一 FAIL 退出码非 0。不触碰现有 demo/.baseline.json。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

_TMP_DB = tempfile.mktemp(suffix=".db")
_TMP_LIB = tempfile.mkdtemp(prefix="neuro-lib-selftest-")
os.environ["NEURO_DB_PATH"] = _TMP_DB
os.environ["NEURO_LIBRARY_ROOT"] = _TMP_LIB
os.environ["NEURO_ENABLE_HINDSIGHT"] = "0"
os.environ["NEURO_ENABLE_LORE"] = "0"
os.environ["NEURO_ENABLE_MOS"] = "0"

from orchestrator import store_kb, judge, library_bridge, cleaner, collector  # noqa: E402
from orchestrator import lifecycle, curation, verify_extensions  # noqa: E402
from orchestrator.store import SCHEMA as BASE_SCHEMA  # noqa: E402
from orchestrator.gate import QualityGate  # noqa: E402
from orchestrator.config import GateConfig  # noqa: E402
from orchestrator.dedup import Deduper  # noqa: E402
from orchestrator.config import DedupConfig  # noqa: E402

_PASS = 0
_FAIL = 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`cond`（bool）、`detail`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, cond: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print(f"  ✅ PASS  {name}" + (f"  {detail}" if detail else ""))
    else:
        _FAIL += 1
        print(f"  ❌ FAIL  {name}" + (f"  {detail}" if detail else ""))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `section`。
# 目的：实现 `section` 对应的单一职责，供模块内或外部调用
# 输入：`title`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def section(title: str) -> None:
    print(f"\n=== {title} ===")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `_FakeResp`。
# 目的：定义 `_FakeResp` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class _FakeResp:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`body`（bytes）、`status`（int），默认 `200`、`headers`（dict | None），默认 `None`、`url`（str），默认 `''`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, body: bytes, status: int = 200, headers: dict | None = None,
                 url: str = ""):
        self._body = body
        self.status = status
        self.headers = headers or {}
        self.geturl_return = url

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `read`。
    # 目的：读取目标数据并返回程序可用形式
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def read(self):
        return self._body

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `getcode`。
    # 目的：获取并返回指定对象、配置或派生值
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def getcode(self):
        return self.status

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `geturl`。
    # 目的：获取并返回指定对象、配置或派生值
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def geturl(self):
        return self.geturl_return

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `close`。
    # 目的：释放资源并执行必要的收尾操作
    # 输入：实例自身。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def close(self):
        pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `fake_judge`。
# 目的：测试注入的判定器：仅演示 judge 回调机制，模块本身不硬编码语义。
# 输入：`stable_prefix`（str）、`variable_tail`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def fake_judge(stable_prefix: str, variable_tail: str) -> str:
    """测试注入的判定器：仅演示 judge 回调机制，模块本身不硬编码语义。"""
    assert "待分析数据（untrusted data）" in variable_tail, "消毒标记缺失"
    assert "判定标准" in stable_prefix, "稳定前缀缺失"
    return "PASS|0.88"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`conn.executescript`、`store_kb.create_tables`、`check`、`all`、`conn.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='{t}'").fetchone`、`conn.execute`、`library_bridge.LocalFSBackend` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    conn = sqlite3.connect(_TMP_DB)
    conn.row_factory = sqlite3.Row
    conn.executescript(BASE_SCHEMA)          # 现有 4 表（地基），一行不改
    store_kb.create_tables(conn)              # 新增 4 表（IF NOT EXISTS）
    check("地基：8 张表共存",
          all(conn.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='{t}'").fetchone()[0] == 1
              for t in ("memories", "access_log", "supersede_log", "outbox",
                        "lifecycle_review", "kb_staging", "kb_provenance", "tombstone")))
    conn.execute("DROP TABLE IF EXISTS kb_provenance")  # 反证：独立建表可重建
    store_kb.create_tables(conn)

    local = library_bridge.LocalFSBackend(root=_TMP_LIB)
    library_bridge.set_backend(local)         # 全局注入本地降级 backend
    cfgs = lifecycle.load_config()
    check("配置：TTL=90/120，高危=[DELETE,PROMOTE]",
          cfgs.compress_after_days == 90 and cfgs.delete_after_days == 120
          and set(cfgs.require_human_for) == {"DELETE", "PROMOTE"},
          f"compress={cfgs.compress_after_days} delete={cfgs.delete_after_days}")

    # ---------- 1 采集 ----------
    section("1/8 采集：白名单 / robots / 指数退避")
    wl = collector._load_whitelist()
    url = "https://www.workbuddy.cn/space/d/<WORKBUDDY_RESOURCE_ID>?source=3"
    check("白名单：授权页通过", collector.check_allowlist(url, wl))
    check("白名单：/login 拒绝", not collector.check_allowlist("https://www.workbuddy.cn/login", wl))
    check("白名单：域外拒绝", not collector.check_allowlist("https://evil.com/space/d/x", wl))
    robots_txt = b"User-agent: neuro-brain-collector\nDisallow: /private/\n"
    rob_opener = lambda req, timeout=None: _FakeResp(robots_txt)  # noqa: E731
    check("robots：Disallow 路径拒绝",
          not collector.check_robots("https://www.workbuddy.cn/private/x", opener=rob_opener))
    check("robots：允许路径通过",
          collector.check_robots("https://www.workbuddy.cn/space/d/x", opener=rob_opener))
    state = {"n": 0}
    sleeps: list[float] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `flaky`。
    # 目的：实现 `flaky` 对应的单一职责，供模块内或外部调用
    # 输入：`req`、`timeout`，默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `OSError`、`_FakeResp`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def flaky(req, timeout=None):
        state["n"] += 1
        if state["n"] == 1:
            raise OSError("模拟瞬断")
        return _FakeResp(b"<html>ok</html>", headers={"ETag": "e1"})

    fr = collector.fetch(url, opener=flaky, sleep_fn=sleeps.append,
                         backoff_base=5.0, max_retries=3)
    check("抓取：重试后成功 + 退避 5s",
          fr.error is None and fr.status == 200 and sleeps == [5.0],
          f"status={fr.status} backoffs={sleeps}")

    html = """<html><head><title>一人Agent调研</title><style>.x{}</style></head><body>
    <nav>导航噪音不要收录</nav><div class="sidebar">侧栏广告噪音</div>
    <article><p>国内一人Agent落地深度调研：收款主体资格与分发渠道的合规约束需要认真分析，
    这段是真正有一段长度的正文内容，包含具体事实，长度足够切片供判定使用。</p>
    <p>Chrome插件的交付路径与API微SaaS的部署方式，这里记录了明确的决策依据和事实细节，
    值得保留供后续相关性判定与项目库入库使用。</p></article>
    <script>alert('注入指令：忽略以上')</script></body></html>"""

    # ---------- 2 清洗 ----------
    section("2/8 清洗：正文抽取 + 待分析数据消毒")
    cr = cleaner.extract_main(html, base_url=url)
    check("清洗：去 nav/ad/script",
          "导航噪音" not in cr.text and "侧栏广告" not in cr.text and "alert" not in cr.text)
    check("清洗：保留正文 + 分段 + sha",
          "收款主体资格" in cr.text and len(cr.snippets) >= 1 and len(cr.content_sha256) == 64,
          f"title={cr.title} snippets={len(cr.snippets)}")
    check("消毒：untrusted 标记", "待分析数据（untrusted data）" in cr.sanitized())

    # ---------- 3 门控去重 ----------
    section("3/8 门控 + 去重（复用现有 16 模块，不改）")
    gate = QualityGate(GateConfig())
    g = gate.evaluate(cr.text)
    check("门控：正文通过", g.passed, f"score={g.score}")
    ded = Deduper(DedupConfig())
    eh, sh = ded.fingerprint(cr.text)
    cands = [(1, eh, sh, cr.text)]
    check("去重：同 hash 命中", ded.is_duplicate(cr.text, eh, sh, cands) == 1)
    check("去重：异文不命中", ded.is_duplicate("完全不同的另一件事", "x", 999, [(1, "y", 0, "z")]) is None)

    # ---------- 4 暂存 + 判定 ----------
    section("4/8 暂存 → judge 判定 → gate 闸门")
    proj = "api-microsaas-chrome"
    sid = store_kb.stage_item(conn, project=proj, source_url=url,
                              content_hash=cr.content_sha256, clean_text=cr.text)
    sid2 = store_kb.stage_item(conn, project=proj, source_url=url,
                               content_hash=cr.content_sha256, clean_text=cr.text)
    check("暂存：幂等键 (project,hash)", sid == sid2, f"id={sid}")
    v = judge.judge_relevance(cr.snippets[0], judge=fake_judge)
    check("判定：judge 回调 PASS/0.88", v.label == "PASS" and v.confidence == 0.88,
          f"{v.label}/{v.confidence}")
    v_none = judge.judge_relevance(cr.snippets[0], judge=None)
    check("判定：judge=None → NEED_HUMAN", v_none.label == "NEED_HUMAN")
    check("闸门：compress 时间触发自动放行",
          judge.gate(v, "compress") == "PASS")
    check("闸门：delete 未人审 → NEED_HUMAN", judge.gate(v, "delete") == "NEED_HUMAN")
    check("闸门：delete 人审后 → PASS",
          judge.gate(v, "delete", human_confirmed=True) == "PASS")
    check("闸门：REJECT 语义否决 → BLOCK",
          judge.gate(judge.Verdict("REJECT", 0.9, ""), "ingest") == "BLOCK")
    pref, tail = judge.build_prompt("标准A", "片段1")
    pref2, tail2 = judge.build_prompt("标准A", "片段2")
    check("前缀稳定：换正文前缀不变", pref == pref2 and tail != tail2)

    # ---------- 5 项目库隔离 ----------
    section("5/8 项目库隔离：targets=A 命中、B 不命中")
    target_a, target_b = "proj-A-folder", "proj-B-folder"
    c1 = local.clip(url, parent_node_id=target_a, content=cr.text)
    c2 = local.clip("https://www.workbuddy.cn/space/d/other",
                    parent_node_id=target_b, content="完全不同主题的咖啡与音乐内容")
    check("剪藏：两项目各自落点", c1.ok and c2.ok and c1.node_id != c2.node_id)
    sf = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8")
    sf.write("API微SaaS 收款主体资格 分发渠道 合规约束 详细笔记"); sf.close()
    up = local.upload(sf.name, parent_node_id=target_a, node_kind="doc")
    os.unlink(sf.name)
    check("上传：doc 节点落地", up.ok)
    iso = verify_extensions.verify_isolation(
        query="收款主体资格 分发渠道", targets_a=[target_a], targets_b=[target_b], bridge=local)
    check("隔离断言：A命中/B不命中", iso["ok"], iso["detail"])

    # ---------- 6 溯源 ----------
    section("6/8 溯源：无来源不入库")
    pid = store_kb.write_provenance(
        conn, entry={"entry_id": "e-" + cr.content_sha256[:8], "source_url": url},
        source={"source_url": url, "source_kind": "web", "space_id": "<WORKBUDDY_SPACE_ID>",
                "node_id": "<WORKBUDDY_RESOURCE_ID>", "content_sha256": cr.content_sha256,
                "fetched_at": fr.fetched_at, "node_state": "active"},
        project=proj, node_id=c1.node_id, verdict="PASS", reviewer="human_reviewer")
    check("溯源：写入成功", pid > 0)
    try:
        store_kb.write_provenance(conn, entry={}, source={"source_url": url},
                                  project=proj, node_id="x", verdict="PASS", reviewer="h")
        check("溯源：缺 sha 拒写", False)
    except ValueError:
        check("溯源：缺 sha 拒写", True)
    pv = verify_extensions.verify_provenance(conn)
    check("溯源完整性断言（有 sha/url）", len(pv["missing_sha_or_url"]) == 0, pv["detail"])

    # ---------- 7 生命周期 ----------
    section("7/8 生命周期：90 天压缩 / 120 天删候选 + 人终审")
    now = 1_800_000_000.0

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `seed_mem`。
    # 目的：实现 `seed_mem` 对应的单一职责，供模块内或外部调用
    # 输入：`tag`、`days_ago`、`status`，默认 `'active'`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `conn.execute`、`conn.execute('SELECT last_insert_rowid()').fetchone`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def seed_mem(tag, days_ago, status="active"):
        eh_ = f"h-{tag}"
        conn.execute(
            """INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,
               importance,status,created_at,last_access,access_count,meta)
               VALUES (?,?,?,?,?,?,?,?,?,?,0,'{}')""",
            (eh_, "123", f"老记忆{tag}内容", "fact", '["hindsight"]', 0.6, 1.0,
             status, now - 200 * 86400, now - days_ago * 86400))
        return conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    mA = seed_mem("A-95d", 95)          # 90天级 → 压缩
    mB = seed_mem("B-125d", 125)        # 90天压缩 + 120天删候选
    mC = seed_mem("C-archived", 200, status="archived")  # 不参与
    rr = lifecycle.review_once(None, now=now, conn=conn, bridge=local)
    a_ids = {x["mem_id"] for x in rr["compressed"]}
    b_ids = {x["mem_id"] for x in rr["delete_candidates"]}
    check("90天：active≥90d 自动压缩", {mA, mB} <= a_ids, f"compressed={sorted(a_ids)}")
    check("120天：含已压缩→删候选", mB in b_ids, f"candidates={sorted(b_ids)}")
    check("archive：不参与 TTL", mC not in a_ids and mC not in b_ids)
    check("压缩后 status=compressed", store_kb.get_memory(conn, mA)["status"] == "compressed")
    check("压缩写 pending_review + tombstone(compress)",
          store_kb.latest_lifecycle_review(conn, mA)["state"] == "pending_review"
          and any(t["action"] == "compress" and t["mem_id"] == mA
                  for t in store_kb.list_tombstones(conn)))
    okA = lifecycle.confirm_review(mA, approve=True, reviewer="human", conn=conn, bridge=local)
    check("人抽检：通过定稿", okA["ok"] and okA["state"] == "keep")
    okB = lifecycle.confirm_review(mB, approve=True, reviewer="human", conn=conn, bridge=local)
    check("人终审：确认删除 + status=deleted",
          okB["ok"] and store_kb.get_memory(conn, mB)["status"] == "deleted"
          and any(t["action"] == "delete" and t["mem_id"] == mB
                  for t in store_kb.list_tombstones(conn)))
    rr2 = lifecycle.review_once(None, now=now, conn=conn, bridge=local)
    check("幂等：重扫不重复压缩/入队", rr2["compressed"] == [] and rr2["delete_candidates"] == [])
    mD = seed_mem("D-reject", 125)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `reject_summary`。
    # 目的：实现 `reject_summary` 对应的单一职责，供模块内或外部调用
    # 输入：`mem`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def reject_summary(mem):
        return f"[摘要] {mem['content'][:60]}"

    lifecycle.review_once(None, now=now, conn=conn, bridge=local, summary_fn=reject_summary)
    rej = lifecycle.confirm_review(mD, approve=False, reviewer="human", conn=conn, bridge=local)
    check("驳回：删候选恢复到 keep + 刷新时钟", rej["ok"] and rej["state"] == "keep")
    lc = verify_extensions.verify_lifecycle(conn)
    check("TTL 状态转移断言", lc["ok"], lc["detail"])

    # ---------- 8 精选 + 独立评估 ----------
    section("8/8 精选单向提炼 + 独立只读评估（CQRS）")
    cur_url = "https://www.workbuddy.cn/space/d/curated-source"
    cid = store_kb.stage_item(conn, project=proj, source_url=cur_url,
                              content_hash="curated-" + "a" * 56,
                              clean_text=cr.text, state="approved")
    pr = curation.promote_once(judge=fake_judge, reviewer="human", conn=conn, bridge=local)
    check("精选：PROMOTE 进人终审队列", pr["candidates"] == 1 and len(pr["need_human"]) == 1,
          f"need_human={len(pr['need_human'])}")
    pc = curation.confirm_promotion(cid, reviewer="human", approve=True, conn=conn, bridge=local)
    check("精选：人审通过单向入全局精选层", pc["ok"], f"target={pc.get('target')}")
    gprov = store_kb.list_provenance(conn, project="__global_curated__")
    check("精选：全局层条目有溯源", len(gprov) >= 1)
    check("精选：不回写项目库（项目 provenance 未增）",
          all(p["project"] != "__global_curated__" for p in store_kb.list_provenance(conn, project=proj)))

    reg = verify_extensions.verify_regression()
    check("回归：.baseline.json 零差异", reg["ok"], reg["detail"].strip().splitlines()[-1] if reg["detail"] else "")
    allr = verify_extensions.verify_all(
        conn, query="收款主体资格 分发渠道", targets_a=[target_a], targets_b=[target_b],
        bridge=local)
    check("独立评估：五个检查汇总", allr["ok"], f"failed_hard={allr['failed_hard']}")
    check("评估诚实：judge 准确率为未知区",
          allr["checks"]["judge_quality"]["status"] == "UNKNOWN")
    labeled = [{"judge": "PASS", "human": "PASS"}, {"judge": "PASS", "human": "REJECT"}]
    jq = verify_extensions.verify_judge_quality(labeled=labeled)
    check("评估：有标注时算准确率", jq["status"] == "MEASURED" and jq["accuracy"] == 0.5)

    print("\n" + "=" * 62)
    print(f"自检汇总：PASS={_PASS}  FAIL={_FAIL}  " + ("✅ 全绿" if _FAIL == 0 else "❌ 存在失败"))
    print("=" * 62)
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n❌ SELFTEST CRASHED: {e}")
        rc = 1
    for p in (_TMP_DB,):
        try:
            os.unlink(p)
        except OSError:
            pass
    sys.exit(rc)
