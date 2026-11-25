"""NeuroBrain：五工具的统一门面。Codex 只面对这一个入口，而非五个互相打架的入口。"""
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


@dataclass
class RememberResult:
    status: str           # stored / duplicate / rejected
    mem_id: int | None
    reason: str
    mem_type: str = ""
    layers: list | None = None


class NeuroBrain:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.store = MemoryStore(self.cfg)
        self.deduper = Deduper(self.cfg.dedup)
        self.gate = QualityGate(self.cfg.gate)
        self.router = EngineRouter(self.cfg, self.store)

    # ---------- 【全开关通电】S3 / A3 接线（fail-safe，异常逐字回退原路径）----------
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
    def recall(self, query: str, top_k: int | None = None,
               touch: bool = True) -> list[dict]:
        # [R2·V6] 前置校验：top_k<=0 直接返回空，避免 or 真值陷阱且无任何副作用。
        if top_k is not None and top_k <= 0:
            return []
        limit = self.cfg.fusion.max_results if top_k is None else top_k  # 显式化，消除 or 陷阱
        from .dedup import simhash, hamming
        qsh = simhash(query, self.cfg.dedup.simhash_bits)
        now = time.time()
        rows = self.store.active_rows()

        # 语义相似分（SimHash 汉明距离）
        candidates = []
        for r in rows:
            dist = hamming(qsh, int(r["simhash"]))
            sim = max(0.0, 1.0 - dist / self.cfg.dedup.simhash_bits)
            tw = temporal_weight(r, DecayConfig(), now)
            combined = sim * 0.6 + tw * 0.4
            if sim > 0.5 or query.strip() in r["content"]:  # 粗召回
                candidates.append((r["id"], combined))
        fused = rrf_fuse({"local": [mid for mid, _ in candidates]}, self.cfg.fusion,
                         score_provider=lambda mid: dict(candidates).get(mid, 0.0))

        # ---- [批次1] 引擎读回融合（纯加法；失败静默退回原状，降级模式零影响）----
        external_items: list[dict] = []
        try:
            if not self.cfg.degraded():
                from .engine_reader import EngineReader
                from .dedup import jaccard
                engine_hits = EngineReader(self.cfg).recall_all(
                    query, limit)
                # [批次3] 幽灵记忆过滤：引擎里被 correct 否定但没撤回的旧版本，读回时剔除
                ghosts = self.store.superseded_contents()
                boost: dict[int, float] = {}
                for src, texts in engine_hits.items():
                    for text in texts:
                        if any(text == g or jaccard(text, g, self.cfg.dedup.simhash_token) >= 0.8
                               for g in ghosts):
                            continue  # 命中被否定内容，丢弃这条幽灵记忆
                        matched = False
                        for r in rows:
                            if text == r["content"] or jaccard(
                                    text, r["content"], self.cfg.dedup.simhash_token) >= 0.75:
                                boost[r["id"]] = boost.get(r["id"], 0.0) + 0.15
                                matched = True
                                break
                        if not matched:
                            external_items.append({
                                "id": None, "score": 0.0, "type": f"external_{src}",
                                "layers": ["external"], "content": text,
                            })
                for mid, b in boost.items():
                    if mid in fused:
                        fused[mid] += b
                fused = sorted(fused.items(), key=lambda x: x[1], reverse=True)
        except Exception:
            pass  # 引擎读回任何异常都不影响本地召回（向后兼容的核心保证）

        results = []
        for mid, score in fused[: limit]:
            if score < self.cfg.fusion.score_threshold:
                continue
            row = self.store.get(mid)
            # 【档0】呈递是只读投影；touch=False 时不做 access_count/access_log 写放大。
            if touch:
                self.store.touch(mid, query)
            results.append({
                "id": mid, "score": round(score, 4), "type": row["mem_type"],
                "layers": json.loads(row["layers"]), "content": row["content"],
            })
        # 引擎独有记忆（本地无对应）以影子条目附加，字段结构与本地完全一致
        for it in external_items:
            it["score"] = round(self.cfg.fusion.score_threshold, 4)
        results.extend(external_items[:max(0, limit - len(results))])
        return results

    # ---------- 维护：衰减归档 + Obsidian 投影 ----------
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
