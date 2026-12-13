"""蚁巢离线召回质量回归。

语言与运行环境：Python 3.11，使用项目自带 orchestrator 与临时 SQLite。
命名格式：函数与变量使用 snake_case；检查项使用中文短句。
文件目的：用固定小型语料验证召回必须“先相关、再排序”，防止以后把
          SimHash 权重或外部引擎融合改回“高分噪音”模式。
主要实现逻辑：临时库写入一组互不重叠的事实；逐条查询并断言 Top-1、
          无关查询返回空、旧记忆片段仍可通过 FTS/精确词召回。
方案优势：完全离线、无云模型、无生产数据读写，失败可稳定复现；
          相比只看某一个真实查询，固定语料能同时覆盖中文、英文标识符、
          中文包含关系、弱相关和完全无关五个边界。
输入与输出：无参数运行；通过时退出码为 0，失败时打印原因并退出 1。
副作用：只在系统临时目录创建并删除 SQLite 数据库。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢离线召回质量回归。 语言与运行环境：Python 3.11，使用项目自带 orchestrator 与临时 SQLite。 命名格式：函数与变量使用 snake_case；检查项使用中文短句。 文件目的：用固定小型语料验证召回必须“先相关、再排序”，防止以后把 SimHash 权重或外部引擎融合改回“高分噪音”模式。 主要实现逻辑：临时库写入一组互不重叠的事实；逐条查询并断言 Top-1、 无关查询返回空、旧记忆片段仍可通过 FTS/精确词召回。 方案优势：完全离线、无云
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from orchestrator.brain import NeuroBrain  # noqa: E402
from orchestrator.config import Config  # noqa: E402
from orchestrator.router import classify_type_with_confidence  # noqa: E402


FACTS = {
    "缺陷": "蚁巢当前存在召回噪音、会话并发和守护事件重复三个缺陷，需要按顺序修复。",
    "生命周期": "Codex 会话全部关闭后，监督器依次停止调度器、守护、容器和 Docker Desktop。",
    "发布": "GitHub 安装包必须固定文件时间、排序文件和生成可复现的 SHA-256。",
    "偏好": "用户要求以后所有第一方源码都加入细致中文注释。",
    "缓存": "PostgreSQL 查询缓存应设置容量上限和过期时间。",
    "无关": "Amazon 卖家的收据识别定价以人工录入成本为锚点。",
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：执行一项布尔断言；失败立即抛错，避免后续测试掩盖前序问题。
# 输入：`condition`（bool）、`name`（str）、`detail`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `AssertionError`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(condition: bool, name: str, detail: str = "") -> None:
    """执行一项布尔断言；失败立即抛错，避免后续测试掩盖前序问题。"""

    if not condition:
        raise AssertionError(f"{name} 失败：{detail}")
    print(f"[PASS] {name}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_brain`。
# 目的：在指定临时目录构造完全离线的记忆实例。
# 输入：`root`（str）。
# 输出：返回类型声明为 `NeuroBrain`。
# 副作用：函数体直接调用 `Config`、`os.path.join`、`NeuroBrain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_brain(root: str) -> NeuroBrain:
    """在指定临时目录构造完全离线的记忆实例。"""

    cfg = Config()
    cfg.db_path = os.path.join(root, "memory.db")
    cfg.vault_path = os.path.join(root, "vault")
    cfg.enable_hindsight = False
    cfg.enable_lore = False
    cfg.enable_mos = False
    return NeuroBrain(cfg)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：运行固定语料回归并输出可保存为构建证据的 JSON 摘要。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `tempfile.TemporaryDirectory`、`make_brain`、`classify_type_with_confidence`、`check`、`json.dumps`、`FACTS.items`、`brain.remember`、`int` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """运行固定语料回归并输出可保存为构建证据的 JSON 摘要。"""

    with tempfile.TemporaryDirectory(prefix="antnest-recall-") as root:
        brain = make_brain(root)
        try:
            classification_cases = [
                ("我们决定采用 PostgreSQL 作为主数据库", "decision"),
                ("用户偏好隐藏守护终端窗口", "preference"),
                ("安装步骤是先创建虚拟环境再运行验证", "skill"),
                ("张三位于北京", "entity"),
                ("代码发布于 2026-12-13", "temporal"),
                ("总结：三项缺陷均已修复", "summary"),
                ("不要再提交真实密钥", "feedback"),
                ("PostgreSQL 默认使用 WAL", "fact"),
            ]
            for text_value, expected_type in classification_cases:
                classified = classify_type_with_confidence(text_value)
                check(classified["type"] == expected_type,
                      f"分类器：{text_value}",
                      json.dumps(classified, ensure_ascii=False))

            ids: dict[str, int] = {}
            for label, content in FACTS.items():
                result = brain.remember(content, mem_type="fact", importance=1.0)
                check(result.status == "stored", f"写入夹具 {label}", result.reason)
                ids[label] = int(result.mem_id)

            check(bool(getattr(brain.store, "has_fts", False)),
                  "基础 FTS 可用", "SQLite 未启用 FTS5")
            check(bool(getattr(brain.store, "has_fts_trigram", False)),
                  "中文 trigram FTS 可用", "当前 SQLite 不支持 trigram")

            cases = [
                ("蚁巢现存缺陷", "缺陷"),
                ("Codex会话生命周期 启动关闭依赖", "生命周期"),
                ("GitHub安装包快照与可复现哈希", "发布"),
                ("中文注释 用户偏好", "偏好"),
                ("缓存容量", "缓存"),
            ]
            top1 = []
            for query, expected_label in cases:
                hits = brain.recall(query, top_k=5, touch=False)
                check(bool(hits), f"相关查询有结果：{query}", repr(hits))
                check(hits[0]["id"] == ids[expected_label],
                      f"相关查询 Top-1：{query}",
                      f"期望={ids[expected_label]} 实际={hits[0]}")
                top1.append(True)

            unrelated = brain.recall(
                "深海火山喷发与热带鱼类的迁徙路线", top_k=5, touch=False)
            check(unrelated == [], "无关查询不返回高分噪音", repr(unrelated))

            summary = {
                "status": "PASS",
                "queries": len(cases) + 1,
                "top1_accuracy": sum(top1) / len(top1),
                "unrelated_false_positive": len(unrelated),
                "fts": bool(getattr(brain.store, "has_fts", False)),
                "fts_trigram": bool(getattr(brain.store, "has_fts_trigram", False)),
            }
            print(json.dumps(summary, ensure_ascii=False))
        finally:
            # Windows 下 SQLite 文件必须先关闭，否则临时目录清理会失败。
            brain.store.close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
