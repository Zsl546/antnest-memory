"""蚁巢召回相关性排序。

语言与运行环境：Python 3.11，仅使用标准库，可在完全离线的本地记忆中运行。
命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
文件目的：为中文为主、夹杂英文技术标识符的记忆库提供确定性、可解释的相关性打分，
          防止 SimHash 对长文本天然偏高而把无关内容放进召回结果。
主要实现逻辑：
  1. 把查询拆成中文 bigram、英文/数字整词和高价值短词；
  2. 用当前候选集的文档频率计算 IDF，降低“系统、项目、需要”等泛词权重；
  3. 先计算查询词覆盖率，再叠加完整短语命中、SimHash、来源多样性和时间权重；
  4. 低于相关性门槛的候选在进入最终排序前就被剔除。
方案优势：不依赖云模型或向量服务，结果确定、可回放；相比只比较 SimHash，
          本实现能区分“共享少量常见字词”和“真正讨论了查询对象”；
          相比把 BM25 阈值写死，本实现让任何单一外部来源都不能单独决定噪声。
输入与输出：输入为查询文本和活动记忆行；输出为可排序的相关性命中。
副作用：纯计算，不读写数据库、网络或文件。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢召回相关性排序。 语言与运行环境：Python 3.11，仅使用标准库，可在完全离线的本地记忆中运行。 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。 文件目的：为中文为主、夹杂英文技术标识符的记忆库提供确定性、可解释的相关性打分， 防止 SimHash 对长文本天然偏高而把无关内容放进召回结果。 主要实现逻辑： 1. 把查询拆成中文 bigram、英文/数字整词和高价值短词； 2. 用当前
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .dedup import hamming, simhash
from .fusion import temporal_weight
from .config import DecayConfig

_CJK_RE = re.compile(r"[\u3400-\u9fff]+")
_WORD_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_+.#-]*")

# 这些词在大多数查询里都可能出现，单独命中不能证明主题相关。
_WEAK_TERMS = frozenset({
    "这个", "那个", "一个", "我们", "你们", "他们", "什么", "怎么",
    "可以", "需要", "现在", "已经", "是否", "以及", "然后", "如果",
    "因为", "所以", "进行", "相关", "有关", "问题", "系统", "项目",
    "内容", "资料", "情况", "目前", "当前", "使用", "查看", "所有",
    "the", "and", "for", "with", "from", "that", "this", "into",
})


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LexicalHit`。
# 目的：一条记忆的词项相关性结果。 id：记忆主键。 score：0 到 1 的相关性分；完整短语命中可以超过纯覆盖率。 coverage：查询词权重中有多少在正文出现。 exact_phrase：去除空白和标点后的完整查询是否出现在正文中。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class LexicalHit:
    """一条记忆的词项相关性结果。

    id：记忆主键。
    score：0 到 1 的相关性分；完整短语命中可以超过纯覆盖率。
    coverage：查询词权重中有多少在正文出现。
    exact_phrase：去除空白和标点后的完整查询是否出现在正文中。
    """

    id: int
    score: float
    coverage: float
    exact_phrase: bool


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_compact`。
# 目的：压缩为小写字母、数字和汉字，用于完整短语命中判断。
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `''.join`、`re.findall`、`text.lower`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _compact(text: str) -> str:
    """压缩为小写字母、数字和汉字，用于完整短语命中判断。"""

    return "".join(re.findall(r"[\u3400-\u9fffA-Za-z0-9]+", text.lower()))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `query_terms`。
# 目的：提取查询词及基础权重。 中文连续片段使用 bigram，因为无需分词词典且能保留相邻词序； 单字查询保留单字。英文和数字按完整技术标识符保留，避免把 API、MCP 这类短标识符拆碎。弱词仍保留但降权，以便与强主题词共同计算覆盖率。
# 输入：`text`（str）。
# 输出：返回类型声明为 `dict[str, float]`。
# 副作用：函数体直接调用 `_CJK_RE.findall`、`text.lower`、`len`、`max`、`terms.get`、`range`、`_WORD_RE.findall`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def query_terms(text: str) -> dict[str, float]:
    """提取查询词及基础权重。

    中文连续片段使用 bigram，因为无需分词词典且能保留相邻词序；
    单字查询保留单字。英文和数字按完整技术标识符保留，避免把 API、MCP
    这类短标识符拆碎。弱词仍保留但降权，以便与强主题词共同计算覆盖率。
    """

    terms: dict[str, float] = {}
    for segment in _CJK_RE.findall(text.lower()):
        if len(segment) == 1:
            terms[segment] = max(terms.get(segment, 0.0), 1.0)
            continue
        for i in range(len(segment) - 1):
            token = segment[i:i + 2]
            weight = 0.2 if token in _WEAK_TERMS else 1.0
            terms[token] = max(terms.get(token, 0.0), weight)
    for token in _WORD_RE.findall(text.lower()):
        if len(token) < 2:
            continue
        weight = 0.2 if token in _WEAK_TERMS else 1.2
        terms[token] = max(terms.get(token, 0.0), weight)
    return terms


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `fts_terms`。
# 目的：生成安全的 FTS 查询词。 中文片段整体作为短语，英文标识符保留整词。旧版 unicode61 FTS 对中文 连续文本通常视作单一 token，因此这里同时返回完整片段；trigram FTS 会 用较长的子串完成真正的中文包含检索。
# 输入：`text`（str）、关键字参数 `min_length`（int），默认 `1`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `_CJK_RE.findall`、`text.lower`、`len`、`out.append`、`_WORD_RE.findall`、`list`、`dict.fromkeys`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def fts_terms(text: str, *, min_length: int = 1) -> list[str]:
    """生成安全的 FTS 查询词。

    中文片段整体作为短语，英文标识符保留整词。旧版 unicode61 FTS 对中文
    连续文本通常视作单一 token，因此这里同时返回完整片段；trigram FTS 会
    用较长的子串完成真正的中文包含检索。
    """

    out: list[str] = []
    for segment in _CJK_RE.findall(text.lower()):
        if len(segment) >= min_length:
            out.append(segment)
    for token in _WORD_RE.findall(text.lower()):
        if len(token) >= min_length:
            out.append(token)
    return list(dict.fromkeys(out))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `text_relevance`。
# 目的：计算一段独立文本对查询的覆盖率，供外部引擎结果过滤使用。 这里不对单个候选重新计算全局 IDF，避免“只有一段文本”时所有词都变成 稀有词；基础权重足以拒绝完全跑题的引擎返回，同时允许真实主题命中通过。
# 输入：`query`（str）、`text`（str）。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `query_terms`、`sum`、`weights.values`、`text.lower`、`weights.items`、`_compact`、`max`、`min`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def text_relevance(query: str, text: str) -> float:
    """计算一段独立文本对查询的覆盖率，供外部引擎结果过滤使用。

    这里不对单个候选重新计算全局 IDF，避免“只有一段文本”时所有词都变成
    稀有词；基础权重足以拒绝完全跑题的引擎返回，同时允许真实主题命中通过。
    """

    weights = query_terms(query)
    total = sum(weights.values())
    if total <= 0:
        return 0.0
    lowered = text.lower()
    matched = sum(weight for term, weight in weights.items() if term in lowered)
    coverage = matched / total
    compact_query = _compact(query)
    if compact_query and compact_query in _compact(text):
        coverage = max(coverage, min(1.0, coverage + 0.25))
    return coverage


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `rank_lexical`。
# 目的：按 IDF 加权覆盖率为所有候选记忆打分。 输入：查询、活动记忆行、SimHash 位数和可选固定时钟。 输出：仅包含达到最低覆盖率的候选，键为记忆 id。 实现：覆盖率是第一优先级；完整短语命中是强证据；SimHash 只在覆盖率 已达标后作为小幅加分，避免长文本共享少量字符就取得高分。 副作用：无；调用方负责把最终命中写回 access_log。
# 输入：`query`（str）、`rows`（list[dict]）、关键字参数 `simhash_bits`（int），默认 `64`、关键字参数 `now`（float | None），默认 `None`、关键字参数 `min_coverage`（float），默认 `0.2`。
# 输出：返回类型声明为 `dict[int, LexicalHit]`。
# 副作用：函数体直接调用 `query_terms`、`_compact`、`int`、`str(r.get('content', '')).lower`、`str`、`r.get`、`contents.items`、`max` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def rank_lexical(query: str, rows: list[dict], *,
                 simhash_bits: int = 64,
                 now: float | None = None,
                 min_coverage: float = 0.20) -> dict[int, LexicalHit]:
    """按 IDF 加权覆盖率为所有候选记忆打分。

    输入：查询、活动记忆行、SimHash 位数和可选固定时钟。
    输出：仅包含达到最低覆盖率的候选，键为记忆 id。
    实现：覆盖率是第一优先级；完整短语命中是强证据；SimHash 只在覆盖率
          已达标后作为小幅加分，避免长文本共享少量字符就取得高分。
    副作用：无；调用方负责把最终命中写回 access_log。
    """

    if not rows:
        return {}
    base_weights = query_terms(query)
    if not base_weights:
        return {}

    compact_query = _compact(query)
    contents = {int(r["id"]): str(r.get("content", "")).lower() for r in rows}
    compacts = {mid: _compact(text) for mid, text in contents.items()}

    # IDF 让只在少数记忆中出现的主题词拥有更高区分力。
    n_docs = max(1, len(rows))
    weighted: dict[str, float] = {}
    for term, base in base_weights.items():
        df = sum(1 for text in contents.values() if term in text)
        idf = math.log((n_docs + 1.0) / (df + 1.0)) + 1.0
        weighted[term] = base * idf
    total_weight = sum(weighted.values())
    if total_weight <= 0:
        return {}

    query_simhash = simhash(query, simhash_bits)
    now_value = now if now is not None else 0.0
    hits: dict[int, LexicalHit] = {}
    for row in rows:
        mid = int(row["id"])
        text = contents[mid]
        matched = sum(weight for term, weight in weighted.items() if term in text)
        coverage = matched / total_weight
        exact_phrase = bool(compact_query and compact_query in compacts[mid])

        # 完整短语足以绕过普通覆盖率门槛；否则至少要有三成查询权重命中。
        if not exact_phrase and coverage < min_coverage:
            continue

        sim = 1.0 - hamming(
            query_simhash, int(row.get("simhash", 0) or 0)
        ) / simhash_bits
        temporal = 0.0
        if now_value:
            temporal = min(1.0, max(0.0, temporal_weight(
                row, DecayConfig(), now_value) / 2.0))
        score = coverage * 0.82 + (0.22 if exact_phrase else 0.0)
        if sim >= 0.82:
            score += (sim - 0.82) * 0.35
        score += temporal * 0.03
        hits[mid] = LexicalHit(
            id=mid,
            score=min(1.0, score),
            coverage=coverage,
            exact_phrase=exact_phrase,
        )
    return hits


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `combine_score`。
# 目的：把主相关性与辅助信号合成最终分。 相关性占绝对主导；来源数量和 RRF 只用于同等相关候选中打破平局。 这样即便三个外部引擎同时返回同一段无关文本，也不能压过本地精确命中。
# 输入：关键字参数 `relevance`（float）、关键字参数 `simhash_similarity`（float）、关键字参数 `source_count`（int）、关键字参数 `rrf_rank_score`（float）、关键字参数 `temporal`（float）。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `min`、`max`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def combine_score(*, relevance: float, simhash_similarity: float,
                  source_count: int, rrf_rank_score: float,
                  temporal: float) -> float:
    """把主相关性与辅助信号合成最终分。

    相关性占绝对主导；来源数量和 RRF 只用于同等相关候选中打破平局。
    这样即便三个外部引擎同时返回同一段无关文本，也不能压过本地精确命中。
    """

    rrf_component = min(1.0, max(0.0, rrf_rank_score))
    source_component = min(3, max(0, source_count)) / 3.0
    return min(1.0, relevance * 0.78
               + max(0.0, min(1.0, simhash_similarity)) * 0.07
               + source_component * 0.07
               + rrf_component * 0.05
               + max(0.0, min(1.0, temporal)) * 0.03)
