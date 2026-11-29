"""token 预算闸门（批次5）：让此前"定义了却没人用"的 token_budget 真正生效。

落点：MCP 工具输出（记忆真正注入 Codex 的地方），而非 brain.recall 内部——
      这样不改动 recall 的既有行为与返回结构，仅在出口处按预算裁剪。

估算：中文≈1.5 token/字、英文≈0.3 token/字符，取整偏保守。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：token 预算闸门（批次5）：让此前"定义了却没人用"的 token_budget 真正生效。 落点：MCP 工具输出（记忆真正注入 Codex 的地方），而非 brain.recall 内部—— 这样不改动 recall 的既有行为与返回结构，仅在出口处按预算裁剪。 估算：中文≈1.5 token/字、英文≈0.3 token/字符，取整偏保守。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `est_tokens`。
# 目的：实现 `est_tokens` 对应的单一职责，供模块内或外部调用
# 输入：`text`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sum`、`len`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def est_tokens(text: str) -> int:
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - cjk
    return int(cjk * 1.5 + other * 0.3) + 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `cap_results`。
# 目的：按预算从高分到低分裁剪（假设 results 已按 score 降序）。返回裁剪结果与统计。
# 输入：`results`（list[dict]）、`token_budget`（int）。
# 输出：返回类型声明为 `tuple[list[dict], dict]`。
# 副作用：函数体直接调用 `est_tokens`、`r.get`、`kept.append`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
