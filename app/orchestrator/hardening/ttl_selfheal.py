"""S2 · TTL 空转 —— 根治（代码侧启动补跑）+ 运维依赖（设计 §2 / §8 R1）。

纯加法：调用 lifecycle.review_once 既有公开 API，不碰 lifecycle/scheduler/brain/config；
水位独立写 op_state['ttl.last_review_at']，不写 lifecycle_review/memories。

诚实边界：首次默认仅打基线（first_run_baseline=True）不补跑历史；持续按时执行
依赖 cron/常驻（环境），代码只保证「启动补跑」。review_fn 异常 → 水位不推进。

零污染：conn / now_fn / review_fn / brain 全部可注入。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S2 · TTL 空转 —— 根治（代码侧启动补跑）+ 运维依赖（设计 §2 / §8 R1）。 纯加法：调用 lifecycle.review_once 既有公开 API，不碰 lifecycle/scheduler/brain/config； 水位独立写 op_state['ttl.last_review_at']，不写 lifecycle_review/memories。 诚实边界：首次默认仅打基线（first_run_baseline=True）不补跑历史；持续按时执
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 4 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import hardening_store as hstore
from .hardening_config import clock

_DAY = 86400.0
_WM = "ttl.last_review_at"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `TtlSelfHealConfig`。
# 目的：定义 `TtlSelfHealConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class TtlSelfHealConfig:
    catch_up_after_days: float = 1.0
    first_run_baseline: bool = True
    max_catch_up_per_start: int = 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_default_review_fn`。
# 目的：封装内部步骤 `_default_review_fn`，限制实现细节的可见范围
# 输入：`brain`、`conn`、`now`（float）、`cfg`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `lifecycle.review_once`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_review_fn(brain, conn, now: float, cfg=None):
    from .. import lifecycle  # 延迟导入，避免包初始化期触碰任何库
    return lifecycle.review_once(brain, conn=conn, now=now, config=cfg)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `catch_up`。
# 目的：读水位 → 首次打基线 / 过期补跑；异常吞掉写结构化 reason，水位不推进。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `now_fn`，默认 `None`、关键字参数 `cfg`（TtlSelfHealConfig | None），默认 `None`、关键字参数 `review_fn`，默认 `None`、关键字参数 `brain`，默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `TtlSelfHealConfig`、`clock`、`float`、`now_fn`、`hstore.op_get_float`、`hstore.op_set`、`int`、`callable` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def catch_up(conn: sqlite3.Connection, *, now_fn=None, cfg: TtlSelfHealConfig | None = None,
             review_fn=None, brain=None) -> dict:
    """读水位 → 首次打基线 / 过期补跑；异常吞掉写结构化 reason，水位不推进。"""
    cfg = cfg or TtlSelfHealConfig()
    now_fn = clock(now_fn)
    now = float(now_fn())
    before = hstore.op_get_float(conn, _WM)
    out = {"ran": False, "reason": "", "watermark_before": before,
           "watermark_after": before, "review_result": None}
    if before is None:
        if cfg.first_run_baseline:
            hstore.op_set(conn, _WM, now, now_fn=now_fn)
            out["watermark_after"] = now
            out["reason"] = "首次运行：仅打基线，不补跑历史"
        else:
            out["reason"] = "首次运行：first_run_baseline=False 但无历史水位，跳过"
        return out
    elapsed = now - before
    if elapsed < float(cfg.catch_up_after_days) * _DAY:
        out["reason"] = f"未达补跑阈值（已过 {elapsed / _DAY:.3f} 天）"
        return out
    if int(cfg.max_catch_up_per_start) < 1:
        out["reason"] = "max_catch_up_per_start<1，跳过"
        return out
    fn = review_fn if callable(review_fn) else (
        lambda n: _default_review_fn(brain, conn, n))
    try:
        res = fn(now=now)
    except Exception as e:  # 失败不推进水位，下次启动重试
        out["reason"] = f"review_fn 异常: {type(e).__name__}: {str(e)[:120]}"
        return out
    hstore.op_set(conn, _WM, now, now_fn=now_fn)
    out.update({"ran": True, "reason": "启动补跑成功", "watermark_after": now,
                "review_result": res})
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `mark_done`。
# 目的：显式推进水位到 now_fn()（供运维手动确认补跑完成）。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `now_fn`、关键字参数 `cfg`（TtlSelfHealConfig | None），默认 `None`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `hstore.op_set`、`float`、`clock(now_fn)`、`clock`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def mark_done(conn: sqlite3.Connection, *, now_fn, cfg: TtlSelfHealConfig | None = None) -> None:
    """显式推进水位到 now_fn()（供运维手动确认补跑完成）。"""
    hstore.op_set(conn, _WM, float(clock(now_fn)()), now_fn=now_fn)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `status`。
# 目的：汇总当前运行状态与统计
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `hstore.op_get_float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def status(conn: sqlite3.Connection) -> dict:
    return {"watermark": hstore.op_get_float(conn, _WM),
            "key": _WM}
