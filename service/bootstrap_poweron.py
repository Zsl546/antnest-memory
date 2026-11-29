"""【档0·通电】把主库按画像投影到 5 个环境脑，并提供只读汇总。

约束（与「一个事实只写一处」对齐）：
  - 主库 data/memory.db 是 source of truth，全程只读，绝不修改。
  - 4 个在线环境脑按「画像认领 + 内容哈希确定性分片」各拿**互不重叠**的子集，
    避免 9 库全量复制导致 RRF 去重后候选恒为 8。
  - global 是只读广播源（cycle_a 默认排除、不呈递），存全量索引投影，
    因此不会在融合里与主库重复；每条带 source_mem_id 溯源。
  - 幂等：memories 用 INSERT OR IGNORE（exact_hash UNIQUE），
    env_projection 用 INSERT OR REPLACE；重跑不产生重复行。
  - 环境库原有记忆（cycle_b COMMIT 产生）不删除，投影只做纯加法。

用法：
  python C:\\neuro-brain-service\\bootstrap_poweron.py --only project,verify
  python C:\\neuro-brain-service\\bootstrap_poweron.py --only verify
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：【档0·通电】把主库按画像投影到 5 个环境脑，并提供只读汇总。 约束（与「一个事实只写一处」对齐）： - 主库 data/memory.db 是 source of truth，全程只读，绝不修改。 - 4 个在线环境脑按「画像认领 + 内容哈希确定性分片」各拿**互不重叠**的子集， 避免 9 库全量复制导致 RRF 去重后候选恒为 8。 - global 是只读广播源（cycle_a 默认排除、不呈递），存全量索引投影， 因此不会在融合里与主库重复；每条带 source
# 主要实现逻辑：先加载依赖与符号，定义 5 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

from paths import MAIN_DB, PROJECT_ROOT

ENV_ROOT = Path(os.getenv("NEURO_HUB_DB_ROOT",
                          str(Path.home() / ".neuro-brain" / "envs")))

MEM_COLS = (
    "id", "exact_hash", "simhash", "content", "mem_type", "layers",
    "quality", "importance", "status", "superseded_by", "created_at",
    "last_access", "access_count", "meta",
)

PROJECTION_DDL = """
CREATE TABLE IF NOT EXISTS env_projection (
    mem_id          INTEGER PRIMARY KEY,
    source_mem_id   INTEGER NOT NULL,
    source_db       TEXT NOT NULL,
    env             TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'online',
    content_sha256  TEXT NOT NULL,
    projected_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_env_proj_source ON env_projection(source_mem_id);
"""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_align_env`。
# 目的：封装内部步骤 `_align_env`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `os.environ.setdefault`、`str`、`sys.path.insert`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _align_env() -> None:
    os.environ.setdefault("PYTHONPATH", str(PROJECT_ROOT))
    os.environ["NO_PROXY"] = "*"
    os.environ["PYTHONUTF8"] = "1"
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_sha256`。
# 目的：封装内部步骤 `_sha256`，限制实现细节的可见范围
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_project`。
# 目的：实现 `stage_project` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_align_env`、`HubConfig`、`tuple`、`sqlite3.connect`、`MAIN_DB.as_posix`、`dict`、`src.execute`、`src.close` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_project() -> dict:
    from orchestrator.hub_config import ENVIRONMENTS, HubConfig

    _align_env()
    hub = HubConfig()
    online = tuple(e for e in ENVIRONMENTS if e != "global")

    src = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    rows = [dict(r) for r in src.execute(
        "SELECT * FROM memories WHERE status='active' ORDER BY id")]
    src.close()

    buckets: dict[str, list[dict]] = {e: [] for e in ENVIRONMENTS}
    for r in rows:
        cands = [e for e in online if hub.claims(e, r["mem_type"])] or list(online)
        pick = cands[int(_sha256(r["content"])[:8], 16) % len(cands)]
        buckets[pick].append(r)
        buckets["global"].append(r)  # 只读广播源：全量索引（不进 fan-out）

    now = __import__("time").time()
    out: dict = {"source": str(MAIN_DB), "source_active": len(rows),
                 "root": str(ENV_ROOT), "envs": {}}
    sql_insert = (
        "INSERT OR IGNORE INTO memories(" + ",".join(MEM_COLS) + ") VALUES (" +
        ",".join("?" for _ in MEM_COLS) + ")")

    for env, items in buckets.items():
        path = ENV_ROOT / f"{env}.db"
        if not path.exists():
            out["envs"][env] = {"error": f"环境库不存在: {path}，请先跑 bootstrap_landing.py --only envs"}
            continue
        conn = sqlite3.connect(str(path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(PROJECTION_DDL)
        inserted = 0
        for r in items:
            meta = {}
            try:
                meta = json.loads(r.get("meta") or "{}")
                if not isinstance(meta, dict):
                    meta = {}
            except (ValueError, TypeError):
                meta = {}
            meta["projection"] = {
                "source_db": str(MAIN_DB),
                "source_mem_id": r["id"],
                "env": env,
                "role": "broadcast" if env == "global" else "online",
            }
            vals = [r[c] for c in MEM_COLS]
            vals[MEM_COLS.index("meta")] = json.dumps(meta, ensure_ascii=False)
            cur = conn.execute(sql_insert, vals)
            inserted += 1 if cur.rowcount else 0
            conn.execute(
                "INSERT OR REPLACE INTO env_projection"
                "(mem_id,source_mem_id,source_db,env,role,content_sha256,projected_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (r["id"], r["id"], str(MAIN_DB), env,
                 "broadcast" if env == "global" else "online",
                 _sha256(r["content"]), now))
        conn.commit()
        total = conn.execute(
            "SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0]
        proj = conn.execute("SELECT COUNT(*) FROM env_projection").fetchone()[0]
        out["envs"][env] = {"db": str(path), "assigned": len(items),
                            "inserted": inserted, "memories_active": total,
                            "projection_rows": proj,
                            "role": "broadcast" if env == "global" else "online"}
        conn.close()
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_verify`。
# 目的：实现 `stage_verify` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `sqlite3.connect`、`MAIN_DB.as_posix`、`str`、`src.execute("SELECT COUNT(*) FROM memories WHERE status='active'").fetchone`、`src.execute`、`src.execute("SELECT COUNT(*) FROM cortex_event_log WHERE kind='cycle_a'").fetchone`、`src.execute('SELECT COUNT(*) FROM judge_audit_log').fetchone`、`src.execute('SELECT COUNT(*) FROM mem_feedback').fetchone` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_verify() -> dict:
    src = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    out = {
        "main_db": str(MAIN_DB),
        "main_active": src.execute(
            "SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0],
        "cortex_cycle_a_events": src.execute(
            "SELECT COUNT(*) FROM cortex_event_log WHERE kind='cycle_a'").fetchone()[0],
        "judge_audit_rows": src.execute(
            "SELECT COUNT(*) FROM judge_audit_log").fetchone()[0],
        "mem_feedback_rows": src.execute(
            "SELECT COUNT(*) FROM mem_feedback").fetchone()[0],
        "outbox": dict(src.execute(
            "SELECT status,COUNT(*) c FROM outbox GROUP BY status").fetchall()),
        "env_dbs": {},
    }
    src.close()
    for p in sorted(ENV_ROOT.glob("*.db")):
        c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        d = {"bytes": p.stat().st_size,
             "memories_active": c.execute(
                 "SELECT COUNT(*) FROM memories WHERE status='active'").fetchone()[0]}
        try:
            d["projection_rows"] = c.execute(
                "SELECT COUNT(*) FROM env_projection").fetchone()[0]
        except sqlite3.OperationalError:
            d["projection_rows"] = 0
        out["env_dbs"][p.stem] = d
        c.close()
    return out


STAGES = {"project": stage_project, "verify": stage_verify}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_argument`、`ap.parse_args`、`_align_env`、`s.strip`、`args.only.split`、`errors.append`、`STAGES[name]` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    ap = argparse.ArgumentParser(prog="bootstrap_poweron")
    ap.add_argument("--only", default="project,verify",
                    help="逗号分隔阶段：project,verify")
    args = ap.parse_args()
    _align_env()
    report, errors = {}, []
    for name in [s.strip() for s in args.only.split(",") if s.strip()]:
        if name not in STAGES:
            errors.append(f"未知阶段 {name}")
            continue
        try:
            report[name] = STAGES[name]()
            print(f"OK   {name}", flush=True)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
            report[name] = {"error": str(e)}
            print(f"FAIL {name}: {e}", flush=True)
    print(json.dumps({"report": report, "errors": errors},
                     ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
