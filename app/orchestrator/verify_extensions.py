"""独立只读评估（CQRS，纯加法）：五个检查，全部走独立读路径。

生成路径（collector/lifecycle/curation）与评估路径分离；本模块只读新表 + 资料库，
不经业务流水线，也不做模型自评。检查：
  1) 回归零差异  2) 项目隔离  3) 溯源完整性  4) TTL 状态转移  5) judge 抽检准确率
judge 抽检无人工标注时如实标注「未知区」，不虚构准确率。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：独立只读评估（CQRS，纯加法）：五个检查，全部走独立读路径。 生成路径（collector/lifecycle/curation）与评估路径分离；本模块只读新表 + 资料库， 不经业务流水线，也不做模型自评。检查： 1) 回归零差异 2) 项目隔离 3) 溯源完整性 4) TTL 状态转移 5) judge 抽检准确率 judge 抽检无人工标注时如实标注「未知区」，不虚构准确率。
# 主要实现逻辑：先加载依赖与符号，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import subprocess
import sys

from . import store_kb, library_bridge

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_regression`。
# 目的：回归门禁：调既有回归脚本 --check（只读基线快照，不改任何生产库）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `os.path.join`、`subprocess.run`、`(p.stdout or p.stderr or '').strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_regression() -> dict:
    """回归门禁：调既有回归脚本 --check（只读基线快照，不改任何生产库）。"""
    script = os.path.join(_ROOT, "demo", "regression_baseline.py")
    try:
        p = subprocess.run([sys.executable, script, "--check"],
                           capture_output=True, text=True, timeout=120)
        detail = (p.stdout or p.stderr or "").strip()
        return {"ok": p.returncode == 0, "detail": detail[-600:],
                "exit_code": p.returncode}
    except Exception as e:
        return {"ok": False, "detail": f"无法执行回归脚本: {e}", "exit_code": -1}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_isolation`。
# 目的：项目隔离断言：targets=A 命中、targets=B 不命中（工具回执≠事实，经 search 核对）。
# 输入：关键字参数 `query`（str）、关键字参数 `targets_a`（list[str]）、关键字参数 `targets_b`（list[str]）、关键字参数 `bridge`，默认 `None`、关键字参数 `expect_a_hit`（bool），默认 `True`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `library_bridge.get_backend`、`b.search`、`bool`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_isolation(*, query: str, targets_a: list[str], targets_b: list[str],
                     bridge=None, expect_a_hit: bool = True) -> dict:
    """项目隔离断言：targets=A 命中、targets=B 不命中（工具回执≠事实，经 search 核对）。"""
    b = bridge or library_bridge.get_backend()
    try:
        a_hits = b.search(query, targets=targets_a or [])
        b_hits = b.search(query, targets=targets_b or [])
    except Exception as e:
        return {"ok": False, "detail": f"search 异常: {e}"}
    a_ok = bool(a_hits) if expect_a_hit else not a_hits
    b_ok = not b_hits
    return {"ok": a_ok and b_ok,
            "hits_a": len(a_hits), "hits_b": len(b_hits),
            "detail": f"targetsA命中={len(a_hits)} targetsB命中={len(b_hits)}（期望A命中、B不命中）"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_provenance`。
# 目的：溯源完整性：无来源不入库——每条 provenance 必须有 sha + url； 每条 ingested 暂存必须能在 provenance 找到对应 (source_url, content_sha256)。
# 输入：`conn`、关键字参数 `project`（str | None），默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `store_kb.create_tables`、`store_kb.list_provenance`、`r.get`、`store_kb.list_staging`、`bool`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_provenance(conn, *, project: str | None = None) -> dict:
    """溯源完整性：无来源不入库——每条 provenance 必须有 sha + url；
    每条 ingested 暂存必须能在 provenance 找到对应 (source_url, content_sha256)。"""
    store_kb.create_tables(conn)
    provs = store_kb.list_provenance(conn, project=project)
    bad = [r["id"] for r in provs
           if not r.get("content_sha256") or not r.get("source_url")]
    prov_keys = {(r["source_url"], r["content_sha256"]) for r in provs}
    ingested = [s for s in store_kb.list_staging(conn, state="ingested")
                if project is None or s["project"] == project]
    missing = [s["id"] for s in ingested
               if (s["source_url"], s["content_hash"]) not in prov_keys]
    # 空数据是“尚无样本”，不是完整性问题；只有存在样本或存在无溯源入库时才要求非空。
    ok = (bool(provs) or not ingested) and not bad and not missing
    return {"ok": ok, "provenance_count": len(provs),
            "missing_sha_or_url": bad, "ingested_without_provenance": missing,
            "detail": (f"溯源{len(provs)}条；缺sha/url={len(bad)}；"
                       f"入库无溯源={len(missing)}；"
                       f"空样本={'pass' if not provs and not ingested else 'has-data'}")}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_lifecycle`。
# 目的：TTL 状态转移断言：90d→pending_review+compress墓碑；120d→delete_candidate； 人审→deleted+delete墓碑；archived 记忆不参与 TTL。
# 输入：`conn`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `store_kb.create_tables`、`store_kb.list_lifecycle_reviews`、`store_kb.list_tombstones`、`store_kb.get_memory`、`mem.get`、`archived_reviewed.append`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_lifecycle(conn) -> dict:
    """TTL 状态转移断言：90d→pending_review+compress墓碑；120d→delete_candidate；
    人审→deleted+delete墓碑；archived 记忆不参与 TTL。"""
    store_kb.create_tables(conn)
    reviews = store_kb.list_lifecycle_reviews(conn)
    tombs = store_kb.list_tombstones(conn)
    states = {r["state"] for r in reviews}
    actions = {t["action"] for t in tombs}
    has_compress = "pending_review" in states and "compress" in actions
    has_120 = "delete_candidate" in states
    has_final = "delete" in actions and "delete" in states
    archived_reviewed = []
    for r in reviews:
        mem = store_kb.get_memory(conn, r["mem_id"])
        if mem and mem.get("status") == "archived":
            archived_reviewed.append(r["mem_id"])
    ok = has_compress and has_120 and has_final and not archived_reviewed
    return {"ok": ok,
            "states": sorted(states), "tombstone_actions": sorted(actions),
            "checks": {"90d_compress": has_compress, "120d_candidate": has_120,
                       "human_delete": has_final, "archived_excluded": not archived_reviewed},
            "archived_reviewed": archived_reviewed,
            "detail": "90天压缩+墓碑 / 120天候选 / 人审删除 / archive不参与 四项断言"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_judge_quality`。
# 目的：judge 抽检准确率：有人工标注子集才算；无 ground truth → 未知区（禁止模型自评）。
# 输入：关键字参数 `labeled`（list[dict] | None），默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `sum`、`x.get`、`len`、`round`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_judge_quality(*, labeled: list[dict] | None = None) -> dict:
    """judge 抽检准确率：有人工标注子集才算；无 ground truth → 未知区（禁止模型自评）。"""
    if not labeled:
        return {"ok": None, "status": "UNKNOWN",
                "detail": "无人工标注 ground truth，judge 准确率为未知区（不虚构、不模型自评）"}
    correct = sum(1 for x in labeled if x.get("judge") == x.get("human"))
    acc = correct / len(labeled)
    return {"ok": acc >= 0.8, "status": "MEASURED",
            "accuracy": round(acc, 4), "samples": len(labeled),
            "detail": f"judge 抽检准确率 {acc:.2%}（{len(labeled)} 条标注）"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `verify_all`。
# 目的：汇总五个检查。UNKNOWN 不算失败（不虚构准确率）。
# 输入：`conn`、关键字参数 `query`（str），默认 `''`、关键字参数 `targets_a`（list[str] | None），默认 `None`、关键字参数 `targets_b`（list[str] | None），默认 `None`、关键字参数 `bridge`，默认 `None`、关键字参数 `labeled`（list[dict] | None），默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `verify_regression`、`verify_isolation`、`verify_provenance`、`verify_lifecycle`、`verify_judge_quality`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def verify_all(conn, *, query: str = "", targets_a: list[str] | None = None,
               targets_b: list[str] | None = None, bridge=None,
               labeled: list[dict] | None = None) -> dict:
    """汇总五个检查。UNKNOWN 不算失败（不虚构准确率）。"""
    checks = {
        "regression": verify_regression(),
        "isolation": verify_isolation(query=query, targets_a=targets_a or [],
                                      targets_b=targets_b or [], bridge=bridge),
        "provenance": verify_provenance(conn),
        "lifecycle": verify_lifecycle(conn),
        "judge_quality": verify_judge_quality(labeled=labeled),
    }
    hard = [name for name in ("regression", "isolation", "provenance", "lifecycle")
            if not checks[name]["ok"]]
    return {"ok": not hard, "checks": checks, "failed_hard": hard,
            "note": "judge_quality=UNKNOWN 为诚实未知区，不计入硬失败"}
