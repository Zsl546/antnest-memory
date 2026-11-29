"""端到端融合冒烟（主理人汇编）：验证新增扩展与原有系统共享同一 DB 且行为联动。

与 verify_extensions_local.py（模块自检）、verify_extensions_adversarial.py（独立测试）互补：
本脚本只验证一个核心命题——「新增与原有真正融合在同一数据库，且压缩后原有检索自动联动」。
从零临时 DB 开始，全部本地降级，无外部凭证。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：端到端融合冒烟（主理人汇编）：验证新增扩展与原有系统共享同一 DB 且行为联动。 与 verify_extensions_local.py（模块自检）、verify_extensions_adversarial.py（独立测试）互补： 本脚本只验证一个核心命题——「新增与原有真正融合在同一数据库，且压缩后原有检索自动联动」。 从零临时 DB 开始，全部本地降级，无外部凭证。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import sys
import time
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = 0
FAIL = 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`cond`（bool）、`evidence`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, cond: bool, evidence: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✅ PASS  {name}" + (f"  [{evidence}]" if evidence else ""))
    else:
        FAIL += 1
        print(f"  ❌ FAIL  {name}  [{evidence}]")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `print`、`tempfile.mkdtemp`、`os.path.join`、`Config`、`NeuroBrain`、`brain.remember`、`check`、`brain.recall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    print("=" * 68)
    print("神经元大脑 · 新增×原有 融合冒烟（同一 DB 共享 + 行为联动）")
    print("=" * 68)

    tmpdir = tempfile.mkdtemp(prefix="neuro-fusion-")
    db_path = os.path.join(tmpdir, "memory.db")
    os.environ["NEURO_DB_PATH"] = db_path

    # ---------- 1. 原有系统：NeuroBrain 写入一条记忆 ----------
    print("\n【1】原有系统写入（NeuroBrain）")
    from orchestrator.brain import NeuroBrain
    from orchestrator.config import Config
    cfg = Config()
    brain = NeuroBrain(cfg)
    r = brain.remember("会话存储改用 Memcached 提升性能", mem_type="fact")
    check("原有写入 stored", r.status == "stored", f"status={r.status}")
    mid = r.mem_id
    hit = brain.recall("Memcached")
    check("原有检索命中", any(h.get("id") == mid for h in hit), f"命中{len(hit)}条")

    # ---------- 2. 新增扩展：在同一 DB 建表，并读回同一条记忆 ----------
    print("\n【2】新增扩展在同一 DB 建表并读回同一记忆（融合核心）")
    from orchestrator import store_kb
    conn = brain.store.conn  # 复用原有系统的真实 DB 连接
    store_kb.create_tables(conn)
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for t in ("lifecycle_review", "kb_staging", "kb_provenance", "tombstone"):
        check(f"新表 {t} 与老表同库", t in tables and "memories" in tables, t)
    mem = store_kb.get_memory(conn, mid)
    check("扩展读回原有记忆（同库共享）", mem is not None and "Memcached" in mem["content"],
          f"id={mid}")

    # ---------- 3. 行为联动：把 last_access 调到 91 天前，触发 90 天压缩 ----------
    print("\n【3】行为联动：90 天压缩后，原有检索应自动排除（active_rows 联动）")
    old_ts = time.time() - 91 * 86400
    conn.execute("UPDATE memories SET last_access=? WHERE id=?", (old_ts, mid))
    conn.commit()
    from orchestrator import lifecycle
    rr = lifecycle.review_once(brain, conn=conn, now=time.time())  # judge=None：压缩无需判定
    compressed_ids = [(c.get("mem_id") if isinstance(c, dict) else c)
                      for c in rr.get("compressed", [])]
    check("90 天自动压缩（judge=None 也执行）", mid in compressed_ids,
          f"compressed={compressed_ids}")
    mem2 = store_kb.get_memory(conn, mid)
    check("状态变 compressed", mem2["status"] == "compressed", mem2["status"])
    state = store_kb.latest_lifecycle_review(conn, mid)
    check("审核态 pending_review（后审）", state and state["state"] == "pending_review",
          state["state"] if state else "None")
    tombs = store_kb.list_tombstones(conn, mem_id=mid)
    check("写墓碑 action=compress", any(t["action"] == "compress" for t in tombs))
    check("压缩仍留原文（可恢复）", "Memcached" in mem2["content"])
    # 关键联动断言：原有检索不再返回该记忆
    hit2 = brain.recall("Memcached")
    check("原有检索自动排除压缩记忆（行为联动）",
          not any(h.get("id") == mid for h in hit2), f"命中{len(hit2)}条")

    # ---------- 4. 融合不破坏原有：回归基线（subprocess 调用，避免污染当前进程环境）----------
    print("\n【4】融合不破坏原有")
    import subprocess
    reg = subprocess.run(
        [sys.executable, os.path.join(ROOT, "demo", "regression_baseline.py"), "--check"],
        cwd=ROOT, capture_output=True, text=True, timeout=60)
    check("回归基线零差异", reg.returncode == 0,
          (reg.stdout or reg.stderr).strip().splitlines()[-1] if (reg.stdout or reg.stderr) else "")

    print("\n" + "=" * 68)
    print(f"融合冒烟汇总：PASS={PASS}  FAIL={FAIL}  " + ("✅ 融合成立" if FAIL == 0 else "❌ 存在问题"))
    print("=" * 68)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
