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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S3 · 去重全库扫描退化 —— 强化（LSH 指纹索引 + 高召回预筛，设计 §3）。 纯加法：只读 all_fingerprints() 返回值，不写库；复用既有 Deduper.is_duplicate 做精确判定，索引只缩小 candidates 入参，不改变重复判定语义。红线零触碰。 算法： 1) 精确哈希 O(1) 字典，命中即单候选。 2) LSH 汉明分支：64 位 simhash 切 bands 段，桶键 (band_i, 段值)。汉明距离≤阈值 最多影响阈
# 主要实现逻辑：先加载依赖与符号，定义 2 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .. import dedup as dedup_mod


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `IndexConfig`。
# 目的：定义 `IndexConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class IndexConfig:
    bands: int = 8                    # 64 位 simhash 切 8 段 × 8 位
    token_index_enabled: bool = True  # bigram 倒排保 Jaccard 分支召回
    strict_recall: bool = True        # True=candidates 为超集；False=仅汉明分支
    max_token_postings: int = 200     # 单 token 倒排链截断


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FingerprintIndex`。
# 目的：候选预筛索引；rows 形状与 store.all_fingerprints() 一致。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `list`、`IndexConfig`、`set`、`time.perf_counter`、`self.exact.clear`、`self.buckets.clear`、`self.postings.clear`、`self.degraded_tokens.clear` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class FingerprintIndex:
    """候选预筛索引；rows 形状与 store.all_fingerprints() 一致。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`rows`（list[tuple]）、`cfg`（IndexConfig | None），默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `list`、`IndexConfig`、`set`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, rows: list[tuple], cfg: IndexConfig | None = None):
        self.rows = list(rows)
        self.cfg = cfg or IndexConfig()
        self.exact: dict[str, tuple] = {}
        self.buckets: dict[tuple[int, int], list[tuple]] = {}
        self.postings: dict[str, list[tuple]] = {}
        self.degraded_tokens: set[str] = set()
        self._built = False
        self.build_ms = 0.0

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `build`。
    # 目的：根据输入组合并返回完整结构
    # 输入：实例自身。
    # 输出：返回类型声明为 `'FingerprintIndex'`。
    # 副作用：函数体直接调用 `time.perf_counter`、`self.exact.clear`、`self.buckets.clear`、`self.postings.clear`、`self.degraded_tokens.clear`、`max`、`int`、`self.exact.setdefault` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `candidates`。
    # 目的：返回候选 rows 超集（strict_recall）；调用方再跑 is_duplicate 精确判定。
    # 输入：实例自身、`text`（str）、`eh`（str）、`sh`（int）。
    # 输出：返回类型声明为 `list[tuple]`。
    # 副作用：函数体直接调用 `self.build`、`max`、`int`、`range`、`self.buckets.get`、`id`、`set`、`dedup_mod.tokenize` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stats`。
    # 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `len`、`self.buckets.values`、`self.postings.values`、`round`、`sum`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stats(self) -> dict:
        sizes = [len(v) for v in self.buckets.values()]
        post_sizes = [len(v) for v in self.postings.values()]
        return {"rows": len(self.rows), "bands": self.cfg.bands,
                "buckets": len(self.buckets),
                "avg_postings": round(sum(post_sizes) / len(post_sizes), 2) if post_sizes else 0.0,
                "degraded_tokens": sorted(self.degraded_tokens),
                "strict_recall": self.cfg.strict_recall,
                "build_ms": self.build_ms}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prefilter`。
# 目的：预筛入口；任何异常回退全扫描（与 FTS5 失败回退同范式）。
# 输入：`brain`、`text`（str）、`index`（FingerprintIndex | None），默认 `None`、关键字参数 `cfg`（IndexConfig | None），默认 `None`。
# 输出：返回类型声明为 `list[tuple]`。
# 副作用：函数体直接调用 `brain.store.all_fingerprints`、`FingerprintIndex(rows, cfg).build`、`FingerprintIndex`、`dedup_mod.exact_hash`、`dedup_mod.simhash`、`idx.candidates`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
