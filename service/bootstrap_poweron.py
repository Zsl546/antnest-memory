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


def _align_env() -> None:
    os.environ.setdefault("PYTHONPATH", str(PROJECT_ROOT))
    os.environ["NO_PROXY"] = "*"
    os.environ["PYTHONUTF8"] = "1"
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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
