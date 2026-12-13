"""生产循环 B 的可观测落点。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：生产循环 B 的可观测落点。
# 主要实现逻辑：先加载依赖与符号，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import json
import time

from .hardening import hardening_store as hstore


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `record_cycle_b_event`。
# 目的：把循环 B 的真实结果写入主库 cortex_event_log。
# 输入：`brain`、`payload`（dict）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `brain.store.locked`、`hstore.create_tables`、`conn.execute`、`json.dumps`、`time.time`、`conn.commit`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def record_cycle_b_event(brain, payload: dict) -> int:
    """把循环 B 的真实结果写入主库 cortex_event_log。"""
    with brain.store.locked() as conn:
        hstore.create_tables(conn)
        cur = conn.execute(
            "INSERT INTO cortex_event_log(kind,payload,at,note) VALUES (?,?,?,?)",
            (
                "cycle_b",
                json.dumps(payload, ensure_ascii=False, default=str),
                time.time(),
                "production:output_bridge",
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
