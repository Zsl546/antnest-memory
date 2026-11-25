"""A7 · 拆条质量依赖调用方 —— 强化（保守拆条增强，纯函数，设计 §7）。

纯加法：不碰 user_ingest.py/mcp_server.py；split_enhanced 是纯函数，调用既有
user_ingest.split_conservative，只在其"超长单条"上做二级从句切分；结果通过既有
items 入口传入 neuro_ingest，工具签名零改动。

不伪造语义判断：仍是确定性结构切分，report 如实标 semantic=False/llm_used=False；
仍超长且无从句分隔符时保留单条（never_hard_cut），overlong_kept 诚实标注，不割裂事实。

零污染：纯函数、零 DB 写。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..user_ingest import split_conservative


@dataclass
class SplitConfig:
    min_chars: int = 8
    max_chars: int = 8000
    clause_split_chars: int = 1200      # 仅超长片段启用二级从句切分
    clause_separators: tuple = ("，", ",", "、", "；", ";")
    overlap_chars: int = 0              # 默认 0：不重叠，避免事实重复
    never_hard_cut: bool = True         # 仍超长则保留单条 + 诚实标注


def _split_clauses(frag: str, cfg: SplitConfig) -> list[str]:
    """对单个超长片段按从句分隔符二级切分；分隔符保留在句尾（不丢语义标点）。"""
    seps = "".join(re.escape(s) for s in cfg.clause_separators)
    if not seps:
        return [frag]
    parts = re.split(f"([{seps}])", frag)
    chunks: list[str] = []
    buf = ""
    # 二级切分的目标条长取 clause_split_chars（不能取 max_chars，否则切完又合并回一条）。
    target = max(int(cfg.min_chars) + 1,
                 min(int(cfg.clause_split_chars), int(cfg.max_chars)))
    for i in range(0, len(parts), 2):
        seg = parts[i]
        sep = parts[i + 1] if i + 1 < len(parts) else ""
        piece = seg + sep  # 分隔符归属前句尾，不丢失
        if not piece.strip():
            continue
        candidate = (buf + piece) if buf else piece
        if len(candidate) > target and buf:
            chunks.append(buf)
            buf = piece
        else:
            buf = candidate
    if buf:
        chunks.append(buf)
    return [c.strip() for c in chunks if c.strip()]


def split_enhanced(content: str, *, cfg: SplitConfig | None = None) -> tuple[list[str], dict]:
    """先走既有保守拆条，再对超长单条做从句二级切分 + 长度保护。"""
    cfg = cfg or SplitConfig()
    before = split_conservative(content, min_chars=cfg.min_chars,
                                max_chars=cfg.max_chars)
    after: list[str] = []
    overlong = 0
    for frag in before:
        if len(frag) > int(cfg.clause_split_chars):
            sub = _split_clauses(frag, cfg)
            for s in sub:
                if len(s) > int(cfg.max_chars):
                    if cfg.never_hard_cut:
                        overlong += 1
                        after.append(s)  # 保留单条，不硬切
                    else:
                        # 关闭硬切保护时按长度切块（显式 opt-in 才发生）
                        for i in range(0, len(s), int(cfg.max_chars)):
                            after.append(s[i:i + int(cfg.max_chars)])
                else:
                    after.append(s)
        else:
            after.append(frag)
    report = {"method": "conservative_v2", "semantic": False, "llm_used": False,
              "overlong_kept": overlong, "before": len(before), "after": len(after)}
    return after, report
