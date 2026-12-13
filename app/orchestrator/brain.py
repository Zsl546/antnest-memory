"""NeuroBrain：五工具的统一门面。Codex 只面对这一个入口，而非五个互相打架的入口。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：NeuroBrain：五工具的统一门面。Codex 只面对这一个入口，而非五个互相打架的入口。
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import time
import json
from dataclasses import dataclass

from .config import Config
from .store import MemoryStore
from .dedup import Deduper
from .gate import QualityGate
from .router import EngineRouter, classify_type
from .fusion import rrf_fuse, temporal_weight
from .config import DecayConfig


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `RememberResult`。
# 目的：定义 `RememberResult` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class RememberResult:
    status: str           # stored / duplicate / rejected
    mem_id: int | None
    reason: str
    mem_type: str = ""
    layers: list | None = None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `NeuroBrain`。
# 目的：定义 `NeuroBrain` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `Config`、`MemoryStore`、`Deduper`、`QualityGate`、`EngineRouter`、`load_config`、`fb_stats(self.store.conn).get`、`fb_stats` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class NeuroBrain:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（Config | None），默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `Config`、`MemoryStore`、`Deduper`、`QualityGate`、`EngineRouter`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.store = MemoryStore(self.cfg)
        self.deduper = Deduper(self.cfg.dedup)
        self.gate = QualityGate(self.cfg.gate)
        self.router = EngineRouter(self.cfg, self.store)

    # ---------- 【全开关通电】S3 / A3 接线（fail-safe，异常逐字回退原路径）----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_effective_deduper`。
    # 目的：A3：adaptive_enabled 时用反馈统计生成有界自适应阈值；否则原 deduper。
    # 输入：实例自身。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `load_config`、`fb_stats(self.store.conn).get`、`fb_stats`、`by.get`、`dp.effective_dedup_config`、`dp.load_policy`、`Deduper`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _effective_deduper(self):
        """A3：adaptive_enabled 时用反馈统计生成有界自适应阈值；否则原 deduper。"""
        try:
            from .hardening.hardening_config import load_config
            from .hardening import dedup_policy as dp
            from .hardening.feedback import stats as fb_stats
            hc = load_config()
            if not (hc.enabled and hc.dedup.adaptive_enabled):
                return self.deduper
            by = fb_stats(self.store.conn).get("by_signal", {})
            fstats = {"n_harmful": by.get("harmful", 0),
                      "n_not_useful": by.get("not_useful", 0),
                      "n_useful": by.get("useful", 0),
                      "n_accepted": by.get("accepted", 0)}
            eff = dp.effective_dedup_config(
                self.cfg.dedup, dp.load_policy(hc), feedback_stats=fstats,
                conn=self.store.conn, now_fn=time.time)
            return Deduper(eff)
        except Exception:
            return self.deduper

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_dedup_candidates`。
    # 目的：S3：fingerprint_index.enabled 时用 LSH 预筛候选超集；否则全量扫描。
    # 输入：实例自身、`content`（str）、`eh`（str）、`sh`（int）。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `load_config`、`prefilter`、`content.strip`、`IndexConfig`、`self.store.all_fingerprints`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _dedup_candidates(self, content: str, eh: str, sh: int):
        """S3：fingerprint_index.enabled 时用 LSH 预筛候选超集；否则全量扫描。"""
        try:
            from .hardening.hardening_config import load_config
            from .hardening.fingerprint_index import prefilter, IndexConfig
            hc = load_config()
            if hc.enabled and hc.fingerprint_index.enabled:
                return prefilter(self, content.strip(), cfg=IndexConfig(
                    bands=hc.fingerprint_index.bands,
                    strict_recall=hc.fingerprint_index.strict_recall,
                    max_token_postings=hc.fingerprint_index.max_token_postings))
        except Exception:
            pass
        return self.store.all_fingerprints()

    # ---------- 写入：门控 → 去重 → 分类 → 分层路由 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `remember`。
    # 目的：实现 `remember` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`content`（str）、关键字参数 `mem_type`（str | None），默认 `None`、关键字参数 `importance`（float），默认 `1.0`、关键字参数 `skip_dedup`（bool），默认 `False`。
    # 输出：返回类型声明为 `RememberResult`。
    # 副作用：函数体直接调用 `self.gate.evaluate`、`RememberResult`、`self._effective_deduper`、`deduper.fingerprint`、`classify_type`、`self.router.target_layers`、`self.store.locked`、`self._dedup_candidates` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后上下文资源管理，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def remember(self, content: str, *, mem_type: str | None = None,
                 importance: float = 1.0, skip_dedup: bool = False) -> RememberResult:
        g = self.gate.evaluate(content)
        if not g.passed:
            return RememberResult("rejected", None, g.reason)

        deduper = self._effective_deduper()
        eh, sh = deduper.fingerprint(content)
        mt = mem_type or classify_type(content)          # 纯 CPU，移出锁
        layers = self.router.target_layers(mt)          # 只读 cfg，移出锁
        mid = None
        # [R2·V3] 判重 + 原子插入同处 RLock 临界区（RLock 可重入）；网络投递留在锁外。
        with self.store.locked():
            if not skip_dedup:
                rows = self._dedup_candidates(content, eh, sh)
                dup = deduper.is_duplicate(content.strip(), eh, sh, rows)
                if dup is not None:
                    self.store.touch(dup)
                    return RememberResult("duplicate", dup, "语义重复，已合并并提升原记忆权重")
            status, mid = self.store.insert_if_absent(
                exact_hash=eh, simhash=sh, content=content.strip(), mem_type=mt,
                layers=layers, quality=g.score, importance=importance)
            if status == "duplicate":                    # 并发窗口：另一线程已入库
                self.store.touch(mid)
                return RememberResult("duplicate", mid, "并发竞争：同一事实已由另一线程入库")
        for layer in layers:
            payload = {"content": content.strip(), "mem_type": mt, "id": mid}
            dres = self.router.dispatch(layer, payload)
            # [批次2] 仅当同步投递失败时入重试队列；成功路径零影响
            if isinstance(dres, dict) and dres.get("status") == "error":
                try:
                    self.store.outbox_enqueue(layer, payload, dres.get("error", ""))
                except Exception:
                    pass
        return RememberResult("stored", mid, "已入库", mt, layers)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `correct`。
    # 目的：冲突消解：新事实 supersede 旧事实，保留完整审计链而非删除。
    # 输入：实例自身、`old_id`（int）、`new_content`（str）、`reason`（str），默认 `''`。
    # 输出：返回类型声明为 `RememberResult`。
    # 副作用：函数体直接调用 `self.store.exists`、`RememberResult`、`self.remember`、`self.store.supersede`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def correct(self, old_id: int, new_content: str, reason: str = "") -> RememberResult:
        """冲突消解：新事实 supersede 旧事实，保留完整审计链而非删除。"""
        # [R2·V7] 前置存在性校验：不存在时不写新记忆、不写 supersede_log。
        if not self.store.exists(old_id):
            return RememberResult("not_found", None,
                                  f"旧记忆 id={old_id} 不存在，未建立纠正链")
        res = self.remember(new_content, mem_type="fact", importance=1.2, skip_dedup=True)
        if res.status == "stored":
            self.store.supersede(old_id, res.mem_id, reason)
        return res

    # ---------- 检索：本地语义召回 + 时间衰减 + RRF 融合 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall`。
    # 目的：实现 `recall` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、`top_k`（int | None），默认 `None`、`touch`（bool），默认 `True`。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `simhash`、`time.time`、`self.store.active_rows`、`hamming`、`int`、`max`、`temporal_weight`、`DecayConfig` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后状态准备，然后循环处理，然后异常处理或降级，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall(self, query: str, top_k: int | None = None,
               touch: bool = True) -> list[dict]:
        # [R2·V6] 前置校验：top_k<=0 直接返回空，避免 or 真值陷阱且无任何副作用。
        if top_k is not None and top_k <= 0:
            return []
        if not str(query or "").strip():
            return []
        limit = self.cfg.fusion.max_results if top_k is None else top_k  # 显式化，消除 or 陷阱
        from .dedup import simhash, hamming, jaccard
        from .retrieval import (
            LexicalHit, combine_score, fts_terms, rank_lexical, text_relevance,
        )
        qsh = simhash(query, self.cfg.dedup.simhash_bits)
        now = time.time()
        rows = self.store.active_rows()
        row_by_id = {int(r["id"]): r for r in rows}

        # 词项覆盖率是主信号。先执行相关性门槛，避免长文本仅因共享
        # 少量常见字词就在 SimHash 上获得虚高相似度。
        lexical = rank_lexical(
            query, rows, simhash_bits=self.cfg.dedup.simhash_bits, now=now,
            min_coverage=self.cfg.fusion.min_relevance)
        rankings: dict[str, list[int]] = {
            "lexical": [hit.id for hit in sorted(
                lexical.values(), key=lambda h: h.score, reverse=True)]
        }

        # unicode61 负责英文词和完整中文片段；trigram 负责中文包含关系。
        # 它们只提供候选排名，最终仍必须通过词项相关性门槛。
        unicode_terms = fts_terms(query, min_length=1)
        trigram_terms = fts_terms(query, min_length=3)
        fts_ids = self.store.fts_search_terms(
            unicode_terms, max(limit * 4, 24), table="memories_fts")
        tri_ids = self.store.fts_search_terms(
            trigram_terms, max(limit * 4, 24), table="memories_fts_trigram")
        if fts_ids:
            rankings["fts"] = fts_ids
        if tri_ids:
            rankings["trigram"] = tri_ids

        # SimHash 只接纳非常接近的近重复或轻微改写，不再使用 >0.5 的宽松阈值。
        sim_ids: list[int] = []
        for row in rows:
            sim = max(0.0, 1.0 - hamming(
                qsh, int(row["simhash"])) / self.cfg.dedup.simhash_bits)
            if sim >= self.cfg.fusion.simhash_candidate:
                sim_ids.append(int(row["id"]))
        if sim_ids:
            rankings["simhash"] = sim_ids

        # ---- [批次1] 引擎读回融合（纯加法；失败静默退回原状，降级模式零影响）----
        external_by_content: dict[str, dict] = {}
        try:
            if not self.cfg.degraded():
                from .engine_reader import EngineReader
                engine_hits = EngineReader(self.cfg).recall_all(
                    query, limit)
                # [批次3] 幽灵记忆过滤：引擎里被 correct 否定但没撤回的旧版本，读回时剔除。
                ghosts = self.store.superseded_contents()
                for src, texts in engine_hits.items():
                    source_ids: list[int] = []
                    for text in texts:
                        if any(text == g or jaccard(
                                text, g, self.cfg.dedup.simhash_token) >= 0.8
                               for g in ghosts):
                            continue  # 命中被否定内容，丢弃这条幽灵记忆
                        relevance = text_relevance(query, text)
                        if relevance < self.cfg.fusion.external_min_relevance:
                            continue
                        matched_id = None
                        for r in rows:
                            if text == r["content"] or jaccard(
                                    text, r["content"], self.cfg.dedup.simhash_token) >= 0.75:
                                matched_id = int(r["id"])
                                break
                        if matched_id is not None:
                            source_ids.append(matched_id)
                            # 引擎可补足覆盖率略低但主题确实重合的本地事实，
                            # 仍必须通过 external_min_relevance 门槛。
                            if matched_id not in lexical:
                                lexical[matched_id] = LexicalHit(
                                    matched_id, relevance, relevance, False)
                        else:
                            external_by_content[text] = {
                                "id": None,
                                "score": round(relevance, 4),
                                "type": f"external_{src}",
                                "layers": ["external"],
                                "content": text,
                            }
                    if source_ids:
                        rankings[f"engine:{src}"] = list(dict.fromkeys(source_ids))
        except Exception:
            pass  # 引擎读回任何异常都不影响本地召回（向后兼容的核心保证）

        # RRF 只用于同等相关候选之间的并列打破，不覆盖主相关性。
        fused = rrf_fuse(rankings, self.cfg.fusion)
        max_rrf = max((score for _mid, score in fused), default=0.0) or 1.0
        rrf_score = {mid: score / max_rrf for mid, score in fused}
        source_count: dict[int, int] = {}
        for ids in rankings.values():
            for mid in set(ids):
                source_count[mid] = source_count.get(mid, 0) + 1

        ranked: list[tuple[int, float]] = []
        for mid, hit in lexical.items():
            row = row_by_id.get(mid)
            if row is None:
                continue
            sim = max(0.0, 1.0 - hamming(
                qsh, int(row["simhash"])) / self.cfg.dedup.simhash_bits)
            temporal = min(1.0, max(0.0, temporal_weight(
                row, DecayConfig(), now) / 2.0))
            score = combine_score(
                relevance=hit.score,
                simhash_similarity=sim,
                source_count=source_count.get(mid, 1),
                rrf_rank_score=rrf_score.get(mid, 0.0),
                temporal=temporal,
            )
            if score >= self.cfg.fusion.score_threshold:
                ranked.append((mid, score))
        ranked.sort(key=lambda item: (-item[1], item[0]))

        results = []
        for mid, score in ranked[: limit]:
            row = row_by_id[mid]
            # 【档0】呈递是只读投影；touch=False 时不做 access_count/access_log 写放大。
            if touch:
                self.store.touch(mid, query)
            results.append({
                "id": mid, "score": round(score, 4), "type": row["mem_type"],
                "layers": json.loads(row["layers"]), "content": row["content"],
            })
        # 引擎独有记忆（本地无对应）以影子条目附加，字段结构与本地完全一致
        external_items = sorted(
            external_by_content.values(), key=lambda item: item["score"], reverse=True)
        results.extend(external_items[:max(0, limit - len(results))])
        return results

    # ---------- 维护：衰减归档 + Obsidian 投影 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `maintain`。
    # 目的：周期性维护：把长期无人访问的记忆归档，防止陈旧噪音污染检索。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `time.time`、`self.store.active_rows`、`temporal_weight`、`DecayConfig`、`self.store.archive`、`self.store.stats`、`self.store.prune_logs`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def maintain(self) -> dict:
        """周期性维护：把长期无人访问的记忆归档，防止陈旧噪音污染检索。"""
        now = time.time()
        archived = 0
        for r in self.store.active_rows():
            w = temporal_weight(r, DecayConfig(), now)
            if w < self.cfg.decay.archive_below:
                self.store.archive(r["id"])
                archived += 1
        result = {"archived": archived, "stats": self.store.stats()}
        # [批次4] 顺带清理过期访问日志（纯加法，扩充返回字段）
        try:
            result["prune"] = self.store.prune_logs()
        except Exception:
            pass
        return result

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `snapshot_to_vault`。
    # 目的：把 active 记忆投影为 Obsidian Markdown（单向：引擎→ vault，防反向污染）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `os.makedirs`、`os.path.join`、`self.store.active_rows`、`by_type.setdefault(r['mem_type'], []).append`、`by_type.setdefault`、`by_type.items`、`open`、`f.write`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def snapshot_to_vault(self) -> int:
        """把 active 记忆投影为 Obsidian Markdown（单向：引擎→ vault，防反向污染）。"""
        vault = self.cfg.vault_path
        for sub in ("01-海马体-事实", "02-皮层-心智模型", "03-索引"):
            os.makedirs(os.path.join(vault, sub), exist_ok=True)
        rows = self.store.active_rows()
        by_type: dict[str, list] = {}
        for r in rows:
            by_type.setdefault(r["mem_type"], []).append(r)
        count = 0
        for mt, items in by_type.items():
            sub = "01-海马体-事实" if mt in ("fact", "experience", "temporal") else "02-皮层-心智模型"
            path = os.path.join(vault, sub, f"{mt}.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"# {mt} 记忆（引擎投影 · 只读）\n\n")
                f.write("> 本文件由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖。\n\n")
                for r in items:
                    f.write(f"- [id:{r['id']}] {r['content']}  \n")
                    f.write(f"  - 质量 {r['quality']} · 层 {r['layers']} · 访问 {r['access_count']} 次\n")
                    count += 1
        # 写入总索引
        with open(os.path.join(vault, "03-索引", "MEMORY-INDEX.md"), "w", encoding="utf-8") as f:
            f.write("# 记忆总索引\n\n")
            for r in rows:
                f.write(f"| {r['id']} | {r['mem_type']} | {r['content'][:40]} |\n")
        return count

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.cfg.degraded`、`self.store.stats`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def status(self) -> dict:
        return {
            "degraded_mode": self.cfg.degraded(),
            "engines": {"hindsight": self.cfg.enable_hindsight,
                        "lore": self.cfg.enable_lore,
                        "lore_kb": True, "mos": self.cfg.enable_mos,
                        "obsidian": True},
            "db_path": self.cfg.db_path,
            **self.store.stats(),
        }
