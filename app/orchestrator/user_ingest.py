"""用户资料入库服务（R1）——纯加法薄封装。

设计依据：`02-design/用户资料入库功能-设计-R1修订.md` §3.3 / §3.5 / D2 / D3 / D4 / D5。

三段编排：
  ① 用户向  ：逐条 ``brain.remember``（门控→去重→分类→分层→落通用库），
               复用已验证主路径，本模块不另写去重/门控逻辑，永不传 skip_dedup=True。
  ② 项目本地向（Q2）：按 ``project`` 由注入的 ``kb_factory(slug)`` 临时构造 ProjectBrain，
               ``source_url="user://ingest/{source}/{project}/{sha16(content)}"`` 调
               ``promote`` 落项目库、可选 ``distill`` 摘要；review 段确定性标注
               ACCEPTED_DIRECT / user_authoritative，不调 judge / 不入待审队列。
               缺省 project → 软降级（通用库照写 + deferred + 提示），不猜项目、不硬失败。
  ③ 溯源向（Q4）：``remember`` 返回 mem_id 后另外 INSERT 到 ingest_provenance 独立表
               （stored 记新 id、duplicate 记被合并原 id、rejected 不写计 skipped），
               不改 brain.remember / store.insert 任何签名。

依赖注入：brain / kb_factory / now_fn / provenance_store / sync_fn 全部可注入，
便于验收脚本用临时库 + 固定时钟 + 临时 KB root 零污染测试。

零内容语义判断：拆条是确定性保守切片（空行/编号/标点结构），分类与语义去重完全
复用既有 brain.remember；本模块不做任何硬编码关键词语义拦截。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：用户资料入库服务（R1）——纯加法薄封装。 设计依据：`02-design/用户资料入库功能-设计-R1修订.md` §3.3 / §3.5 / D2 / D3 / D4 / D5。 三段编排： ① 用户向 ：逐条 ``brain.remember``（门控→去重→分类→分层→落通用库）， 复用已验证主路径，本模块不另写去重/门控逻辑，永不传 skip_dedup=True。 ② 项目本地向（Q2）：按 ``project`` 由注入的 ``kb_factory(slug)`
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field

from . import ingest_provenance


# ---- 确定性保守拆条（D3）：只按结构切片，不理解跨句语义 ----
_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d{1,2})[.、)]\s*")   # 编号/项目符号前缀
_SENT_SPLIT = re.compile(r"(?<=[。；;！？!?])\s*|(?<=[.])\s+")  # 中文句/分号、英文句点
_PARA_SPLIT = re.compile(r"\n\s*\n")                            # 空行分段


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `split_conservative`。
# 目的：按 D3 规则把整篇 content 切成「一条一事实」候选。 1) 空行分段；段内每行均为编号/项目符号 → 逐行成条（去掉前缀标记）。 2) 否则按中文句号/分号/叹问号、英文句点切句。 3) 相邻过短片段（< min_chars）向后合并；合并后仍过短则保留为单条， 交由 brain.remember 的 QualityGate 拦截（rejected
# 输入：`content`（str）、关键字参数 `min_chars`（int），默认 `8`、关键字参数 `max_chars`（int），默认 `8000`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `content.strip`、`_PARA_SPLIT.split`、`para.strip`、`ln.strip`、`para.splitlines`、`all`、`_BULLET_RE.match`、`frags.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def split_conservative(content: str, *, min_chars: int = 8,
                       max_chars: int = 8000) -> list[str]:
    """按 D3 规则把整篇 content 切成「一条一事实」候选。

    1) 空行分段；段内每行均为编号/项目符号 → 逐行成条（去掉前缀标记）。
    2) 否则按中文句号/分号/叹问号、英文句点切句。
    3) 相邻过短片段（< min_chars）向后合并；合并后仍过短则保留为单条，
       交由 brain.remember 的 QualityGate 拦截（rejected），本模块不重复实现门控。
    4) 单条超 max_chars 保留为单条，不硬切（避免割裂事实，交外化层语义）。
    """
    if not content or not content.strip():
        return []
    frags: list[str] = []
    for para in _PARA_SPLIT.split(content):
        para = para.strip()
        if not para:
            continue
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        if lines and all(_BULLET_RE.match(ln) for ln in lines):
            for ln in lines:
                frags.append(_BULLET_RE.sub("", ln, count=1).strip() or ln)
        else:
            for seg in _SENT_SPLIT.split(para):
                seg = seg.strip()
                if seg:
                    frags.append(seg)

    merged: list[str] = []
    buf = ""
    for frag in frags:
        if len(frag) > max_chars:                 # 超长单独成条，不硬切
            if buf:
                merged.append(buf)
                buf = ""
            merged.append(frag)
            continue
        candidate = (buf + " " + frag).strip() if buf else frag
        if len(candidate) < min_chars:            # 过短向后合并
            buf = candidate
            continue
        merged.append(candidate)
        buf = ""
    if buf:                                       # 尾部仍过短：保留交给门控判 rejected
        merged.append(buf)
    return merged


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_sha16`。
# 目的：内容稳定摘要，用于 user:// source_url 幂等键（确定性格式转换）。
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _sha16(text: str) -> str:
    """内容稳定摘要，用于 user:// source_url 幂等键（确定性格式转换）。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `IngestAck`。
# 目的：批次级回执：计数 + id + 每条摘要（不含正文全文，控 token）。 三向回执 project_sync/summary/review 与 provenance 均为**批次级聚合**， 循环外初始化、逐条累加，不被后条覆盖。字段给默认值便于构造与 asdict。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class IngestAck:
    """批次级回执：计数 + id + 每条摘要（不含正文全文，控 token）。

    三向回执 project_sync/summary/review 与 provenance 均为**批次级聚合**，
    循环外初始化、逐条累加，不被后条覆盖。字段给默认值便于构造与 asdict。
    """
    ok: bool = False
    source: str = "user"
    project: str = ""
    total: int = 0
    stored: int = 0
    duplicate: int = 0
    rejected: int = 0
    truncated: int = 0
    stored_ids: list[int] = field(default_factory=list)
    duplicate_ids: list[int] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)
    # Q2 三向回执
    project_sync: dict = field(default_factory=dict)
    summary: dict = field(default_factory=dict)
    review: dict = field(default_factory=dict)
    # Q4 provenance
    provenance: dict = field(default_factory=dict)
    degraded: bool = False
    errors: list[str] = field(default_factory=list)
    at: float = 0.0
    note: str = "用户为权威源免审；通用库+项目库(按project)+provenance 独立表"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `UserIngestService`。
# 目的：用户资料入库薄封装。所有外部依赖注入，构造期零 I/O、不触碰生产库。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `float`、`self.now_fn`、`self._now`、`str(project or '').strip`、`str`、`IngestAck`、`bool`、`self.brain.cfg.degraded` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class UserIngestService:
    """用户资料入库薄封装。所有外部依赖注入，构造期零 I/O、不触碰生产库。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`brain`、关键字参数 `kb_factory`，默认 `None`、关键字参数 `now_fn`，默认 `None`、关键字参数 `provenance_store`，默认 `None`、关键字参数 `max_items_hard`（int），默认 `500`、关键字参数 `sync_fn`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, brain, *, kb_factory=None, now_fn=None,
                 provenance_store=None, max_items_hard: int = 500,
                 sync_fn=None):
        self.brain = brain
        self.kb_factory = kb_factory            # slug -> ProjectBrain | None
        self.now_fn = now_fn or time.time
        self.max_items_hard = max_items_hard
        self.sync_fn = sync_fn                  # V2 扩展钩子，V1 不调用
        # 缺省用 ingest_provenance 模块（可 monkeypatch write 注入失败，零污染）
        self.provenance_store = provenance_store or ingest_provenance

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_now`。
    # 目的：封装内部步骤 `_now`，限制实现细节的可见范围
    # 输入：实例自身。
    # 输出：返回类型声明为 `float`。
    # 副作用：函数体直接调用 `float`、`self.now_fn`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _now(self) -> float:
        return float(self.now_fn())

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ingest`。
    # 目的：把用户资料入库，返回批次级三向回执。单条失败记 errors 继续，不回滚。
    # 输入：实例自身、关键字参数 `items`，默认 `None`、关键字参数 `content`，默认 `None`、关键字参数 `mem_type`，默认 `None`、关键字参数 `importance`（float），默认 `1.0`、关键字参数 `project`（str），默认 `''`、关键字参数 `source`（str），默认 `'user'`、关键字参数 `max_items`（int），默认 `200`。
    # 输出：返回类型声明为 `IngestAck`。
    # 副作用：函数体直接调用 `self._now`、`str(project or '').strip`、`str`、`IngestAck`、`bool`、`self.brain.cfg.degraded`、`list`、`split_conservative` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ingest(self, *, items=None, content=None, mem_type=None,
               importance: float = 1.0, project: str = "", source: str = "user",
               max_items: int = 200) -> IngestAck:
        """把用户资料入库，返回批次级三向回执。单条失败记 errors 继续，不回滚。"""
        now = self._now()
        project = str(project or "").strip()
        source = str(source or "user")
        ack = IngestAck(source=source, project=project, at=now,
                        degraded=bool(self.brain.cfg.degraded()))

        raw = list(items) if items else split_conservative(content or "")
        # 【全开关通电】A7：ingest_split.enabled 时用保守增强拆条（超长单条做从句二级切分）。
        # 纯函数、零 DB 写；任何异常逐字回退 split_conservative 的结果。
        if not items and (content or ""):
            try:
                from .hardening.hardening_config import load_config
                from .hardening.ingest_split import split_enhanced, SplitConfig
                hc = load_config()
                if hc.enabled and hc.ingest_split.enabled:
                    enhanced, _rep = split_enhanced(
                        content or "", cfg=SplitConfig(
                            clause_split_chars=hc.ingest_split.clause_split_chars))
                    raw = enhanced
            except Exception:
                pass
        try:
            cap = max(0, min(int(max_items), self.max_items_hard))
        except (TypeError, ValueError):
            cap = self.max_items_hard
        ack.total = len(raw)
        ack.truncated = max(0, len(raw) - cap)

        if not raw:
            ack.errors.append("items 与 content 至少其一（二者皆空）")
            ack.ok = False
            ack.review = self._review_block()
            ack.project_sync = self._project_sync_block(project)
            ack.summary = self._summary_block()
            ack.provenance = self._provenance_block()
            return ack

        # ---- 批次级三向回执：循环外初始化，逐条累加，不被后条覆盖 ----
        ack.project_sync = self._project_sync_block(project)
        ack.summary = self._summary_block()
        ack.review = self._review_block()
        ack.provenance = self._provenance_block()

        # 幂等建表（一次即可）；建表失败则 provenance 全失败，但记忆主写入不阻断
        try:
            self.provenance_store.create_tables(self.brain.store.conn)
        except Exception as e:
            ack.errors.append(f"provenance 建表失败: {str(e)[:80]}")

        for i, text in enumerate(raw[:cap]):
            p_sync = {"status": "skipped", "node_id": None, "note": ""}
            summ = {"status": "skipped", "summary_node_id": None,
                    "method": None, "reason": ""}
            prov_status = "skipped"
            try:
                r = self.brain.remember(
                    text, mem_type=mem_type or None, importance=importance)
                # 用户向：计数 + id/摘要（不记正文）
                if r.status == "stored":
                    ack.stored += 1
                    ack.stored_ids.append(r.mem_id)
                elif r.status == "duplicate":
                    ack.duplicate += 1
                    ack.duplicate_ids.append(r.mem_id)
                elif r.status == "rejected":
                    ack.rejected += 1
                mem_type_used = r.mem_type or ""
                layers_used = r.layers or []
                reason_used = r.reason or ""

                if r.status == "rejected":
                    ack.provenance["skipped"] += 1        # 无 mem_id，不写表
                    ack.project_sync["skipped"] += 1
                    ack.summary["skipped"] += 1
                    ack.details.append(self._detail(
                        i, r.status, r.mem_id, mem_type_used, layers_used,
                        p_sync["status"], summ["status"], prov_status,
                        reason=reason_used))
                    continue

                # ---- 项目本地向（Q2）：project 已声明且 kb_factory 可用才落 ----
                pbrain = None
                factory_err = ""
                if project and self.kb_factory:
                    try:
                        pbrain = self.kb_factory(project)
                    except Exception as e:
                        factory_err = str(e)[:80]
                if pbrain is None:
                    if project:
                        p_sync.update(status="deferred",
                                      note=(f"项目 {project!r} 未声明/不可用"
                                            + (f": {factory_err}" if factory_err else "")))
                    else:
                        p_sync.update(status="deferred",
                                      note="未指定 project；仅通用库，请传 project=<slug>")
                    ack.errors.append(f"[{i}] {p_sync['note']}")
                else:
                    try:
                        folder = getattr(getattr(pbrain, "spec", None),
                                         "folder_node_id", None) or project
                        src = f"user://ingest/{source}/{project}/{_sha16(text)}"
                        res = pbrain.promote(text, target_folder=folder, source_url=src)
                        if getattr(res, "ok", False):
                            p_sync.update(status="stored", node_id=res.node_id)
                            ack.project_sync["node_ids"].append(res.node_id)
                            # 摘要在落库之后；无 judge 时 distill 走 extractive 降级
                            try:
                                d = pbrain.manager.distill(res.node_id, now=now)
                                if d.get("ok"):
                                    summ.update(status="done",
                                                summary_node_id=d.get("summary_node_id"),
                                                method=d.get("method"))
                                    ack.summary["summary_node_ids"].append(
                                        d.get("summary_node_id"))
                                    ack.summary["method"] = d.get("method")
                                else:
                                    summ.update(status="failed",
                                                reason=str(d.get("error", "distill 失败"))[:80])
                                    ack.errors.append(f"[{i}] 摘要失败: {summ['reason']}")
                            except Exception as e:
                                summ.update(status="failed", reason=str(e)[:80])
                                ack.errors.append(f"[{i}] 摘要异常: {summ['reason']}")
                        else:
                            p_sync.update(status="failed",
                                          note=f"落库失败: {getattr(res, 'error', 'unknown')}")
                            ack.errors.append(f"[{i}] 项目库落库失败")
                    except Exception as e:
                        p_sync.update(status="failed", note=str(e)[:80])
                        ack.errors.append(f"[{i}] 项目库异常")
                    finally:
                        pbrain = None                      # 用完即弃（隔离命门）

                # 单条项目库/摘要状态计入批次聚合
                ack.project_sync[p_sync["status"]] += 1
                ack.summary[summ["status"]] += 1

                # ---- provenance（Q4）：写完一条后另外 INSERT，不改 remember 签名 ----
                try:
                    self.provenance_store.write(
                        self.brain.store.conn, mem_id=r.mem_id, source=source,
                        project=project, kb_node_id=p_sync.get("node_id"),
                        sync_status=p_sync["status"], at=now)
                    ack.provenance["rows_written"] += 1
                    prov_status = "written"
                except Exception as e:
                    ack.provenance["failed"] += 1
                    prov_status = "failed"
                    ack.errors.append(f"[{i}] provenance 写入失败: {str(e)[:60]}")

                ack.details.append(self._detail(
                    i, r.status, r.mem_id, mem_type_used, layers_used,
                    p_sync["status"], summ["status"], prov_status,
                    reason=reason_used))
            except Exception as e:
                ack.errors.append(f"[{i}] {str(e)[:80]}")   # 单条失败不阻断整批

        # ---- 批次级 status 汇总（stored 优先；否则按 deferred>failed>duplicate>skipped）----
        ps = ack.project_sync
        ps["status"] = ("stored" if ps["stored"] else "deferred" if ps["deferred"]
                        else "failed" if ps["failed"] else "duplicate" if ps["duplicate"]
                        else "skipped")
        ack.summary["status"] = ("done" if ack.summary["done"]
                                 else "failed" if ack.summary["failed"] else "skipped")
        # ok：溯源零失败 + 摘要零失败 + 无整体异常；truncated 不判失败（已如实计数）
        ack.ok = (ack.provenance["failed"] == 0 and ack.summary["failed"] == 0
                  and not any(str(e).startswith("整体异常") for e in ack.errors))
        ack.provenance["status"] = ("ok" if ack.provenance["failed"] == 0
                                    else "partial")
        if not project:
            ack.note = ("未指定 project，仅通用库+provenance 独立表；"
                        "请传 project=<slug> 以同时落项目库。用户为权威源免审。")
        return ack

    # ---- 批次级回执块（每次构造全新 dict，避免跨调用共享可变状态）----
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_project_sync_block`。
    # 目的：封装内部步骤 `_project_sync_block`，限制实现细节的可见范围
    # 输入：`project`（str）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _project_sync_block(project: str) -> dict:
        return {"status": "skipped", "project": project, "stored": 0,
                "duplicate": 0, "deferred": 0, "failed": 0, "skipped": 0,
                "node_ids": [], "source_kind": "user", "note": ""}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_summary_block`。
    # 目的：封装内部步骤 `_summary_block`，限制实现细节的可见范围
    # 输入：无显式参数。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _summary_block() -> dict:
        return {"status": "skipped", "done": 0, "failed": 0, "skipped": 0,
                "summary_node_ids": [], "method": None}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_review_block`。
    # 目的：封装内部步骤 `_review_block`，限制实现细节的可见范围
    # 输入：无显式参数。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _review_block() -> dict:
        return {"decision": "ACCEPTED_DIRECT", "reviewer": "user_authoritative",
                "escalation_reason": None, "pending_id": None, "pending_count": 0,
                "note": "用户为权威源，跳过 judge（模型裁决），不入待审队列"}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_provenance_block`。
    # 目的：封装内部步骤 `_provenance_block`，限制实现细节的可见范围
    # 输入：无显式参数。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _provenance_block() -> dict:
        return {"status": "skipped", "rows_written": 0, "skipped": 0, "failed": 0,
                "note": "append-only 审计链；duplicate 记原 mem_id；rejected 不写"}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_detail`。
    # 目的：每条摘要：不含正文全文（控 token）。
    # 输入：`index`、`status`、`mem_id`、`mem_type`、`layers`、`p_status`、`s_status`、`prov_status`、`reason`，默认 `''`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _detail(index, status, mem_id, mem_type, layers,
                p_status, s_status, prov_status, reason="") -> dict:
        """每条摘要：不含正文全文（控 token）。"""
        d = {"index": index, "status": status, "mem_id": mem_id,
             "mem_type": mem_type, "layers": layers,
             "project_sync_status": p_status, "summary_status": s_status,
             "provenance_status": prov_status}
        if reason:
            d["reason"] = reason
        return d
