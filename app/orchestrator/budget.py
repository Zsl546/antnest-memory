"""token 预算闸门（批次5）：让此前"定义了却没人用"的 token_budget 真正生效。

落点：MCP 工具输出（记忆真正注入 Codex 的地方），而非 brain.recall 内部——
      这样不改动 recall 的既有行为与返回结构，仅在出口处按预算裁剪。

估算：中文≈1.5 token/字、英文≈0.3 token/字符，取整偏保守。
"""
from __future__ import annotations


def est_tokens(text: str) -> int:
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - cjk
    return int(cjk * 1.5 + other * 0.3) + 1


def cap_results(results: list[dict], token_budget: int) -> tuple[list[dict], dict]:
    """按预算从高分到低分裁剪（假设 results 已按 score 降序）。返回裁剪结果与统计。"""
    kept: list[dict] = []
    used = 0
    dropped = 0
    for r in results:
        cost = est_tokens(r.get("content", ""))
        if used + cost > token_budget:
            dropped += 1
            continue
        kept.append(r)
        used += cost
    return kept, {"budget": token_budget, "used": used, "kept": len(kept), "dropped": dropped}
