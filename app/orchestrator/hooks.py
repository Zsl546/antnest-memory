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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：软约束硬化钩子（批次8）：recall-before-write，默认关闭。 背景：原来"记什么、何时记"完全靠 AGENTS.md 的软约束（模型自律）。 本钩子在【写入前】做一次相似召回，若命中高相似记忆则在返回结果附加提醒， 帮助 Codex 避免重复写入 / 提醒该用 correct 而非 remember。 设计约束： - 默认关闭（NEURO_HOOK_RECALL_BEFORE_WRITE != "1" 时 is_enabled()=False）。 - 关闭时对
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `is_enabled`。
# 目的：实现 `is_enabled` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `os.getenv`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def is_enabled() -> bool:
    return os.getenv("NEURO_HOOK_RECALL_BEFORE_WRITE", "0") == "1"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_before_write`。
# 目的：返回提醒文本（若命中相似）；无命中或异常返回 None。
# 输入：`brain`、`content`（str）。
# 输出：返回类型声明为 `str | None`。
# 副作用：函数体直接调用 `is_enabled`、`brain.recall`、`top.get`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
