"""全局精选层（Global Curated Layer）单向提炼与审核（纯加法）。

项目库 approved 条目 → judge 相关性判定 → gate(PROMOTE) → 人终审 →
单向写入 _全局精选 folder（只读回灌源，对项目库无写权）。
绝不反向/横向自动写入项目库；进入精选层的每条都写 kb_provenance 可溯源。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：全局精选层（Global Curated Layer）单向提炼与审核（纯加法）。 项目库 approved 条目 → judge 相关性判定 → gate(PROMOTE) → 人终审 → 单向写入 _全局精选 folder（只读回灌源，对项目库无写权）。 绝不反向/横向自动写入项目库；进入精选层的每条都写 kb_provenance 可溯源。
# 主要实现逻辑：先加载依赖与符号，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile

from . import store_kb, library_bridge, judge as judge_mod


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `entry_id`。
# 目的：稳定 id = sha256(project + source_url)[:16]（设计 §9.2）。
# 输入：`project`（str）、`source_url`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(f'{project}{source_url}'.encode('utf-8')).hexdigest`、`hashlib.sha256`、`f'{project}{source_url}'.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def entry_id(project: str, source_url: str) -> str:
    """稳定 id = sha256(project + source_url)[:16]（设计 §9.2）。"""
    return hashlib.sha256(f"{project}{source_url}".encode("utf-8")).hexdigest()[:16]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_default_conn`。
# 目的：封装内部步骤 `_default_conn`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `sqlite3.Connection`。
# 副作用：函数体直接调用 `os.getenv`、`os.path.expanduser`、`os.path.dirname`、`os.makedirs`、`sqlite3.connect`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_conn() -> sqlite3.Connection:
    db = os.getenv("NEURO_DB_PATH", os.path.expanduser("~/.neuro-brain/memory.db"))
    parent = os.path.dirname(db)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_global_folder`。
# 目的：全局精选层 folder（独立建库，只读回灌源）。'待建'回退稳定占位名。
# 输入：无显式参数。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.path.join`、`os.path.dirname`、`os.path.abspath`、`open`、`yaml.safe_load`、`str`、`(d.get('global_curated') or {}).get`、`d.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _global_folder() -> str:
    """全局精选层 folder（独立建库，只读回灌源）。'待建'回退稳定占位名。"""
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "projects.yaml")
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        fid = str((d.get("global_curated") or {}).get("folder_node_id") or "")
        if fid and fid != "待建":
            return fid
    except Exception:
        pass
    return "_全局精选"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_promote_item`。
# 目的：把单条 approved 内容写入全局精选层并绑定溯源（单向）。
# 输入：`item`（dict）、关键字参数 `reviewer`（str）、关键字参数 `conn`、关键字参数 `bridge`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_global_folder`、`tempfile.mkstemp`、`os.fdopen`、`f.write`、`item.get`、`bridge.upload`、`entry_id`、`store_kb.write_provenance` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _promote_item(item: dict, *, reviewer: str, conn, bridge) -> dict:
    """把单条 approved 内容写入全局精选层并绑定溯源（单向）。"""
    target = _global_folder()
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".md", prefix="kb-curated-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item.get("clean_text") or "")
        res = bridge.upload(tmp, parent_node_id=target, node_kind="doc")
        if not res.ok:
            return {"ok": False, "item_id": item["id"], "error": res.error}
        eid = entry_id(item["project"], item["source_url"])
        store_kb.write_provenance(
            conn,
            entry={"entry_id": eid, "source_url": item["source_url"]},
            source={"source_url": item["source_url"], "source_kind": "web",
                    "content_sha256": item["content_hash"], "node_state": "active"},
            project="__global_curated__", node_id=res.node_id,
            verdict="HUMAN_PROMOTE", reviewer=reviewer)
        store_kb.set_staging_state(conn, item["id"], "ingested")
        return {"ok": True, "item_id": item["id"], "entry_id": eid,
                "node_id": res.node_id, "target": target}
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `promote_once`。
# 目的：汇总各项目库 approved 条目 → judge → gate(PROMOTE)。 PROMOTE 属高危动作，gate 默认判 NEED_HUMAN（进人终审队列，不直接写精选层）。
# 输入：关键字参数 `judge`，默认 `None`、关键字参数 `reviewer`（str）、关键字参数 `conn`，默认 `None`、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_default_conn`、`library_bridge.get_backend`、`store_kb.create_tables`、`store_kb.list_staging`、`len`、`judge_mod.judge_relevance`、`item.get`、`judge_mod.gate` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def promote_once(*, judge=None, reviewer: str, conn=None, bridge=None) -> dict:
    """汇总各项目库 approved 条目 → judge → gate(PROMOTE)。
    PROMOTE 属高危动作，gate 默认判 NEED_HUMAN（进人终审队列，不直接写精选层）。
    """
    conn = conn or _default_conn()
    bridge = bridge or library_bridge.get_backend()
    store_kb.create_tables(conn)
    approved = store_kb.list_staging(conn, state="approved")
    out: dict = {"candidates": len(approved), "need_human": [],
                 "blocked": [], "promoted": []}
    for item in approved:
        verdict = judge_mod.judge_relevance(item.get("clean_text", ""), judge=judge)
        decision = judge_mod.gate(verdict, "promote", human_confirmed=False)
        if decision == "BLOCK":
            store_kb.set_staging_state(conn, item["id"], "rejected")
            out["blocked"].append({"item_id": item["id"], "reason": verdict.reason})
        elif decision == "NEED_HUMAN":
            store_kb.set_staging_state(conn, item["id"], "judged")
            out["need_human"].append({"item_id": item["id"], "project": item["project"],
                                      "verdict": verdict.label,
                                      "confidence": verdict.confidence,
                                      "reason": verdict.reason})
        else:
            # 仅当配置把 PROMOTE 移出高危集合时才可能直接放行（非默认）
            out["promoted"].append(
                _promote_item(item, reviewer=reviewer, conn=conn, bridge=bridge))
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `confirm_promotion`。
# 目的：人终审入口：批准则单向写入全局精选层；驳回则标 rejected。
# 输入：`item_id`（int）、关键字参数 `reviewer`（str）、关键字参数 `approve`（bool）、关键字参数 `conn`，默认 `None`、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_default_conn`、`library_bridge.get_backend`、`store_kb.create_tables`、`conn.execute('SELECT * FROM kb_staging WHERE id=?', (item_id,)).fetchone`、`conn.execute`、`dict`、`store_kb.set_staging_state`、`_promote_item`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def confirm_promotion(item_id: int, *, reviewer: str, approve: bool,
                      conn=None, bridge=None) -> dict:
    """人终审入口：批准则单向写入全局精选层；驳回则标 rejected。"""
    conn = conn or _default_conn()
    bridge = bridge or library_bridge.get_backend()
    store_kb.create_tables(conn)
    row = conn.execute("SELECT * FROM kb_staging WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return {"ok": False, "error": "条目不存在"}
    item = dict(row)
    if not approve:
        # 精选驳回只改 kb_staging.state，不写 tombstone（墓碑专用于生命周期 compress/delete）
        store_kb.set_staging_state(conn, item_id, "rejected")
        return {"ok": True, "item_id": item_id, "action": "reject_promotion"}
    return _promote_item(item, reviewer=reviewer, conn=conn, bridge=bridge)
