"""语义去重引擎：SimHash + 汉明距离，杜绝重复记忆污染。

纯标准库实现，无 Key 可用。中文采用 bigram，英文采用词切分。
"""
from __future__ import annotations

import hashlib
import re
from typing import Iterable

from .config import DedupConfig

_SEG_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+")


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


def jaccard(a: str, b: str, mode: str = "bigram") -> float:
    """token 集合 Jaccard 相似度，作为 SimHash 之外的稳健后备判据。"""
    sa, sb = set(tokenize(a, mode)), set(tokenize(b, mode))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def exact_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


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


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


class Deduper:
    def __init__(self, cfg: DedupConfig):
        self.cfg = cfg

    def fingerprint(self, text: str) -> tuple[str, int]:
        return exact_hash(text), simhash(text, self.cfg.simhash_bits, self.cfg.simhash_token)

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
