"""写入质量门控：噪音第二道防线，拦下无价值内容进入长期记忆。"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import GateConfig

STOPWORDS = set("""
的 了 和 是 在 我 你 他 她 它 这 那 有 就 不 也 都 而 及 与 或 一个 一些 什么 怎么
the a an and or but is are was were be been to of in on at for with it this that
""".split())


@dataclass
class GateResult:
    passed: bool
    score: float
    reason: str


class QualityGate:
    def __init__(self, cfg: GateConfig):
        self.cfg = cfg
        self._patterns = [re.compile(p, re.I) for p in cfg.block_patterns]

    def evaluate(self, text: str) -> GateResult:
        t = text.strip()
        n = len(t)
        if n < self.cfg.min_chars:
            return GateResult(False, 0.0, f"过短({n}<{self.cfg.min_chars})")
        for p in self._patterns:
            if p.match(t):
                return GateResult(False, 0.0, f"命中噪音模式 {p.pattern}")
        # 信息密度：唯一字符占比
        density = len(set(t)) / n
        if density < self.cfg.min_info_density:
            return GateResult(False, density, f"信息密度低({density:.2f})")
        # 停用词占比
        words = re.findall(r"[\u4e00-\u9fff]|[a-zA-Z]+", t.lower())
        if words:
            sw = sum(1 for w in words if w in STOPWORDS) / len(words)
            if sw > self.cfg.stopword_ratio_max:
                return GateResult(False, 1 - sw, f"停用词占比高({sw:.2f})")
        # 综合评分：密度 + 长度饱满度 + 结构信号（数字/标点）
        structure = min(1.0, (len(re.findall(r"\d", t)) + t.count("，") + t.count(",")) / max(1, n) * 5)
        score = min(1.0, 0.5 * density + 0.3 * min(1.0, n / 60) + 0.2 * structure)
        return GateResult(True, round(score, 4), "通过")
