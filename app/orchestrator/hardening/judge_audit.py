"""A6 · 模型更换标准漂移 —— 强化（判定理由+置信度+模型标识持久化审计，设计 §6）。

纯加法：不碰 judge.py/output_bridge.py/mcp_server.py；wrap_judge 只包装注入的
judge 回调，返回值字节不变，不改任何裁决逻辑；新表独立。

不伪造语义判断：审计记录的是模型返回的判定元数据（经 judge._parse_verdict 解析），
不是对判定正确性的背书；无 judge 时诚实记 model_id='none'/judge_present=0；
model_id 由配置/调用方提供，不填记 'unknown'，不自动识别身份。

零污染：conn / now_fn 注入；subject_id 用正文稳定哈希 sha256(tail)[:16]。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：A6 · 模型更换标准漂移 —— 强化（判定理由+置信度+模型标识持久化审计，设计 §6）。 纯加法：不碰 judge.py/output_bridge.py/mcp_server.py；wrap_judge 只包装注入的 judge 回调，返回值字节不变，不改任何裁决逻辑；新表独立。 不伪造语义判断：审计记录的是模型返回的判定元数据（经 judge._parse_verdict 解析）， 不是对判定正确性的背书；无 judge 时诚实记 model_id='none'/ju
# 主要实现逻辑：先加载依赖与符号，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import sqlite3

from .. import judge as judge_mod
from . import hardening_store as hstore
from .hardening_config import clock


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_subject`。
# 目的：封装内部步骤 `_subject`，限制实现细节的可见范围
# 输入：`tail`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(str(tail).encode('utf-8')).hexdigest`、`hashlib.sha256`、`str(tail).encode`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _subject(tail: str) -> str:
    return hashlib.sha256(str(tail).encode("utf-8")).hexdigest()[:16]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_write_audit`。
# 目的：封装内部步骤 `_write_audit`，限制实现细节的可见范围
# 输入：`conn`、关键字参数 `scope`、关键字参数 `subject_id`、关键字参数 `label`、关键字参数 `confidence`、关键字参数 `reason`、关键字参数 `model_id`、关键字参数 `model_source`、关键字参数 `judge_present`、关键字参数 `at`、关键字参数 `meta`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `hstore.create_tables`、`conn.execute`、`float`、`str`、`int`、`json.dumps`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _write_audit(conn, *, scope, subject_id, label, confidence, reason,
                 model_id, model_source, judge_present, at, meta=None) -> int:
    hstore.create_tables(conn)
    import json
    cur = conn.execute(
        "INSERT INTO judge_audit_log(scope,subject_id,label,confidence,reason,"
        "model_id,model_source,judge_present,at,meta) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (scope, subject_id, label, float(confidence), str(reason)[:500],
         str(model_id), str(model_source), int(judge_present), float(at),
         json.dumps(meta or {}, ensure_ascii=False, default=str)))
    conn.commit()
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `wrap_judge`。
# 目的：返回包装后的 judge(prefix, tail)->str：字节不变返回给调用方，旁路写审计。
# 输入：`judge`、关键字参数 `conn`（sqlite3.Connection）、关键字参数 `model_id`（str）、关键字参数 `model_source`（str），默认 `'injected'`、关键字参数 `scope`（str），默认 `'output'`、关键字参数 `now_fn`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `clock`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def wrap_judge(judge, *, conn: sqlite3.Connection, model_id: str,
               model_source: str = "injected", scope: str = "output",
               now_fn=None):
    """返回包装后的 judge(prefix, tail)->str：字节不变返回给调用方，旁路写审计。"""
    now_fn = clock(now_fn)
    mid = str(model_id) if model_id else "unknown"

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `wrapped`。
    # 目的：实现 `wrapped` 对应的单一职责，供模块内或外部调用
    # 输入：`prefix`（str）、`tail`（str）。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `float`、`now_fn`、`_subject`、`judge`、`_write_audit`、`type`、`str`、`judge_mod._parse_verdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def wrapped(prefix: str, tail: str) -> str:
        at = float(now_fn())
        sid = _subject(tail)
        try:
            raw = judge(prefix, tail)  # 原返回值，字节不变
        except Exception as e:
            # 诚实记失败审计；异常仍向上传播（fail-safe，不吞错、不默认放行）
            _write_audit(conn, scope=scope, subject_id=sid, label="NEED_HUMAN",
                         confidence=0.0, reason=f"judge 异常: {type(e).__name__}: {str(e)[:200]}",
                         model_id=mid, model_source=model_source,
                         judge_present=1, at=at, meta={"exception": True})
            raise
        try:
            v = judge_mod._parse_verdict(raw)
            label, conf, reason = v.label, v.confidence, v.reason or "judge 裁决"
        except Exception:
            label, conf, reason = "NEED_HUMAN", 0.0, "judge 裁决（解析失败）"
        _write_audit(conn, scope=scope, subject_id=sid, label=label,
                     confidence=conf, reason=reason, model_id=mid,
                     model_source=model_source, judge_present=1, at=at)
        return raw  # 字节不变

    return wrapped


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `audit_no_judge`。
# 目的：零 Key 时诚实记 model_id='none'/judge_present=0/label='NEED_HUMAN'。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `subject_id`（str）、关键字参数 `scope`（str），默认 `'output'`、关键字参数 `reason`（str），默认 `'未配置 judge'`、关键字参数 `now_fn`，默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `_write_audit`、`str`、`float`、`clock(now_fn)`、`clock`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def audit_no_judge(conn: sqlite3.Connection, *, subject_id: str,
                   scope: str = "output", reason: str = "未配置 judge",
                   now_fn=None) -> int:
    """零 Key 时诚实记 model_id='none'/judge_present=0/label='NEED_HUMAN'。"""
    return _write_audit(conn, scope=scope, subject_id=str(subject_id),
                        label="NEED_HUMAN", confidence=0.0, reason=reason,
                        model_id="none", model_source="none", judge_present=0,
                        at=float(clock(now_fn)()))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stats_by_model`。
# 目的：按 model_id 聚合 label 分布与平均置信度 → 标准漂移可观测基线。
# 输入：`conn`（sqlite3.Connection）、关键字参数 `since`（float | None），默认 `None`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `float`、`conn.execute(f'SELECT model_id,label,COUNT(*) c,AVG(confidence) avg_conf,SUM(judge_present) jp FROM judge_audit_log {where} GROUP BY model_id,label ORDER BY model_id,label', params).fetchall`、`conn.execute`、`by_model.setdefault`、`by_model.values`、`conn.execute(f"SELECT AVG(confidence) FROM judge_audit_log WHERE model_id=? {('AND at>=?' if since is not None else '')}", (m['model_id'],) + ((float(since),) if since is not None else ())).fetchone`、`round`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stats_by_model(conn: sqlite3.Connection, *, since: float | None = None) -> list[dict]:
    """按 model_id 聚合 label 分布与平均置信度 → 标准漂移可观测基线。"""
    where, params = ("", ())
    if since is not None:
        where, params = "WHERE at>=?", (float(since),)
    rows = conn.execute(
        f"SELECT model_id,label,COUNT(*) c,AVG(confidence) avg_conf,"
        f"SUM(judge_present) jp FROM judge_audit_log {where} "
        "GROUP BY model_id,label ORDER BY model_id,label", params).fetchall()
    by_model: dict[str, dict] = {}
    for r in rows:
        m = by_model.setdefault(r["model_id"], {"model_id": r["model_id"],
                                                "labels": {}, "avg_confidence": 0.0,
                                                "judge_present_sum": 0, "total": 0})
        m["labels"][r["label"]] = r["c"]
        m["judge_present_sum"] += r["jp"] or 0
        m["total"] += r["c"]
    for m in by_model.values():
        conf_rows = conn.execute(
            f"SELECT AVG(confidence) FROM judge_audit_log WHERE model_id=? {('AND at>=?' if since is not None else '')}",
            (m["model_id"],) + ((float(since),) if since is not None else ())).fetchone()
        m["avg_confidence"] = round(float(conf_rows[0] or 0.0), 4)
    return [by_model[k] for k in sorted(by_model)]
