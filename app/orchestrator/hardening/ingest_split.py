"""A7 · 拆条质量依赖调用方 —— 强化（保守拆条增强，纯函数，设计 §7）。

纯加法：不碰 user_ingest.py/mcp_server.py；split_enhanced 是纯函数，调用既有
user_ingest.split_conservative，只在其"超长单条"上做二级从句切分；结果通过既有
items 入口传入 neuro_ingest，工具签名零改动。

不伪造语义判断：仍是确定性结构切分，report 如实标 semantic=False/llm_used=False；
仍超长且无从句分隔符时保留单条（never_hard_cut），overlong_kept 诚实标注，不割裂事实。

零污染：纯函数、零 DB 写。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A7 · 拆条质量依赖调用方 —— 强化（保守拆条增强，纯函数，设计 §7）。 纯加法：不碰 user_ingest.py/mcp_server.py；split_enhanced 是纯函数，调用既有 user_ingest.split_conservative，只在其"超长单条"上做二级从句切分；结果通过既有 items 入口传入 neuro_ingest，工具签名零改动。 不伪造语义判断：仍是确定性结构切分，report 如实标 semantic=False/llm_us
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import re
from dataclasses import dataclass

from ..user_ingest import split_conservative


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SplitConfig`。
# 目的：定义 `SplitConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class SplitConfig:
    min_chars: int = 8
    max_chars: int = 8000
    clause_split_chars: int = 1200      # 仅超长片段启用二级从句切分
    clause_separators: tuple = ("，", ",", "、", "；", ";")
    overlap_chars: int = 0              # 默认 0：不重叠，避免事实重复
    never_hard_cut: bool = True         # 仍超长则保留单条 + 诚实标注


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_split_clauses`。
# 目的：对单个超长片段按从句分隔符二级切分；分隔符保留在句尾（不丢语义标点）。
# 输入：`frag`（str）、`cfg`（SplitConfig）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `''.join`、`re.escape`、`re.split`、`max`、`int`、`min`、`range`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `split_enhanced`。
# 目的：先走既有保守拆条，再对超长单条做从句二级切分 + 长度保护。
# 输入：`content`（str）、关键字参数 `cfg`（SplitConfig | None），默认 `None`。
# 输出：返回类型声明为 `tuple[list[str], dict]`。
# 副作用：函数体直接调用 `SplitConfig`、`split_conservative`、`len`、`int`、`_split_clauses`、`after.append`、`range`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
