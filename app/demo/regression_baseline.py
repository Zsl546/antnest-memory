"""回归保护网：锁定现有公共行为，作为"纯加法修补不改功能"的对照组。

用法：
    .venv/bin/python demo/regression_baseline.py            # 输出基线快照 JSON
    .venv/bin/python demo/regression_baseline.py --check    # 与已存基线比对

设计：全部使用独立临时 DB + 降级模式（不依赖外部引擎），只验证
      remember/recall/correct/dedup/gate/router 的既有语义。
      修补后这些断言必须全部保持通过，否则视为"改变了现有功能"。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：回归保护网：锁定现有公共行为，作为"纯加法修补不改功能"的对照组。 用法： .venv/bin/python demo/regression_baseline.py # 输出基线快照 JSON .venv/bin/python demo/regression_baseline.py --check # 与已存基线比对 设计：全部使用独立临时 DB + 降级模式（不依赖外部引擎），只验证 remember/recall/correct/dedup/gate/router 的既有
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".baseline.json")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_checks`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `tempfile.mktemp`、`GateConfig`、`DedupConfig`、`DecayConfig`、`FusionConfig`、`NeuroBrain`、`brain.remember`、`classify_type` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run_checks() -> dict:
    tmp = tempfile.mktemp(suffix=".db")
    os.environ["NEURO_DB_PATH"] = tmp
    os.environ["NEURO_ENABLE_HINDSIGHT"] = "0"
    os.environ["NEURO_ENABLE_LORE"] = "0"
    os.environ["NEURO_ENABLE_MOS"] = "0"

    from orchestrator.config import Config, GateConfig, DedupConfig, DecayConfig, FusionConfig
    from orchestrator.brain import NeuroBrain
    from orchestrator.router import classify_type

    result: dict = {}

    # 1) 阈值默认值未变
    result["thresholds"] = {
        "min_chars": GateConfig().min_chars,
        "min_info_density": GateConfig().min_info_density,
        "stopword_ratio_max": GateConfig().stopword_ratio_max,
        "hamming_threshold": DedupConfig().hamming_threshold,
        "jaccard_threshold": DedupConfig().jaccard_threshold,
        "half_life_days": DecayConfig().half_life_days,
        "archive_below": DecayConfig().archive_below,
        "rrf_k": FusionConfig().rrf_k,
        "token_budget": FusionConfig().token_budget,
        "max_results": FusionConfig().max_results,
    }

    brain = NeuroBrain()

    # 2) 门控：噪音被拒、正常被收
    result["gate_short"] = brain.remember("hi").status                    # rejected
    result["gate_ok"] = brain.remember("团队决定采用 Redis 作为会话缓存层").status  # stored

    # 3) 去重：重复内容被合并
    r_dup = brain.remember("团队决定采用 Redis 作为会话缓存层")
    result["dedup_duplicate"] = r_dup.status                              # duplicate

    # 4) 分类路由规则未变
    result["classify"] = {
        "decision": classify_type("我们决定采用 PostgreSQL"),
        "entity":   classify_type("张三位于北京"),
        "feedback": classify_type("不要再用旧的方案了"),
        "default":  classify_type("随便一段普通描述文本"),
    }

    # 5) 降级模式下路由层为空（行为一致）
    result["layers_degraded"] = brain.remember("这是一个全新的事实陈述内容").layers  # ['lore_kb']

    # 6) correct：保留审计链、旧记忆 superseded
    base = brain.remember("旧的结论是使用 MySQL 数据库")
    corr = brain.correct(base.mem_id, "新的结论是改用 PostgreSQL 数据库", "性能原因")
    result["correct_status"] = corr.status                                # stored
    result["old_superseded"] = brain.store.get(base.mem_id)["status"]     # superseded

    # 7) recall 返回结构字段未变
    hits = brain.recall("PostgreSQL", top_k=5)
    result["recall_fields"] = sorted(hits[0].keys()) if hits else []      # content/id/layers/score/type

    # 8) status 结构字段未变
    st = brain.status()
    result["status_keys"] = sorted(st.keys())

    try:
        os.unlink(tmp)
    except OSError:
        pass
    return result


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：通常返回 `None`，结果主要通过状态或副作用体现。
# 副作用：函数体直接调用 `run_checks`、`os.path.exists`、`print`、`sys.exit`、`json.load`、`open`、`cur.get`、`json.dump` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    cur = run_checks()
    if "--check" in sys.argv:
        if not os.path.exists(SNAPSHOT):
            print("❌ 无基线快照，请先不带参数运行一次")
            sys.exit(2)
        base = json.load(open(SNAPSHOT, encoding="utf-8"))
        if cur == base:
            print("✅ 回归通过：现有公共行为与修补前基线完全一致")
            sys.exit(0)
        print("❌ 回归失败：现有行为发生变化")
        for k in base:
            if cur.get(k) != base[k]:
                print(f"  - {k}: {base[k]}  ->  {cur.get(k)}")
        sys.exit(1)
    else:
        json.dump(cur, open(SNAPSHOT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("基线快照已保存:", SNAPSHOT)
        print(json.dumps(cur, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
