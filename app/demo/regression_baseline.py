"""回归保护网：锁定现有公共行为，作为"纯加法修补不改功能"的对照组。

用法：
    .venv/bin/python demo/regression_baseline.py            # 输出基线快照 JSON
    .venv/bin/python demo/regression_baseline.py --check    # 与已存基线比对

设计：全部使用独立临时 DB + 降级模式（不依赖外部引擎），只验证
      remember/recall/correct/dedup/gate/router 的既有语义。
      修补后这些断言必须全部保持通过，否则视为"改变了现有功能"。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SNAPSHOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".baseline.json")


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
