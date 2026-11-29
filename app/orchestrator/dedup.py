"""语义去重引擎：SimHash + 汉明距离，杜绝重复记忆污染。

纯标准库实现，无 Key 可用。中文采用 bigram，英文采用词切分。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语义去重引擎：SimHash + 汉明距离，杜绝重复记忆污染。 纯标准库实现，无 Key 可用。中文采用 bigram，英文采用词切分。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import re
from typing import Iterable

from .config import DedupConfig

_SEG_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `tokenize`。
# 目的：切分 token。中文连续串按 bigram（保留上下文顺序），英文/数字按整词。
# 输入：`text`（str）、`mode`（str），默认 `'bigram'`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `_SEG_RE.findall`、`text.lower`、`len`、`tokens.append`、`tokens.extend`、`range`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def tokenize(text: str, mode: str = "bigram") -> list[str]:
    """切分 token。中文连续串按 bigram（保留上下文顺序），英文/数字按整词。"""
    tokens: list[str] = []
    for seg in _SEG_RE.findall(text.lower()):
        if "\u4e00" <= seg[0] <= "\u9fff":
            if mode == "bigram":
                if len(seg) == 1:
                    tokens.append(seg)
                else:
                    tokens.extend(seg[i:i + 2] for i in range(len(seg) - 1))
            else:
                tokens.extend(seg)
        else:
            tokens.append(seg)
    return tokens or [text.lower()]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `jaccard`。
# 目的：token 集合 Jaccard 相似度，作为 SimHash 之外的稳健后备判据。
# 输入：`a`（str）、`b`（str）、`mode`（str），默认 `'bigram'`。
# 输出：返回类型声明为 `float`。
# 副作用：函数体直接调用 `set`、`tokenize`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def jaccard(a: str, b: str, mode: str = "bigram") -> float:
    """token 集合 Jaccard 相似度，作为 SimHash 之外的稳健后备判据。"""
    sa, sb = set(tokenize(a, mode)), set(tokenize(b, mode))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `exact_hash`。
# 目的：实现 `exact_hash` 对应的单一职责，供模块内或外部调用
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.strip().encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.strip().encode`、`text.strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def exact_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `simhash`。
# 目的：64 位 SimHash：每个 token 的 hash 累加成向量，取符号位。
# 输入：`text`（str）、`bits`（int），默认 `64`、`mode`（str），默认 `'bigram'`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `tokenize`、`freq.get`、`freq.items`、`int.from_bytes`、`hashlib.md5(token.encode('utf-8')).digest`、`hashlib.md5`、`token.encode`、`range`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def simhash(text: str, bits: int = 64, mode: str = "bigram") -> int:
    """64 位 SimHash：每个 token 的 hash 累加成向量，取符号位。"""
    tokens = tokenize(text, mode)
    if not tokens:
        return 0
    # 词频作为权重
    freq: dict[str, int] = {}
    for t in tokens:
        freq[t] = freq.get(t, 0) + 1
    vector = [0] * bits
    for token, weight in freq.items():
        h = int.from_bytes(hashlib.md5(token.encode("utf-8")).digest()[:8], "big")
        for i in range(bits):
            vector[i] += weight if (h >> i) & 1 else -weight
    value = 0
    for i in range(bits):
        if vector[i] > 0:
            value |= 1 << i
    return value


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `hamming`。
# 目的：实现 `hamming` 对应的单一职责，供模块内或外部调用
# 输入：`a`（int）、`b`（int）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `(a ^ b).bit_count`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Deduper`。
# 目的：定义 `Deduper` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `exact_hash`、`simhash`、`hamming`、`jaccard`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class Deduper:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（DedupConfig）。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg: DedupConfig):
        self.cfg = cfg

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `fingerprint`。
    # 目的：实现 `fingerprint` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`text`（str）。
    # 输出：返回类型声明为 `tuple[str, int]`。
    # 副作用：函数体直接调用 `exact_hash`、`simhash`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def fingerprint(self, text: str) -> tuple[str, int]:
        return exact_hash(text), simhash(text, self.cfg.simhash_bits, self.cfg.simhash_token)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `is_duplicate`。
    # 目的：返回重复项的 id；精确哈希 → 汉明距离 → Jaccard 后备。
    # 输入：实例自身、`text`（str）、`eh`（str）、`sh`（int）、`candidates`（Iterable[tuple]）。
    # 输出：返回类型声明为 `int | None`。
    # 副作用：函数体直接调用 `hamming`、`jaccard`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def is_duplicate(self, text: str, eh: str, sh: int,
                     candidates: Iterable[tuple]) -> int | None:
        """返回重复项的 id；精确哈希 → 汉明距离 → Jaccard 后备。"""
        for mid, c_eh, c_sh, c_text in candidates:
            if c_eh == eh:
                return mid
            if hamming(sh, c_sh) <= self.cfg.hamming_threshold:
                return mid
            if jaccard(text, c_text, self.cfg.simhash_token) >= self.cfg.jaccard_threshold:
                return mid
        return None
