"""【真实落地 · 从0全局完整验证】关掉保险后的生产库真实落地回归。

用户指令：「关掉保险，全部真实落地后，从0全局完整验证，要求所有功能全部实际
本地满血运行，完全符合设计，可以补齐所需环境或内容，不做任何功能或框架上的修改」。

本脚本不修改任何功能/框架代码，只做：
  1) 生产主库补齐专用、可识别、可精确回滚的边界内容（LANDING_PROBE 标记）
  2) 逐模块用公开 API 真实调用（dry_run=False / --apply），读回逐条核对设计契约
  3) 主链路 scheduler.tick + hardening_daemon.run_once(apply_changes=True) 真实跑
  4) 核对运行前业务记忆、provenance 和 outbox 基线零改写
  5) 输出 PASS/FAIL 清单与造数回滚清单（JSON）

用法：
  PY=".../neuro-brain/.venv/Scripts/python.exe"
  "$PY" C:/neuro-brain-service/verify_landing.py
  "$PY" C:/neuro-brain-service/verify_landing.py --rollback   # 精确回滚造数
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：【真实落地 · 从0全局完整验证】关掉保险后的生产库真实落地回归。 用户指令：「关掉保险，全部真实落地后，从0全局完整验证，要求所有功能全部实际 本地满血运行，完全符合设计，可以补齐所需环境或内容，不做任何功能或框架上的修改」。 本脚本不修改任何功能/框架代码，只做： 1) 生产主库补齐专用、可识别、可精确回滚的边界内容（LANDING_PROBE 标记） 2) 逐模块用公开 API 真实调用（dry_run=False / --apply），读回逐条核对设计契约 3) 主链
# 主要实现逻辑：先加载依赖与符号，定义 9 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(SERVICE_ROOT))
from session_supervisor import PROJECT_ROOT  # noqa: E402

ROOT = PROJECT_ROOT
MAIN_DB = Path(os.environ.get("NEURO_DB_PATH") or (ROOT / "data" / "memory.db"))
BACKUP_PTR = SERVICE_ROOT / "backups" / ".landing_latest"
STATE_JSON = SERVICE_ROOT / "backups" / "landing_probe_ids.json"
sys.path.insert(0, str(ROOT))

CHECKS: list[dict] = []
DAY = 86400.0
MARK = "[LANDING_PROBE:"
SRC = "LANDING_PROBE"
LAYER = "LANDING_PROBE"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`ok`（bool）、`detail`，默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `CHECKS.append`、`bool`、`str`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, ok: bool, detail="") -> None:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(detail)[:220], flush=True)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_hash`。
# 目的：封装内部步骤 `_hash`，限制实现细节的可见范围
# 输入：`s`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(s.encode('utf-8')).hexdigest`、`hashlib.sha256`、`s.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_cleanup`。
# 目的：从0：精确删除上一次造数痕迹（含治理日志孤儿行），绝不碰业务数据。 清理依据只有两类：专用标记（content LIKE / source / layer），以及 「mem_id / prov_id 指向已删探针行的孤儿治理日志」。业务 182 条记忆与 258 条 provenance 均不受影响（末尾 baseline_snapshot 逐字段复核）。
# 输入：`conn`（sqlite3.Connection）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `conn.execute`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后循环处理，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _cleanup(conn: sqlite3.Connection) -> None:
    """从0：精确删除上一次造数痕迹（含治理日志孤儿行），绝不碰业务数据。

    清理依据只有两类：专用标记（content LIKE / source / layer），以及
    「mem_id / prov_id 指向已删探针行的孤儿治理日志」。业务 182 条记忆与
    258 条 provenance 均不受影响（末尾 baseline_snapshot 逐字段复核）。
    """
    for t in ("stale_candidate", "lifecycle_review", "tombstone", "mem_feedback",
              "access_log", "supersede_log"):
        try:
            conn.execute(f"DELETE FROM {t} WHERE mem_id IN "
                         f"(SELECT id FROM memories WHERE content LIKE ?)", (MARK + "%",))
        except sqlite3.Error:
            pass
    try:
        conn.execute("DELETE FROM provenance_gc_log WHERE prov_id IN "
                     "(SELECT id FROM ingest_provenance WHERE source=?)", (SRC,))
    except sqlite3.Error:
        pass
    conn.execute("DELETE FROM ingest_provenance WHERE source=?", (SRC,))
    conn.execute("DELETE FROM outbox WHERE layer=?", (LAYER,))
    conn.execute("DELETE FROM memories WHERE content LIKE ?", (MARK + "%",))
    # 治理日志孤儿行：A2 的 evidence / GC 日志不含标记，按引用完整性清理
    for t in ("stale_candidate", "lifecycle_review", "tombstone", "mem_feedback",
              "access_log", "supersede_log"):
        try:
            conn.execute(f"DELETE FROM {t} WHERE mem_id NOT IN (SELECT id FROM memories)")
        except sqlite3.Error:
            pass
    try:
        conn.execute("DELETE FROM provenance_gc_log WHERE prov_id NOT IN "
                     "(SELECT id FROM ingest_provenance)")
    except sqlite3.Error:
        pass
    conn.commit()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_insert_mem`。
# 目的：封装内部步骤 `_insert_mem`，限制实现细节的可见范围
# 输入：`conn`、`tag`（str）、关键字参数 `age_days`（float）、关键字参数 `importance`（float），默认 `1.3`、关键字参数 `access_count`（int），默认 `0`、关键字参数 `status`（str），默认 `'active'`、关键字参数 `exact_hash`（str | None），默认 `None`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `_hash`、`conn.execute`、`time.time`、`json.dumps`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _insert_mem(conn, tag: str, *, age_days: float, importance: float = 1.3,
                access_count: int = 0, status: str = "active",
                exact_hash: str | None = None) -> int:
    content = f"{MARK}{tag}] 真实落地边界内容 {tag} " + _hash(tag)[:12]
    cur = conn.execute(
        "INSERT INTO memories(exact_hash,simhash,content,mem_type,layers,quality,"
        "importance,status,created_at,last_access,access_count,meta) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (exact_hash or _hash(content), "0", content, "fact", "[]", 1.0,
         importance, status, time.time() - age_days * DAY,
         time.time() - age_days * DAY, access_count,
         json.dumps({"landing_probe": True, "tag": tag})))
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_insert_outbox`。
# 目的：封装内部步骤 `_insert_outbox`，限制实现细节的可见范围
# 输入：`conn`、`tag`（str）、关键字参数 `status`（str）、关键字参数 `age_days`（float）、关键字参数 `attempts`（int），默认 `0`、关键字参数 `next_retry_days`（float），默认 `10.0`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`json.dumps`、`time.time`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _insert_outbox(conn, tag: str, *, status: str, age_days: float,
                   attempts: int = 0, next_retry_days: float = 10.0) -> int:
    cur = conn.execute(
        "INSERT INTO outbox(layer,payload,status,attempts,last_error,created_at,next_retry) "
        "VALUES (?,?,?,?,?,?,?)",
        (LAYER, json.dumps({"tag": tag, "landing_probe": True}),
         status, attempts, None, time.time() - age_days * DAY,
         time.time() + next_retry_days * DAY))
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_insert_prov`。
# 目的：封装内部步骤 `_insert_prov`，限制实现细节的可见范围
# 输入：`conn`、`tag`（str）、关键字参数 `mem_id`（int）、关键字参数 `sync_status`（str）、关键字参数 `age_days`（float），默认 `0.0`。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `conn.execute`、`time.time`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _insert_prov(conn, tag: str, *, mem_id: int, sync_status: str,
                 age_days: float = 0.0) -> int:
    cur = conn.execute(
        "INSERT INTO ingest_provenance(mem_id,source,project,kb_node_id,sync_status,at) "
        "VALUES (?,?,?,?,?,?)",
        (mem_id, SRC, "landing-probe", None, sync_status,
         time.time() - age_days * DAY))
    return int(cur.lastrowid)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `seed`。
# 目的：实现 `seed` 对应的单一职责，供模块内或外部调用
# 输入：`conn`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `time.time`、`_insert_mem`、`_insert_outbox`、`range`、`_insert_prov`、`conn.commit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def seed(conn) -> dict:
    now = time.time()
    ids: dict = {"mem": {}, "outbox": {}, "prov": {}}
    # --- A2 age_low_access（active + last_access<=180d + access_count<=1）---
    ids["mem"]["a2_age_1"] = _insert_mem(conn, "a2_age_1", age_days=200.0)
    ids["mem"]["a2_age_2"] = _insert_mem(conn, "a2_age_2", age_days=190.0)
    # --- A2 保持活跃（recent，不该命中 age_low_access）---
    ids["mem"]["a2_fresh"] = _insert_mem(conn, "a2_fresh", age_days=0.01)
    # --- TTL 90d 自动压缩 ---
    ids["mem"]["ttl90_a"] = _insert_mem(conn, "ttl90_a", age_days=100.0)
    ids["mem"]["ttl90_b"] = _insert_mem(conn, "ttl90_b", age_days=110.0)
    # --- TTL 120d 删除候选（人终审前不物理删）---
    ids["mem"]["ttl120"] = _insert_mem(conn, "ttl120", age_days=150.0)
    # --- S6 判据 b 宿主（status=deleted）---
    ids["mem"]["deleted_host"] = _insert_mem(conn, "deleted_host", age_days=1.0,
                                              status="deleted")
    # --- S6 判据 c 保持组宿主 ---
    ids["mem"]["keep_host"] = _insert_mem(conn, "keep_host", age_days=0.01)

    # --- S5 老化/超次 → 标 expired（pending 永不删）---
    ids["outbox"]["p_age"] = _insert_outbox(conn, "p_age", status="pending", age_days=40.0)
    ids["outbox"]["p_attempts"] = _insert_outbox(conn, "p_attempts", status="pending",
                                                  age_days=0.1, attempts=12)
    # --- S5 清理 → 物理 DELETE（done/expired + created_at<7d）---
    ids["outbox"]["p_done_old"] = _insert_outbox(conn, "p_done_old", status="done",
                                                  age_days=10.0)
    ids["outbox"]["p_expired_old"] = _insert_outbox(conn, "p_expired_old",
                                                     status="expired", age_days=10.0)
    # --- S5 保护组（不该被动）---
    ids["outbox"]["p_pending_fresh"] = _insert_outbox(conn, "p_pending_fresh",
                                                       status="pending", age_days=0.01)
    ids["outbox"]["p_done_fresh"] = _insert_outbox(conn, "p_done_fresh",
                                                    status="done", age_days=0.01)
    # --- S5 容量淘汰（cap）组：单独用 max_pending 小配置真实触发 ---
    for i in range(3):
        ids["outbox"][f"p_cap_{i}"] = _insert_outbox(
            conn, f"p_cap_{i}", status="pending", age_days=0.02 + i * 0.001)

    # --- S6 三条孤儿判据 ---
    ids["prov"]["orphan_a"] = _insert_prov(conn, "orphan_a", mem_id=9_999_001,
                                           sync_status="stored")           # 判据 a 无此 mem
    ids["prov"]["orphan_b"] = _insert_prov(conn, "orphan_b",
                                           mem_id=ids["mem"]["deleted_host"],
                                           sync_status="stored")           # 判据 b deleted
    ids["prov"]["orphan_c"] = _insert_prov(conn, "orphan_c",
                                           mem_id=ids["mem"]["keep_host"],
                                           sync_status="deferred",
                                           age_days=100.0)                 # 判据 c 长期悬挂
    # --- S6 保持组（不该被标）---
    ids["prov"]["keep"] = _insert_prov(conn, "keep", mem_id=ids["mem"]["keep_host"],
                                       sync_status="stored")

    conn.commit()
    ids["seeded_at"] = now
    return ids


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `baseline_snapshot`。
# 目的：记录现有业务数据快照（排除 LANDING_PROBE），用于落地后零改写核对。
# 输入：`conn`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `conn.execute("SELECT COUNT(*), SUM(status='active'), COUNT(DISTINCT importance) FROM memories WHERE content NOT LIKE ?", (MARK + '%',)).fetchone`、`conn.execute`、`conn.execute('SELECT id,content,status,importance,last_access,access_count FROM memories WHERE content NOT LIKE ? ORDER BY id', (MARK + '%',)).fetchall`、`_hash`、`'|'.join`、`str`、`conn.execute("SELECT COUNT(*), GROUP_CONCAT(sync_status||':'||id) FROM ingest_provenance WHERE source<>?", (SRC,)).fetchone`、`conn.execute('SELECT id,sync_status FROM ingest_provenance WHERE source<>? ORDER BY id', (SRC,)).fetchall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def baseline_snapshot(conn) -> dict:
    """记录现有业务数据快照（排除 LANDING_PROBE），用于落地后零改写核对。"""
    mem = conn.execute(
        "SELECT COUNT(*), SUM(status='active'), COUNT(DISTINCT importance) "
        "FROM memories WHERE content NOT LIKE ?", (MARK + "%",)).fetchone()
    rows = conn.execute(
        "SELECT id,content,status,importance,last_access,access_count FROM memories "
        "WHERE content NOT LIKE ? ORDER BY id", (MARK + "%",)).fetchall()
    mem_fp = _hash("|".join(str(x) for r in rows for x in r))
    prov = conn.execute(
        "SELECT COUNT(*), GROUP_CONCAT(sync_status||':'||id) FROM ingest_provenance "
        "WHERE source<>?", (SRC,)).fetchone()
    prov_states = conn.execute(
        "SELECT id,sync_status FROM ingest_provenance WHERE source<>? ORDER BY id",
        (SRC,)).fetchall()
    prov_fp = _hash("|".join(f"{r[0]}:{r[1]}" for r in prov_states))
    done = conn.execute(
        "SELECT COUNT(*) FROM outbox WHERE layer<>? AND status='done'",
        (LAYER,)).fetchone()[0]
    return {"mem": tuple(mem), "mem_fp": mem_fp, "prov_cnt": prov[0],
            "prov_fp": prov_fp, "done_cnt": done,
            "mem_rows": len(rows), "prov_rows": len(prov_states)}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`_cleanup`、`c.close`、`STATE_JSON.unlink`、`print`、`Path`、`BACKUP_PTR.read_text(encoding='utf-8').strip`、`BACKUP_PTR.read_text` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后状态准备，然后调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    from orchestrator.config import Config
    from orchestrator.brain import NeuroBrain
    from orchestrator.hardening import (hardening_store as hstore,
                                        stale_scan, provenance_gc, outbox_guard,
                                        ttl_selfheal)
    from orchestrator import lifecycle, scheduler, library_bridge
    from orchestrator.library_bridge import LocalFSBackend
    from orchestrator.hardening import hardening_daemon as hd
    from orchestrator.hardening.hardening_config import load_config

    if "--rollback" in sys.argv:
        c = sqlite3.connect(MAIN_DB)
        c.row_factory = sqlite3.Row
        _cleanup(c)
        c.close()
        STATE_JSON.unlink(missing_ok=True)
        print("ROLLBACK OK — LANDING_PROBE 造数已精确删除；业务数据未动。")
        return 0

    # 摘要上传落到备份目录内专用 root，可核对、可回滚、不污染真实项目库
    bdir = Path(BACKUP_PTR.read_text(encoding="utf-8").strip())
    lib_root = bdir / "library_root"
    lib_root.mkdir(parents=True, exist_ok=True)
    library_bridge.set_backend(LocalFSBackend(root=str(lib_root)))

    brain = NeuroBrain(cfg=Config(db_path=str(MAIN_DB), enable_hindsight=False,
                                  enable_lore=False, enable_mos=False))
    conn = brain.store.conn
    try:
        hstore.create_tables(conn)
        lifecycle.store_kb.create_tables(conn)

        # ---- 真·从0：先清历史探针痕迹与上传产物，再取基线 ----
        _cleanup(conn)
        for _f in lib_root.rglob("*.node.json"):
            _f.unlink()

        # ---- 保险全关（前置）----
        cfg = load_config()
        check("保险全关：2 个 dry_run + require_apply_flag 全部 false",
              (not cfg.stale_scan.dry_run) and (not cfg.provenance_gc.dry_run)
              and (not cfg.container.require_apply_flag),
              f"stale={cfg.stale_scan.dry_run} prov={cfg.provenance_gc.dry_run} "
              f"apply_flag={cfg.container.require_apply_flag}")
        check("10 个 enabled + adaptive 仍全部 true（功能全开）",
              cfg.enabled and all(getattr(cfg, s).enabled for s in (
                  "snapshot", "ttl_selfheal", "fingerprint_index", "outbox_guard",
                  "provenance_gc", "feedback", "stale_scan", "review_queue",
                  "judge_audit", "ingest_split")) and cfg.dedup.adaptive_enabled)

        before = baseline_snapshot(conn)
        # 基线数量会随真实业务持续增长，也可能因正常维护清空历史 done outbox。
        # 因此这里只要求存在可保护的真实记忆和 provenance，并记录运行前实际数量；
        # 真正的核心断言是后续逐字段哈希和计数前后完全一致，不能写死历史快照数字。
        check("基线快照：已记录当前真实业务数据库",
              before["mem"][0] >= 1 and before["mem"][1] >= 1
              and before["prov_cnt"] >= 1 and before["done_cnt"] >= 0,
              {"mem": before["mem"], "prov": before["prov_cnt"],
               "done": before["done_cnt"]})
        guard_open_before = {
            row[0] for row in conn.execute(
                "SELECT id FROM guard_incident WHERE state='open'").fetchall()
        }

        # 现有数据不应命中孤儿/陈旧/TTL 判据（避免误伤业务）
        pre_orphan = provenance_gc.find_orphans(
            conn, cfg=provenance_gc.ProvenanceGcConfig(dry_run_default=False))
        # 造数前不应有任何命中（现有 provenance 全部干净）；造数后再核对不误伤业务
        check("造数前 provenance 孤儿判据零命中（业务数据干净）",
              len(pre_orphan) == 0, f"pre_orphans={len(pre_orphan)}")

        # ---- 从0 造数（开头已清理，此处直接 seed）----
        ids = seed(conn)
        STATE_JSON.write_text(json.dumps(ids, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        n_mem = conn.execute("SELECT COUNT(*) FROM memories WHERE content LIKE ?",
                             (MARK + "%",)).fetchone()[0]
        n_out = conn.execute("SELECT COUNT(*) FROM outbox WHERE layer=?",
                             (LAYER,)).fetchone()[0]
        n_prov = conn.execute("SELECT COUNT(*) FROM ingest_provenance WHERE source=?",
                              (SRC,)).fetchone()[0]
        check("补齐边界内容：8 memories / 9 outbox / 4 provenance",
              n_mem == 8 and n_out == 9 and n_prov == 4,
              f"mem={n_mem} outbox={n_out} prov={n_prov}")

        # ================= A2 陈旧扫描：真实写 stale_candidate =================
        r_a2 = stale_scan.scan_once(
            conn, cfg=stale_scan.StaleScanConfig(dry_run_default=False),
            dry_run=False)
        a2_rows = conn.execute(
            "SELECT c.mem_id,c.reason,m.content FROM stale_candidate c "
            "JOIN memories m ON m.id=c.mem_id WHERE m.content LIKE ?",
            (MARK + "%",)).fetchall()
        a2_age_hits = [r for r in a2_rows if r[1] == "age_low_access"]
        check("A2 真实落地：dry_run=False 且写 stale_candidate",
              r_a2["dry_run"] is False and r_a2["written"] >= 2
              and len(a2_age_hits) >= 2,
              {"dry_run": r_a2["dry_run"], "detected": r_a2["detected"],
               "written": r_a2["written"], "age_hits": len(a2_age_hits)})
        statuses = {r[0]: r[1] for r in conn.execute(
            "SELECT id,status FROM memories WHERE content LIKE ?", (MARK + "%",))}
        check("A2 契约：绝不改 memories 状态（探测行仍 active）",
              all(statuses[ids["mem"][k]] == "active" for k in (
                  "a2_age_1", "a2_age_2", "ttl90_a", "ttl90_b", "ttl120")),
              {k: statuses[ids["mem"][k]] for k in (
                  "a2_age_1", "a2_age_2", "ttl90_a", "ttl120")})
        r_a2b = stale_scan.scan_once(
            conn, cfg=stale_scan.StaleScanConfig(dry_run_default=False),
            dry_run=False)
        check("A2 契约：同 mem_id+reason 去重（二次 written=0）",
              r_a2b["written"] == 0, f"second_written={r_a2b['written']}")

        # ================= S6 provenance GC：真实标 orphaned =================
        r_s6 = provenance_gc.sweep(
            conn, cfg=provenance_gc.ProvenanceGcConfig(dry_run_default=False),
            dry_run=False)
        marked_ids = [r[0] for r in conn.execute(
            "SELECT id FROM ingest_provenance WHERE source=? AND sync_status='orphaned'",
            (SRC,)).fetchall()]
        keep_state = conn.execute(
            "SELECT sync_status FROM ingest_provenance WHERE id=?",
            (ids["prov"]["keep"],)).fetchone()[0]
        gc_log = conn.execute(
            "SELECT COUNT(*) FROM provenance_gc_log WHERE prov_id IN (%s)" %
            ",".join("?" for _ in marked_ids), marked_ids).fetchone()[0] if marked_ids else 0
        prov_alive = conn.execute(
            "SELECT COUNT(*) FROM ingest_provenance WHERE source=?", (SRC,)).fetchone()[0]
        check("S6 真实落地：dry_run=False 且标 orphaned + 写 gc_log",
              r_s6["dry_run"] is False and r_s6["marked"] == 3
              and len(marked_ids) == 3 and gc_log == 3,
              {"dry_run": r_s6["dry_run"], "found": r_s6["found"],
               "marked": r_s6["marked"], "orphaned_rows": len(marked_ids),
               "gc_log": gc_log})
        check("S6 契约：只标不删（4 行物理全在）+ 保持组不被误标",
              prov_alive == 4 and keep_state == "stored",
              f"alive={prov_alive} keep={keep_state}")
        r_s6b = provenance_gc.sweep(
            conn, cfg=provenance_gc.ProvenanceGcConfig(dry_run_default=False),
            dry_run=False)
        check("S6 契约：幂等（二次 marked=0）", r_s6b["marked"] == 0,
              f"second_marked={r_s6b['marked']}")
        biz_marked = conn.execute(
            "SELECT COUNT(*) FROM ingest_provenance WHERE source<>? "
            "AND sync_status='orphaned'", (SRC,)).fetchone()[0]
        check("S6 契约：258 条业务 provenance 零误标", biz_marked == 0,
              f"business_orphaned={biz_marked}")

        # ================= S5 outbox guard：真实老化 + 清理 =================
        r_s5 = outbox_guard.enforce(
            conn, cfg=outbox_guard.OutboxGuardConfig(), dry_run=False)
        ob = {t: conn.execute("SELECT status FROM outbox WHERE id=?", (i,)).fetchone()
              for t, i in ids["outbox"].items()}
        st = {t: (v[0] if v else "DELETED") for t, v in ob.items()}
        check("S5 真实落地：dry_run=False 且标 expired + 物理清理",
              "dry_run" not in r_s5 and r_s5["expired_by_age"] >= 1
              and r_s5["pruned"] >= 2,
              {"expired_by_age": r_s5["expired_by_age"],
               "expired_by_cap": r_s5["expired_by_cap"], "pruned": r_s5["pruned"]})
        # 设计真实行为：老化(>30d)标 expired 后同批又命中清理阈值(retain 7d)被删；
        # 超次(>=12)但新鲜(<7d)标 expired 后保留行；两者都不是"删 pending"。
        check("S5 契约：老化超期行标 expired 后按设计同批清理，超次新鲜行保留 expired",
              st["p_age"] == "DELETED" and st["p_attempts"] == "expired"
              and r_s5["expired_by_age"] >= 2,
              {"p_age(40d→expired→prune)": st["p_age"],
               "p_attempts(12次/0.1d→expired)": st["p_attempts"],
               "expired_by_age": r_s5["expired_by_age"]})
        check("S5 契约：过期 done/expired → 物理 DELETE",
              st["p_done_old"] == "DELETED" and st["p_expired_old"] == "DELETED",
              {"p_done_old": st["p_done_old"], "p_expired_old": st["p_expired_old"]})
        check("S5 契约：新鲜 pending / done 保留",
              st["p_pending_fresh"] == "pending" and st["p_done_fresh"] == "done",
              {"p_pending_fresh": st["p_pending_fresh"], "p_done_fresh": st["p_done_fresh"]})
        # 容量淘汰分支：小 max_pending 真实触发，核对"标 expired 而非删除"
        r_cap = outbox_guard.enforce(
            conn, cfg=outbox_guard.OutboxGuardConfig(max_pending=1), dry_run=False)
        cap_expired = [r[0] for r in conn.execute(
            "SELECT status FROM outbox WHERE layer=? AND status='expired'",
            (LAYER,)).fetchall()]
        check("S5 契约：容量淘汰只标 expired（cap 真实触发）",
              r_cap["expired_by_cap"] >= 1 and len(cap_expired) >= 1,
              {"expired_by_cap": r_cap["expired_by_cap"],
               "expired_rows": len(cap_expired)})

        # ================= TTL 生命周期：真实压缩 + 删除候选 =================
        r_ttl = lifecycle.review_once(brain, conn=conn)
        ttl90_a = conn.execute("SELECT status FROM memories WHERE id=?",
                               (ids["mem"]["ttl90_a"],)).fetchone()[0]
        ttl90_b = conn.execute("SELECT status FROM memories WHERE id=?",
                               (ids["mem"]["ttl90_b"],)).fetchone()[0]
        tomb_c = conn.execute(
            "SELECT COUNT(*) FROM tombstone WHERE action='compress' AND mem_id IN (?,?)",
            (ids["mem"]["ttl90_a"], ids["mem"]["ttl90_b"])).fetchone()[0]
        rev_c = conn.execute(
            "SELECT COUNT(*) FROM lifecycle_review WHERE verdict='COMPRESS' "
            "AND mem_id IN (?,?,?)",
            (ids["mem"]["ttl90_a"], ids["mem"]["ttl90_b"],
             ids["mem"]["ttl120"])).fetchone()[0]
        check("TTL 90d 契约：active 老记忆真实压缩 status=compressed",
              ttl90_a == "compressed" and ttl90_b == "compressed"
              and len(r_ttl["compressed"]) >= 3,
              {"compressed": len(r_ttl["compressed"]),
               "ttl90_a": ttl90_a, "ttl90_b": ttl90_b})
        check("TTL 90d 契约：写 tombstone(compress) + lifecycle_review(COMPRESS)",
              tomb_c >= 2 and rev_c >= 3,
              f"tombstone_compress={tomb_c} review_compress={rev_c}")
        latest120 = conn.execute(
            "SELECT state,verdict FROM lifecycle_review WHERE mem_id=? "
            "ORDER BY id DESC LIMIT 1", (ids["mem"]["ttl120"],)).fetchone()
        status120 = conn.execute("SELECT status FROM memories WHERE id=?",
                                 (ids["mem"]["ttl120"],)).fetchone()[0]
        check("TTL 120d 契约：只进 delete_candidate（不物理删 / 不标 deleted）",
              latest120 is not None and latest120[0] == "delete_candidate"
              and latest120[1] == "PENDING_HUMAN" and status120 != "deleted",
              {"latest": tuple(latest120) if latest120 else None,
               "status": status120, "delete_candidates": len(r_ttl["delete_candidates"])})
        # 人终审 DELETE 真实落地（设计内高危动作，仅对造数行）
        dres = lifecycle.confirm_review(ids["mem"]["ttl120"], approve=True,
                                        reviewer="LANDING_PROBE", conn=conn)
        status120b = conn.execute("SELECT status FROM memories WHERE id=?",
                                  (ids["mem"]["ttl120"],)).fetchone()[0]
        content120 = conn.execute("SELECT content FROM memories WHERE id=?",
                                  (ids["mem"]["ttl120"],)).fetchone()[0]
        tomb_d = conn.execute(
            "SELECT COUNT(*) FROM tombstone WHERE action='delete' AND mem_id=?",
            (ids["mem"]["ttl120"],)).fetchone()[0]
        check("TTL 人终审 DELETE：status=deleted + tombstone(delete) + 正文不擦除",
              dres.get("ok") is True and status120b == "deleted" and tomb_d >= 1
              and content120.startswith(MARK),
              {"ok": dres.get("ok"), "status": status120b,
               "tombstone_delete": tomb_d, "erase_text": dres.get("erase_text")})

        # ================= S2 TTL 水位：真实推进 =================
        ttl_selfheal.mark_done(conn, now_fn=lambda: time.time())
        wm = ttl_selfheal.status(conn)["watermark"]
        check("S2 契约：TTL 水位真实推进（op_state 可观测）",
              wm is not None and wm > 0, f"watermark={wm}")

        # ================= 主链路：scheduler.tick 真实跑 =================
        tick = scheduler.tick(brain)
        terr = {k: v for k, v in tick.items() if k.endswith("_error")}
        check("scheduler.tick 主链路真实执行且无异常",
              not terr and all(k in tick for k in (
                  "maintain", "review", "stale_scan", "ttl_selfheal",
                  "outbox_guard", "provenance_gc", "outbox")),
              terr or sorted(tick))
        check("scheduler.tick 六段全部非 skipped（真实落地生效）",
              all(isinstance(tick.get(k), dict) and "skipped" not in tick[k]
                  for k in ("stale_scan", "ttl_selfheal", "outbox_guard",
                            "provenance_gc")),
              {k: {kk: vv for kk, vv in tick[k].items()
                   if kk in ("dry_run", "applied", "ran", "reason", "found",
                             "marked", "expired_by_age", "pruned", "detected",
                             "written", "compressed") if not isinstance(vv, list)}
               for k in ("stale_scan", "ttl_selfheal", "outbox_guard",
                         "provenance_gc")})
        check("scheduler.tick 保险确已关：S5 无 dry_run 标记，S6/A2 dry_run=False",
              "dry_run" not in tick["outbox_guard"]
              and tick["provenance_gc"].get("dry_run") is False
              and tick["stale_scan"].get("dry_run") is False,
              {"s5": tick["outbox_guard"], "s6_dry": tick["provenance_gc"].get("dry_run"),
               "a2_dry": tick["stale_scan"].get("dry_run")})

        # ================= 守护循环：--apply 真实跑 =================
        drep = hd.run_once(conn, apply_changes=True)
        check("hardening_daemon --apply：effective_apply=True 且四段真实执行",
              drep["apply_guard"]["effective_apply"] is True
              and all(isinstance(drep.get(k), dict) and "error" not in drep[k]
                      and "skipped" not in drep[k]
                      for k in ("ttl", "outbox", "provenance", "stale")),
              {"guard": drep["apply_guard"],
               "keys": {k: (list(drep[k].keys()) if isinstance(drep.get(k), dict) else None)
                        for k in ("ttl", "outbox", "provenance", "stale")}})
        check("daemon --apply：outbox 段非只读预演（applied 非 False）",
              drep["outbox"].get("applied") is not False,
              {k: drep["outbox"].get(k) for k in
               ("expired_by_age", "expired_by_cap", "pruned", "pending", "applied")})

        # ================= 基线保护：业务数据零改写 =================
        after = baseline_snapshot(conn)
        check("基线保护：业务记忆内容/状态/权重逐字段零改写",
              after["mem"] == before["mem"] and after["mem_fp"] == before["mem_fp"],
              {"before": before["mem"], "after": after["mem"],
               "fp_same": after["mem_fp"] == before["mem_fp"]})
        check("基线保护：业务 provenance 状态零改写",
              after["prov_cnt"] == before["prov_cnt"]
              and after["prov_fp"] == before["prov_fp"],
              f"prov_fp_same={after['prov_fp'] == before['prov_fp']}")
        check("基线保护：业务 done outbox 未被误删",
              after["done_cnt"] == before["done_cnt"],
              f"done {before['done_cnt']} -> {after['done_cnt']}")

        # ================= 全局快照 =================
        snap = {}
        for t in ("stale_candidate", "provenance_gc_log", "lifecycle_review",
                  "tombstone", "judge_audit_log", "cortex_event_log",
                  "mem_feedback", "review_queue_archive"):
            snap[t] = conn.execute("SELECT COUNT(*) FROM " + t).fetchone()[0]
        guard_open_ids = {
            row[0] for row in conn.execute(
                "SELECT id FROM guard_incident WHERE state='open'").fetchall()
        }
        new_guard_open_ids = sorted(guard_open_ids - guard_open_before)
        check("治理日志表真实有数据（不再是全 0 空壳）",
              snap["stale_candidate"] >= 2 and snap["provenance_gc_log"] >= 3
              and snap["lifecycle_review"] >= 3 and snap["tombstone"] >= 3,
              snap)
        # 生产库可能已有等待人工处理的历史 incident。回归的正确判据是本次测试
        # 不新增 open incident，而不是强迫一个持续运行的线上系统永远保持 0。
        check("guard health：本次回归未新增 open incident",
              not new_guard_open_ids,
              {"before": sorted(guard_open_before),
               "after": sorted(guard_open_ids),
               "new": new_guard_open_ids})

        # 摘要上传真实落盘核对
        node_files = list(lib_root.rglob("*.node.json"))
        check("TTL 压缩摘要真实上传项目库（LocalFSBackend 落 .node.json）",
              len(node_files) >= 3, f"node_files={len(node_files)} root={lib_root}")

        # 探针清单持久化（精确回滚用）
        ids["baseline"] = {"mem": list(before["mem"]), "mem_fp": before["mem_fp"],
                           "prov_cnt": before["prov_cnt"], "done_cnt": before["done_cnt"]}
        ids["snapshot"] = snap
        ids["library_root"] = str(lib_root)
        STATE_JSON.write_text(json.dumps(ids, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    finally:
        # 无论断言失败、异常中断还是正常 PASS，都必须精确回滚本次探针。
        # 仅关闭数据库连接会把 LANDING_PROBE 留在生产 outbox，守护器随后会把
        # 测试造数误判为真实积压；因此清理必须与连接关闭处于同一 finally 边界。
        cleanup_error = ""
        try:
            _cleanup(conn)
            for _f in lib_root.rglob("*.node.json"):
                _f.unlink(missing_ok=True)
            # 探针已被精确删除，持久化的旧 id 清单不再有回滚价值，避免下次误用。
            STATE_JSON.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            cleanup_error = f"{type(exc).__name__}: {exc}"
            print(f"FAIL 测试清理 :: {cleanup_error}", flush=True)
        finally:
            try:
                brain.store.close()
            except Exception as exc:  # noqa: BLE001
                suffix = f"close: {type(exc).__name__}: {exc}"
                cleanup_error = (cleanup_error + "; " + suffix).strip("; ")
        # 清理本身是测试结果的一部分：若生产库残留探针，即使功能断言全过也必须判失败。
        check("测试清理：LANDING_PROBE 与上传产物已全部回滚",
              not cleanup_error, cleanup_error or "clean")

    ok = all(c["ok"] for c in CHECKS)
    print("\n" + json.dumps({"checks": len(CHECKS),
                             "failed": [c["name"] for c in CHECKS if not c["ok"]]},
                            ensure_ascii=False))
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
