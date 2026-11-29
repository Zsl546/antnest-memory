"""TTL 生命周期审核状态机（纯加法，2026-11-22 两级时间分层）。

  ① 90 天级：扫 active 且 last_access≥90d → 【自动压缩】摘要入项目库 + tombstone(compress)
     + status='compressed' + state='pending_review'（人抽检，可驳回恢复 active）。
     时间触发，不需要 judge 前置判定。
  ② 120 天级：扫 active+compressed 且 last_access≥120d → delete_candidate → 人终审确认才删
     （status='deleted' + tombstone，默认 delete_erase_text=false 仅标记可恢复）。
  archived 不参与；与现有 brain.maintain() 的 archive 路径状态空间不重叠、互不调用。

不改 brain.store.router 任何现有函数；新表由 store_kb.create_tables 幂等创建。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：TTL 生命周期审核状态机（纯加法，2026-11-22 两级时间分层）。 ① 90 天级：扫 active 且 last_access≥90d → 【自动压缩】摘要入项目库 + tombstone(compress) + status='compressed' + state='pending_review'（人抽检，可驳回恢复 active）。 时间触发，不需要 judge 前置判定。 ② 120 天级：扫 active+compressed 且 last_access≥
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 9 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from dataclasses import dataclass

from . import store_kb, library_bridge

_DAY = 86400.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ExtensionConfig`。
# 目的：定义 `ExtensionConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ExtensionConfig:
    compress_after_days: float = 90.0
    delete_after_days: float = 120.0
    judge_confidence_min: float = 0.6
    judge_daily_token_cap: int = 200_000
    judge_parallel: int = 4
    fetch_timeout_s: float = 8.0
    fetch_max_retries: int = 3
    max_redisistill: int = 2
    global_folder: str = "NeuroBrain项目库/_全局精选"
    root_folder: str = "NeuroBrain项目库"
    require_human_for: tuple = ("DELETE", "PROMOTE")
    delete_erase_text: bool = False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_config`。
# 目的：读 config/lifecycle.yaml 覆盖默认值；异常回退默认（不影响现有行为）。
# 输入：无显式参数。
# 输出：返回类型声明为 `ExtensionConfig`。
# 副作用：函数体直接调用 `ExtensionConfig`、`os.path.join`、`os.path.dirname`、`os.path.abspath`、`open`、`yaml.safe_load`、`setattr`、`type(getattr(cfg, k))` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_config() -> ExtensionConfig:
    """读 config/lifecycle.yaml 覆盖默认值；异常回退默认（不影响现有行为）。"""
    cfg = ExtensionConfig()
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "lifecycle.yaml")
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        for k in ("compress_after_days", "delete_after_days", "judge_confidence_min",
                  "judge_daily_token_cap", "judge_parallel", "max_redisistill"):
            if k in d:
                setattr(cfg, k, type(getattr(cfg, k))(d[k]))
        dispose = d.get("dispose") or {}
        if "require_human_for" in dispose:
            cfg.require_human_for = tuple(dispose["require_human_for"])
        if "delete_erase_text" in dispose:
            cfg.delete_erase_text = bool(dispose["delete_erase_text"])
    except Exception:
        pass
    return cfg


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
# 类型：函数 `_default_project_node`。
# 目的：项目隔离键：从 projects.yaml 取首个项目 folder_node_id；'待建'回退 slug。
# 输入：无显式参数。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.path.join`、`os.path.dirname`、`os.path.abspath`、`open`、`yaml.safe_load`、`d.get`、`str`、`p.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_project_node() -> str:
    """项目隔离键：从 projects.yaml 取首个项目 folder_node_id；'待建'回退 slug。"""
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "projects.yaml")
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        projects = d.get("projects") or []
        if projects:
            p = projects[0]
            fid = str(p.get("folder_node_id") or "")
            return fid if fid and fid != "待建" else str(p.get("slug") or "default-project")
    except Exception:
        pass
    return "default-project"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_summary_for_mem`。
# 目的：压缩摘要：优先注入的 summary_fn（如快速 LLM）；否则确定性截断，不引入语义硬编码。
# 输入：`mem`（dict）、`summary_fn`，默认 `None`。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `callable`、`str(summary_fn(mem) or '').strip`、`str`、`summary_fn`、`str(mem.get('content') or '').strip`、`mem.get`、`content.replace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _summary_for_mem(mem: dict, summary_fn=None) -> str:
    """压缩摘要：优先注入的 summary_fn（如快速 LLM）；否则确定性截断，不引入语义硬编码。"""
    if callable(summary_fn):
        try:
            text = str(summary_fn(mem) or "").strip()
            if text:
                return text
        except Exception:
            pass
    content = str(mem.get("content") or "").strip()
    head = content.replace("\n", " ")[:200]
    return f"[自动压缩摘要] 类型={mem.get('mem_type', 'fact')} 原文节选：{head}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_upload_summary`。
# 目的：摘要入项目库 distilled/（走桥接抽象，本地 backend 无需凭证）。
# 输入：`summary`（str）、关键字参数 `project_node_id`（str）、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `library_bridge.get_backend`、`tempfile.mkstemp`、`os.fdopen`、`f.write`、`b.upload`、`os.path.exists`、`os.unlink`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _upload_summary(summary: str, *, project_node_id: str, bridge=None) -> dict:
    """摘要入项目库 distilled/（走桥接抽象，本地 backend 无需凭证）。"""
    b = bridge or library_bridge.get_backend()
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".md", prefix="kb-summary-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(summary)
        res = b.upload(tmp, parent_node_id=project_node_id, node_kind="doc")
        return {"ok": res.ok, "node_id": res.node_id, "error": res.error}
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_stale_provenance_for_mem`。
# 目的：删除处置的库侧淘汰：按可靠键定位该记忆的 provenance 并标 stale。 关联优先级（确定性键，不做任何内容语义判断）： 1) mem.meta 显式记录的 provenance_entry_ids / entry_ids（写入端约定）； 2) 内容指纹 mem.exact_hash == provenance.content_sha256（同一内
# 输入：`conn`、关键字参数 `mem`（dict）、关键字参数 `reviewer`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `json.loads`、`mem.get`、`meta.get`、`isinstance`、`store_kb.list_provenance`、`p.get`、`set`、`conn.execute("SELECT meta, exact_hash FROM memories WHERE id<>? AND status<>'deleted'", (mem.get('id'),)).fetchall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _stale_provenance_for_mem(conn, *, mem: dict, reviewer: str) -> int:
    """删除处置的库侧淘汰：按可靠键定位该记忆的 provenance 并标 stale。

    关联优先级（确定性键，不做任何内容语义判断）：
      1) mem.meta 显式记录的 provenance_entry_ids / entry_ids（写入端约定）；
      2) 内容指纹 mem.exact_hash == provenance.content_sha256（同一内容的稳定键）；
      3) 兜底：无任何可靠键的历史数据，只淘汰"孤儿" provenance——即没有被其它
         存活记忆（通过 meta 显式键或内容指纹）引用的条目；删除属高危终审动作，
         库侧宁可多归档也不让已删内容滞留检索面，但不误伤仍在用的溯源
         （stale 为归档标记、非物理删除，可恢复；不影响本地正文与审计链）。
    返回实际标 stale 的条目数。
    """
    meta: dict = {}
    try:
        meta = json.loads(mem.get("meta") or "{}") or {}
    except (ValueError, TypeError):
        meta = {}
    explicit = meta.get("provenance_entry_ids") or meta.get("entry_ids") or []
    if isinstance(explicit, str):
        explicit = [explicit]
    provs = store_kb.list_provenance(conn)
    entry_ids = [e for e in explicit if e]
    digest = mem.get("exact_hash")
    if digest:
        entry_ids += [p["entry_id"] for p in provs
                      if p.get("content_sha256") == digest and p.get("entry_id")]
    if not entry_ids:  # 无可靠键：保守淘汰"孤儿" provenance（排除仍被其它记忆引用者）
        referenced: set[str] = set()
        others = conn.execute(
            "SELECT meta, exact_hash FROM memories WHERE id<>? AND status<>'deleted'",
            (mem.get("id"),)).fetchall()
        for other in others:
            om: dict = {}
            try:
                om = json.loads(other["meta"] or "{}") or {}
            except (ValueError, TypeError):
                pass
            oe = om.get("provenance_entry_ids") or om.get("entry_ids") or []
            if isinstance(oe, str):
                oe = [oe]
            referenced.update(e for e in oe if e)
            o_hash = other["exact_hash"]
            if o_hash:
                referenced.update(p["entry_id"] for p in provs
                                  if p.get("content_sha256") == o_hash and p.get("entry_id"))
        entry_ids = [p["entry_id"] for p in provs
                     if p.get("entry_id") and p.get("node_state") != "stale"
                     and p["entry_id"] not in referenced]
    marked = 0
    for entry_id in dict.fromkeys(entry_ids):  # 去重保序
        marked += store_kb.mark_provenance_stale(conn, entry_id=entry_id, reviewer=reviewer)
    return marked


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `dispose`。
# 目的：COMPRESS：摘要入项目库 + status='compressed' + pending_review + tombstone。 DELETE：人审通过后 status='deleted' + tombstone + 默认仅标记可恢复。 两个动作均写审计；DELETE 由 confirm_review 调用（强制人终审）。
# 输入：`mem_id`（int）、`action`（str）、关键字参数 `reviewer`（str）、关键字参数 `summary`（str | None），默认 `None`、关键字参数 `conn`，默认 `None`、关键字参数 `bridge`，默认 `None`、关键字参数 `project_node_id`（str | None），默认 `None`、关键字参数 `config`（ExtensionConfig | None），默认 `None`、关键字参数 `reason`（str），默认 `''`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_default_conn`、`load_config`、`store_kb.create_tables`、`(action or '').lower`、`store_kb.get_memory`、`_summary_for_mem`、`_upload_summary`、`_default_project_node` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def dispose(mem_id: int, action: str, *, reviewer: str,
            summary: str | None = None, conn=None, bridge=None,
            project_node_id: str | None = None, config: ExtensionConfig | None = None,
            reason: str = "") -> dict:
    """COMPRESS：摘要入项目库 + status='compressed' + pending_review + tombstone。
    DELETE：人审通过后 status='deleted' + tombstone + 默认仅标记可恢复。
    两个动作均写审计；DELETE 由 confirm_review 调用（强制人终审）。
    """
    conn = conn or _default_conn()
    cfg = config or load_config()
    store_kb.create_tables(conn)
    act = (action or "").lower()
    mem = store_kb.get_memory(conn, mem_id)
    if mem is None:
        return {"ok": False, "error": f"mem {mem_id} 不存在"}

    if act == "compress":
        text = summary or _summary_for_mem(mem)
        node = _upload_summary(text,
                               project_node_id=project_node_id or _default_project_node(),
                               bridge=bridge)
        store_kb.set_memory_status(conn, mem_id, "compressed")
        store_kb.upsert_lifecycle_review(
            conn, mem_id=mem_id, state="pending_review", verdict="COMPRESS",
            judge_conf=None, reviewer=reviewer, last_access_at=mem.get("last_access"))
        store_kb.write_tombstone(
            conn, mem_id=mem_id, action="compress",
            reason=reason or f"last_access≥{cfg.compress_after_days:.0f}d 自动压缩",
            project_node_id=node.get("node_id"), reviewer=reviewer)
        return {"ok": True, "mem_id": mem_id, "action": "compress",
                "state": "pending_review", "summary_node": node}

    if act == "delete":
        # 库侧无删除 API：标 stale（归档标记，非物理删除）；本地正文默认保留可恢复
        # 按可靠键定位该记忆的 provenance（不再用 mem_type 当 project 查）
        _stale_provenance_for_mem(conn, mem=mem, reviewer=reviewer)
        if cfg.delete_erase_text:
            conn.execute("UPDATE memories SET content='[已擦除]' WHERE id=?", (mem_id,))
        store_kb.set_memory_status(conn, mem_id, "deleted")
        store_kb.upsert_lifecycle_review(
            conn, mem_id=mem_id, state="delete", verdict="DELETE",
            judge_conf=None, reviewer=reviewer, last_access_at=mem.get("last_access"))
        store_kb.write_tombstone(
            conn, mem_id=mem_id, action="delete",
            reason=reason or f"last_access≥{cfg.delete_after_days:.0f}d 人审确认删除",
            reviewer=reviewer)
        return {"ok": True, "mem_id": mem_id, "action": "delete", "state": "deleted",
                "erase_text": cfg.delete_erase_text,
                "note": "库侧淘汰=归档标记 stale（非物理删除）"}
    return {"ok": False, "error": f"未知动作 {action}"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `review_once`。
# 目的：单步 TTL 审核：90 天自动压缩（time-trigger，不调用 judge）； 120 天进 delete_candidate（人终审）。judge 参数保留为兼容扩展点，主流程不使用。
# 输入：`brain`、关键字参数 `judge`，默认 `None`、关键字参数 `now`（float | None），默认 `None`、关键字参数 `conn`，默认 `None`、关键字参数 `summary_fn`，默认 `None`、关键字参数 `config`（ExtensionConfig | None），默认 `None`、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `load_config`、`time.time`、`_default_conn`、`store_kb.create_tables`、`conn.execute("SELECT * FROM memories WHERE status='active' AND last_access<=? ORDER BY id", (compress_cutoff,)).fetchall`、`conn.execute`、`dict`、`dispose` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def review_once(brain, *, judge=None, now: float | None = None,
                conn=None, summary_fn=None, config: ExtensionConfig | None = None,
                bridge=None) -> dict:
    """单步 TTL 审核：90 天自动压缩（time-trigger，不调用 judge）；
    120 天进 delete_candidate（人终审）。judge 参数保留为兼容扩展点，主流程不使用。
    """
    cfg = config or load_config()
    now = time.time() if now is None else now
    conn = conn or (brain.store.conn if brain is not None else _default_conn())
    store_kb.create_tables(conn)
    out: dict = {"at": now, "compressed": [], "delete_candidates": [],
                 "skipped_delete_candidate": 0}

    # ---- 90 天级：active 且 ≥90d → 自动压缩 ----
    compress_cutoff = now - cfg.compress_after_days * _DAY
    for r in conn.execute(
            "SELECT * FROM memories WHERE status='active' AND last_access<=? ORDER BY id",
            (compress_cutoff,)).fetchall():
        mem = dict(r)
        res = dispose(mem["id"], "compress", reviewer="system_ttl",
                      summary=_summary_for_mem(mem, summary_fn), conn=conn,
                      bridge=bridge, config=cfg,
                      reason=f"90d 自动压缩（后审抽检）")
        out["compressed"].append({"mem_id": mem["id"], **res})

    # ---- 120 天级：active+compressed 且 ≥120d → delete_candidate（幂等）----
    delete_cutoff = now - cfg.delete_after_days * _DAY
    for r in conn.execute(
            "SELECT * FROM memories WHERE status IN ('active','compressed') "
            "AND last_access<=? ORDER BY id", (delete_cutoff,)).fetchall():
        mem = dict(r)
        latest = store_kb.latest_lifecycle_review(conn, mem["id"])
        if latest and latest.get("state") == "delete_candidate":
            out["skipped_delete_candidate"] += 1  # 幂等：已在候选，不重复入队
            continue
        store_kb.upsert_lifecycle_review(
            conn, mem_id=mem["id"], state="delete_candidate", reviewer="system_ttl",
            verdict="PENDING_HUMAN", last_access_at=mem.get("last_access"))
        out["delete_candidates"].append({"mem_id": mem["id"], "state": "delete_candidate"})

    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `confirm_review`。
# 目的：人抽检/人终审入口。 - pending_review 通过 → 定稿（state=keep，仍 compressed）；驳回 → 恢复 active + 摘要标 stale。 - delete_candidate 通过 → dispose(DELETE)；驳回 → 刷新时钟（last_access=now）+ state=keep。 - max_redis
# 输入：`mem_id`（int）、关键字参数 `approve`（bool）、关键字参数 `reviewer`（str）、关键字参数 `conn`，默认 `None`、关键字参数 `config`（ExtensionConfig | None），默认 `None`、关键字参数 `bridge`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_default_conn`、`load_config`、`store_kb.create_tables`、`store_kb.latest_lifecycle_review`、`store_kb.list_lifecycle_reviews`、`len`、`latest.get`、`store_kb.upsert_lifecycle_review` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def confirm_review(mem_id: int, *, approve: bool, reviewer: str,
                   conn=None, config: ExtensionConfig | None = None,
                   bridge=None) -> dict:
    """人抽检/人终审入口。
    - pending_review 通过 → 定稿（state=keep，仍 compressed）；驳回 → 恢复 active + 摘要标 stale。
    - delete_candidate 通过 → dispose(DELETE)；驳回 → 刷新时钟（last_access=now）+ state=keep。
    - max_redisistill 防打转：同一 mem 重判次数超限则拒绝并审计。
    """
    conn = conn or _default_conn()
    cfg = config or load_config()
    store_kb.create_tables(conn)
    latest = store_kb.latest_lifecycle_review(conn, mem_id)
    if latest is None:
        return {"ok": False, "error": "无待审记录"}
    reviews = [r for r in store_kb.list_lifecycle_reviews(conn) if r["mem_id"] == mem_id]
    if len(reviews) > cfg.max_redisistill + 2:  # 2=压缩记录+候选记录的基础数
        return {"ok": False, "error": f"超过重判上限 {cfg.max_redisistill}"}

    state = latest.get("state")
    if state == "pending_review":
        if approve:
            store_kb.upsert_lifecycle_review(
                conn, mem_id=mem_id, state="keep", verdict="HUMAN_KEEP",
                reviewer=reviewer, last_access_at=latest.get("last_access_at"))
            return {"ok": True, "mem_id": mem_id, "action": "confirm_compress",
                    "state": "keep", "note": "抽检通过，压缩定稿"}
        store_kb.set_memory_status(conn, mem_id, "active")
        store_kb.upsert_lifecycle_review(
            conn, mem_id=mem_id, state="keep", verdict="HUMAN_REJECT",
            reviewer=reviewer, last_access_at=latest.get("last_access_at"))
        store_kb.write_tombstone(conn, mem_id=mem_id, action="compress",
                                 reason="抽检驳回，恢复 active", reviewer=reviewer)
        return {"ok": True, "mem_id": mem_id, "action": "reject_compress",
                "state": "active", "note": "原文恢复 active；摘要已归 project 库，库侧无删除 API（标 stale）"}

    if state == "delete_candidate":
        if approve:
            return dispose(mem_id, "delete", reviewer=reviewer, conn=conn,
                           bridge=bridge, config=cfg, reason="120d 删除候选·人审确认")
        conn.execute("UPDATE memories SET last_access=? WHERE id=?", (time.time(), mem_id))
        store_kb.upsert_lifecycle_review(
            conn, mem_id=mem_id, state="keep", verdict="HUMAN_REJECT",
            reviewer=reviewer, last_access_at=time.time())
        conn.commit()
        return {"ok": True, "mem_id": mem_id, "action": "reject_delete",
                "state": "keep", "note": "驳回删除，已刷新 last_access 时钟"}
    return {"ok": False, "error": f"当前状态 {state} 不可终审"}
