"""蚁巢历史记忆类型安全重分类。

语言与运行环境：Python 3.11，调用 app/orchestrator 的公开存储与分类接口。
命名格式：函数和变量使用 snake_case；命令行参数使用 kebab-case。
文件目的：修复旧版分类器把大量内容兜底成 fact 的历史偏斜，同时保留
          正文、状态与权威记忆 id，不直接执行 SQL 改写业务字段。
主要实现逻辑：
  1. 默认只做 dry-run，读取 active 记忆并计算候选差异；
  2. 只接受高置信度、强规则命中的差异；
  3. --apply 时先用 SQLite 官方 backup API 创建完整备份；
  4. 逐条调用 MemoryStore.reclassify_type，旧值/新值/置信度写审计表。
方案优势：相比直接 UPDATE memories，本脚本有 dry-run、阈值、备份和
          独立审计链；任一分类疑问都会留在结果里，便于人工复核。
输入：可选 --db-path；--apply 才执行写入。
输出：候选类型计数、变更数、备份路径；默认不输出记忆正文，避免泄露隐私。
副作用：dry-run 只读；apply 会写 memories.mem_type、type_reclass_log 和备份文件。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢历史记忆类型安全重分类。 语言与运行环境：Python 3.11，调用 app/orchestrator 的公开存储与分类接口。 命名格式：函数和变量使用 snake_case；命令行参数使用 kebab-case。 文件目的：修复旧版分类器把大量内容兜底成 fact 的历史偏斜，同时保留 正文、状态与权威记忆 id，不直接执行 SQL 改写业务字段。 主要实现逻辑： 1. 默认只做 dry-run，读取 active 记忆并计算候选差异； 2. 只接受高置信度、强规则命
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_ROOT = os.path.join(PROJECT_ROOT, "app")
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from orchestrator.config import Config  # noqa: E402
from orchestrator.router import classify_type_with_confidence  # noqa: E402
from orchestrator.store import MemoryStore  # noqa: E402


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `parse_args`。
# 目的：解析安全重分类参数。
# 输入：无显式参数。
# 输出：返回类型声明为 `argparse.Namespace`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def parse_args() -> argparse.Namespace:
    """解析安全重分类参数。"""

    parser = argparse.ArgumentParser(
        description="蚁巢历史记忆类型重分类（默认 dry-run）")
    parser.add_argument("--db-path", default="",
                        help="覆盖 NEURO_DB_PATH；默认使用运行时配置")
    parser.add_argument("--apply", action="store_true",
                        help="实际写入；未提供时只预览")
    parser.add_argument("--min-confidence", type=float, default=0.8,
                        help="最低分类置信度，默认 0.8")
    parser.add_argument("--min-score", type=int, default=4,
                        help="最强类型规则最低得分，默认 4")
    parser.add_argument("--backup-dir", default="",
                        help="apply 前的备份目录")
    return parser.parse_args()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `backup_database`。
# 目的：使用 SQLite backup API 生成一致性备份。 输入：已连接数据库、原路径和备份目录。 输出：备份文件绝对路径。 副作用：创建一个完整 SQLite 副本；不使用文件复制，避免 WAL 数据遗漏。
# 输入：`conn`（sqlite3.Connection）、`db_path`（str）、`backup_dir`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `os.makedirs`、`time.strftime`、`time.localtime`、`os.path.abspath`、`os.path.join`、`os.getpid`、`sqlite3.connect`、`conn.backup` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def backup_database(conn: sqlite3.Connection, db_path: str,
                    backup_dir: str) -> str:
    """使用 SQLite backup API 生成一致性备份。

    输入：已连接数据库、原路径和备份目录。
    输出：备份文件绝对路径。
    副作用：创建一个完整 SQLite 副本；不使用文件复制，避免 WAL 数据遗漏。
    """

    os.makedirs(backup_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    target = os.path.abspath(os.path.join(
        backup_dir, f"memory-before-reclassify-{stamp}-{os.getpid()}.db"))
    backup = sqlite3.connect(target)
    try:
        conn.backup(backup)
        backup.commit()
    finally:
        backup.close()
    return target


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：计算高置信重分类候选，并按参数决定是否应用。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `parse_args`、`Config`、`os.path.abspath`、`os.path.isfile`、`FileNotFoundError`、`Path(cfg.db_path).resolve().as_posix`、`Path(cfg.db_path).resolve`、`Path` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """计算高置信重分类候选，并按参数决定是否应用。"""

    args = parse_args()
    cfg = Config()
    if args.db_path:
        cfg.db_path = os.path.abspath(args.db_path)
    cfg.enable_hindsight = False
    cfg.enable_lore = False
    cfg.enable_mos = False
    backup_path = ""
    applied = 0
    candidates = []
    if not os.path.isfile(cfg.db_path):
        raise FileNotFoundError(f"记忆数据库不存在：{cfg.db_path}")

    # dry-run 必须真正只读：不构造 MemoryStore，因而不会建表、触发器或重建
    # FTS。SQLite URI 的 mode=ro 由数据库引擎强制拒绝写操作。
    if not args.apply:
        uri_path = Path(cfg.db_path).resolve().as_posix()
        read_conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
        read_conn.row_factory = sqlite3.Row
        try:
            rows = [dict(row) for row in read_conn.execute(
                "SELECT id,content,mem_type FROM memories WHERE status='active'")]
        finally:
            read_conn.close()
    else:
        # 先备份再构造 MemoryStore，确保首个业务写入前已有完整副本。
        backup_dir = args.backup_dir or os.path.join(
            os.path.dirname(cfg.db_path), "backups")
        raw = sqlite3.connect(cfg.db_path)
        try:
            backup_path = backup_database(raw, cfg.db_path, backup_dir)
        finally:
            raw.close()
        store = MemoryStore(cfg)
        rows = store.active_rows()

    for row in rows:
        result = classify_type_with_confidence(row["content"])
        new_type = str(result["type"])
        strongest = max(int(value) for value in result["scores"].values())
        if (new_type != row["mem_type"]
                and float(result["confidence"]) >= args.min_confidence
                and strongest >= args.min_score):
            candidates.append({
                "id": int(row["id"]),
                "old_type": str(row["mem_type"]),
                "new_type": new_type,
                "confidence": float(result["confidence"]),
                "score": strongest,
            })

    if args.apply:
        try:
            for item in candidates:
                if store.reclassify_type(
                        item["id"], item["new_type"],
                        confidence=item["confidence"],
                        classifier="deterministic_rules_2026_12_13"):
                    applied += 1
        finally:
            store.close()

    summary = {
        "status": "APPLIED" if args.apply else "DRY_RUN",
        "db_path": cfg.db_path,
        "min_confidence": args.min_confidence,
        "min_score": args.min_score,
        "candidate_count": len(candidates),
        "applied_count": applied,
        "transitions": dict(sorted(Counter(
            f"{item['old_type']}->{item['new_type']}"
            for item in candidates).items())),
        "candidate_ids": [item["id"] for item in candidates],
        "backup_path": backup_path,
        "note": ("未提供 --apply，未修改任何记忆。" if not args.apply
                 else "类型迁移已逐条写审计，正文和状态未改变。"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
