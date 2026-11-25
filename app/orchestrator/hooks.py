"""软约束硬化钩子（批次8）：recall-before-write，默认关闭。

背景：原来"记什么、何时记"完全靠 AGENTS.md 的软约束（模型自律）。
本钩子在【写入前】做一次相似召回，若命中高相似记忆则在返回结果附加提醒，
帮助 Codex 避免重复写入 / 提醒该用 correct 而非 remember。

设计约束：
  - 默认关闭（NEURO_HOOK_RECALL_BEFORE_WRITE != "1" 时 is_enabled()=False）。
  - 关闭时对现有 neuro_remember 行为零影响。
  - 开启时【不阻止写入】，只在结果里加一个 warning 字段（不改 stored/duplicate 语义）。
  - 不改 AGENTS.md 任何现有条款。
"""
from __future__ import annotations

import os


def is_enabled() -> bool:
    return os.getenv("NEURO_HOOK_RECALL_BEFORE_WRITE", "0") == "1"


def check_before_write(brain, content: str) -> str | None:
    """返回提醒文本（若命中相似）；无命中或异常返回 None。"""
    if not is_enabled():
        return None
    try:
        hits = brain.recall(content, top_k=3)
        if not hits:
            return None
        top = hits[0]
        if top.get("score", 0) >= 0.6:
            return ("提醒：写入前检索到相似记忆 "
                    f"[id={top.get('id')}] {str(top.get('content',''))[:40]}，"
                    "如为纠正旧事实请用 neuro_correct，避免重复入库。")
    except Exception:
        return None
    return None
