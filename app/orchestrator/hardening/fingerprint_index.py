"""S3 · 去重全库扫描退化 —— 强化（LSH 指纹索引 + 高召回预筛，设计 §3）。

纯加法：只读 all_fingerprints() 返回值，不写库；复用既有 Deduper.is_duplicate
做精确判定，索引只缩小 candidates 入参，不改变重复判定语义。红线零触碰。

算法：
  1) 精确哈希 O(1) 字典，命中即单候选。
  2) LSH 汉明分支：64 位 simhash 切 bands 段，桶键 (band_i, 段值)。汉明距离≤阈值
     最多影响阈值个段 → 至少若干段完全一致（鸽巢原理），任一段命中即得超集。
  3) Jaccard 后备：dedup.tokenize(text,'bigram') 倒排，查询取并集，与 LSH 取并集（strict_recall）。
     高频 token 链按 max_token_postings 截断 → 标记 degraded_tokens，诚实报告漏召回风险。
  4) prefilter 内部异常 → 回退 brain.store.all_fingerprints()（与 FTS5 回退同范式）。

零污染：索引只读合成数据；bench 脚本 --temp-only 强制临时库。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .. import dedup as dedup_mod


@dataclass
class IndexConfig:
    bands: int = 8                    # 64 位 simhash 切 8 段 × 8 位
    token_index_enabled: bool = True  # bigram 倒排保 Jaccard 分支召回
    strict_recall: bool = True        # True=candidates 为超集；False=仅汉明分支
    max_token_postings: int = 200     # 单 token 倒排链截断


class FingerprintIndex:
    """候选预筛索引；rows 形状与 store.all_fingerprints() 一致。"""

    def __init__(self, rows: list[tuple], cfg: IndexConfig | None = None):
        self.rows = list(rows)
        self.cfg = cfg or IndexConfig()
        self.exact: dict[str, tuple] = {}
        self.buckets: dict[tuple[int, int], list[tuple]] = {}
        self.postings: dict[str, list[tuple]] = {}
        self.degraded_tokens: set[str] = set()
        self._built = False
        self.build_ms = 0.0

    def build(self) -> "FingerprintIndex":
        t0 = time.perf_counter()
        self.exact.clear(); self.buckets.clear(); self.postings.clear()
        self.degraded_tokens.clear()
        bits = 64
        bands = max(1, int(self.cfg.bands))
        width = max(1, bits // bands)
        for row in self.rows:
            try:
                mid, eh, sh, content = row[0], row[1], int(row[2]), row[3]
            except (ValueError, TypeError, IndexError):
                continue
            self.exact.setdefault(eh, row)
            for i in range(bands):
                seg = (sh >> (i * width)) & ((1 << width) - 1)
                self.buckets.setdefault((i, seg), []).append(row)
            if self.cfg.token_index_enabled:
                for tok in set(dedup_mod.tokenize(str(content), "bigram")):
                    lst = self.postings.setdefault(tok, [])
                    if len(lst) < int(self.cfg.max_token_postings):
                        lst.append(row)
                    else:
                        self.degraded_tokens.add(tok)
        self._built = True
        self.build_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return self

    def candidates(self, text: str, eh: str, sh: int) -> list[tuple]:
        """返回候选 rows 超集（strict_recall）；调用方再跑 is_duplicate 精确判定。"""
        if not self._built:
            self.build()
        # [R2·V5] exact O(1) fast path：exact 命中项本就在候选第 0 位，
        # 返回单候选与返回近全库超集对 is_duplicate 判定完全等价，省去构造超集开销。
        if eh in self.exact:
            return [self.exact[eh]]
        picked: dict[int, tuple] = {}
        bits = 64
        bands = max(1, int(self.cfg.bands))
        width = max(1, bits // bands)
        for i in range(bands):
            seg = (int(sh) >> (i * width)) & ((1 << width) - 1)
            for row in self.buckets.get((i, seg), []):
                picked[id(row)] = row
        if self.cfg.strict_recall and self.cfg.token_index_enabled:
            for tok in set(dedup_mod.tokenize(str(text), "bigram")):
                for row in self.postings.get(tok, []):
                    picked[id(row)] = row
        # [R2·V5] 未命中时按与 query 的汉明距离升序，让最相似候选靠前，
        # 使 is_duplicate 的 hamming/jaccard 早退尽快发生（不改变候选集合）。
        return sorted(picked.values(),
                      key=lambda r: dedup_mod.hamming(int(sh), int(r[2])))

    def stats(self) -> dict:
        sizes = [len(v) for v in self.buckets.values()]
        post_sizes = [len(v) for v in self.postings.values()]
        return {"rows": len(self.rows), "bands": self.cfg.bands,
                "buckets": len(self.buckets),
                "avg_postings": round(sum(post_sizes) / len(post_sizes), 2) if post_sizes else 0.0,
                "degraded_tokens": sorted(self.degraded_tokens),
                "strict_recall": self.cfg.strict_recall,
                "build_ms": self.build_ms}


def prefilter(brain, text: str, index: FingerprintIndex | None = None,
              *, cfg: IndexConfig | None = None) -> list[tuple]:
    """预筛入口；任何异常回退全扫描（与 FTS5 失败回退同范式）。"""
    try:
        rows = brain.store.all_fingerprints()
        idx = index or FingerprintIndex(rows, cfg).build()
        eh, sh = dedup_mod.exact_hash(text), dedup_mod.simhash(text)
        return idx.candidates(text, eh, sh)
    except Exception:
        return brain.store.all_fingerprints()
