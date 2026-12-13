"""蚁巢守护跨进程收敛回归。

语言与运行环境：Python 3.11、SQLite WAL 与 threading。
命名格式：函数和变量使用 snake_case，检查名使用可读中文。
文件目的：验证多个 Codex 会话同时连接一个数据库时，守护只保留一个后台
          主实例，并且同一 fingerprint 的活动事件在并发下始终唯一。
主要实现逻辑：
  1. 多线程并发写同一事件，验证唯一部分索引和竞态回退；
  2. 多连接竞争后台租约，验证同一时刻只有一个 owner；
  3. 构造四个 GuardianHub，验证 coordinator 只在一个进程内执行任务；
  4. 构造历史重复事件，验证迁移只保留最新活动行。
方案优势：直接使用真实 SQLite 事务与线程，不依赖云模型；相比只看最终
          guard_status，本回归能在本地稳定复现竞态并验证数据库级约束。
输入与输出：无参数运行；成功退出码为 0。
副作用：只写临时目录中的测试数据库。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：蚁巢守护跨进程收敛回归。 语言与运行环境：Python 3.11、SQLite WAL 与 threading。 命名格式：函数和变量使用 snake_case，检查名使用可读中文。 文件目的：验证多个 Codex 会话同时连接一个数据库时，守护只保留一个后台 主实例，并且同一 fingerprint 的活动事件在并发下始终唯一。 主要实现逻辑： 1. 多线程并发写同一事件，验证唯一部分索引和竞态回退； 2. 多连接竞争后台租约，验证同一时刻只有一个 owner； 3. 构造
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from orchestrator.guardian import guardian_store as gstore  # noqa: E402
from orchestrator.guardian.guardian_config import GuardianConfig  # noqa: E402
from orchestrator.guardian.guardian_core import GuardianHub  # noqa: E402


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：执行一项断言，失败时保留可读证据。
# 输入：`condition`（bool）、`name`（str）、`detail`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `AssertionError`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(condition: bool, name: str, detail: str = "") -> None:
    """执行一项断言，失败时保留可读证据。"""

    if not condition:
        raise AssertionError(f"{name} 失败：{detail}")
    print(f"[PASS] {name}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `connect`。
# 目的：打开一个测试连接，并启用与生产一致的 busy_timeout。
# 输入：`path`（str）。
# 输出：返回类型声明为 `sqlite3.Connection`。
# 副作用：函数体直接调用 `sqlite3.connect`、`conn.execute`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def connect(path: str) -> sqlite3.Connection:
    """打开一个测试连接，并启用与生产一致的 busy_timeout。"""

    conn = sqlite3.connect(path, check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `insert_same_incident`。
# 目的：并发工作线程：对同一 fingerprint 尝试创建事件。
# 输入：`path`（str）、`index`（int）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `connect`、`gstore.upsert_incident`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def insert_same_incident(path: str, index: int) -> None:
    """并发工作线程：对同一 fingerprint 尝试创建事件。"""

    conn = connect(path)
    try:
        gstore.upsert_incident(
            conn,
            kind="error", subtype="probe", severity="warn", tool="test",
            fingerprint="E|same-probe|payload", title=f"并发探针 {index}",
            detail={"index": index}, at=1000.0 + index,
            suppress_window_s=0,
        )
    finally:
        conn.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：运行守护收敛和并发唯一性回归。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `tempfile.TemporaryDirectory`、`os.path.join`、`connect`、`gstore.create_tables`、`setup.close`、`ThreadPoolExecutor`、`list`、`pool.map` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """运行守护收敛和并发唯一性回归。"""

    with tempfile.TemporaryDirectory(prefix="antnest-guardian-") as root:
        db_path = os.path.join(root, "guardian.db")
        setup = connect(db_path)
        gstore.create_tables(setup)
        setup.close()

        # 8 个线程同时命中同一事件指纹；数据库必须只留下一个活动事件。
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: insert_same_incident(db_path, i), range(32)))
        verify = connect(db_path)
        rows = verify.execute(
            "SELECT id,occurrences FROM guard_incident "
            "WHERE fingerprint=? AND state IN ('open','ack')",
            ("E|same-probe|payload",)).fetchall()
        check(len(rows) == 1, "并发事件只有一条活动行", repr([dict(r) for r in rows]))
        check(int(rows[0]["occurrences"]) == 32,
              "并发事件计数无丢失", f"occurrences={rows[0]['occurrences']}")

        # 迁移前人为制造两条活动重复行，再调用 create_tables；旧的重复行
        # 必须标为 resolved，最新行保留，历史总量不删除。
        verify.executescript(
            "DROP INDEX IF EXISTS uq_guard_inc_active_fingerprint;")
        verify.execute(
            "INSERT INTO guard_incident(kind,subtype,severity,tool,fingerprint,"
            "title,detail,first_at,last_at,occurrences,state,suppressed_until) "
            "VALUES ('error','legacy','warn','test','E|legacy','旧1','{}',1,1,1,'open',0)")
        verify.execute(
            "INSERT INTO guard_incident(kind,subtype,severity,tool,fingerprint,"
            "title,detail,first_at,last_at,occurrences,state,suppressed_until) "
            "VALUES ('error','legacy','warn','test','E|legacy','旧2','{}',2,2,1,'open',0)")
        verify.commit()
        before = verify.execute("SELECT COUNT(*) FROM guard_incident").fetchone()[0]
        gstore.create_tables(verify)
        active = verify.execute(
            "SELECT COUNT(*) FROM guard_incident WHERE fingerprint='E|legacy' "
            "AND state IN ('open','ack')").fetchone()[0]
        after = verify.execute("SELECT COUNT(*) FROM guard_incident").fetchone()[0]
        check(active == 1, "历史重复迁移后只剩一条活动事件", f"active={active}")
        check(after == before, "迁移保留审计历史不做物理删除",
              f"before={before}, after={after}")
        verify.close()

        # 四个独立连接竞争同一个后台租约：首个成功，其他失败。
        conns = []
        for _ in range(4):
            conn = connect(db_path)
            gstore.create_tables(conn)
            conns.append(conn)
        leaders = [
            gstore.acquire_background_lease(
                conn, f"owner-{i}", ttl_s=30, pid=1000 + i, now_fn=lambda: 1000.0)
            for i, conn in enumerate(conns)
        ]
        check(leaders == [True, False, False, False],
              "跨连接只允许一个后台主实例", repr(leaders))
        for conn in conns:
            conn.close()

        # 四个 hub 共用同一数据库，coordinate 线程启动后只应有一个 leader。
        cfg = GuardianConfig()
        cfg.block.sample_interval_s = 2
        cfg.block.heartbeat.interval_s = 2
        cfg.block.active_probe.enabled = False
        cfg.block.lock_probe = False
        hubs = []
        for _ in range(4):
            conn = connect(db_path)
            hub = GuardianHub(cfg=cfg, conn=conn, now_fn=time.time)
            hub.start_threads()
            hubs.append(hub)
        time.sleep(0.6)
        leaders_now = [hub for hub in hubs if hub._background_leader]
        check(len(leaders_now) == 1, "四个 MCP hub 只运行一个后台主实例",
              repr([hub._threads_status() for hub in hubs]))
        for hub in hubs:
            hub.stop()
            hub.conn.close()

        # 审计表里只要有历史 REDISTILL 标签，就应报告可用覆盖；窗口内无异常
        # 不能被误报成“无信号”。
        audit_conn = connect(db_path)
        audit_conn.executescript("""
            CREATE TABLE IF NOT EXISTS judge_audit_log(
                subject_id TEXT, label TEXT, at REAL);
            CREATE TABLE IF NOT EXISTS cortex_event_log(
                kind TEXT, payload TEXT, at REAL, note TEXT);
        """)
        audit_conn.execute(
            "INSERT INTO judge_audit_log(subject_id,label,at) VALUES (?,?,?)",
            ("anchor-old", "REDISTILL", 10.0))
        audit_conn.commit()
        audit_hub = GuardianHub(cfg=GuardianConfig(), conn=audit_conn, now_fn=time.time)
        audit_hub._detect_audit_loops(1000.0)
        check(audit_hub.detector_coverage()["loop.redistill"] is True,
              "历史审计存在时 coverage 不再误报 insufficient_signal",
              json.dumps(audit_hub._audit_stats, ensure_ascii=False))
        audit_conn.close()

        print(json.dumps({
            "status": "PASS",
            "concurrent_occurrences": 32,
            "active_incidents_per_fingerprint": 1,
            "background_leaders": 1,
        }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
