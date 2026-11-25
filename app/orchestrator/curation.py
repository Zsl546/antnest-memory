"""全局精选层（Global Curated Layer）单向提炼与审核（纯加法）。

项目库 approved 条目 → judge 相关性判定 → gate(PROMOTE) → 人终审 →
单向写入 _全局精选 folder（只读回灌源，对项目库无写权）。
绝不反向/横向自动写入项目库；进入精选层的每条都写 kb_provenance 可溯源。
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile

from . import store_kb, library_bridge, judge as judge_mod


def entry_id(project: str, source_url: str) -> str:
    """稳定 id = sha256(project + source_url)[:16]（设计 §9.2）。"""
    return hashlib.sha256(f"{project}{source_url}".encode("utf-8")).hexdigest()[:16]


def _default_conn() -> sqlite3.Connection:
    db = os.getenv("NEURO_DB_PATH", os.path.expanduser("~/.neuro-brain/memory.db"))
    parent = os.path.dirname(db)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _global_folder() -> str:
    """全局精选层 folder（独立建库，只读回灌源）。'待建'回退稳定占位名。"""
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "projects.yaml")
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        fid = str((d.get("global_curated") or {}).get("folder_node_id") or "")
        if fid and fid != "待建":
            return fid
    except Exception:
        pass
    return "_全局精选"


def _promote_item(item: dict, *, reviewer: str, conn, bridge) -> dict:
    """把单条 approved 内容写入全局精选层并绑定溯源（单向）。"""
    target = _global_folder()
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".md", prefix="kb-curated-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(item.get("clean_text") or "")
        res = bridge.upload(tmp, parent_node_id=target, node_kind="doc")
        if not res.ok:
            return {"ok": False, "item_id": item["id"], "error": res.error}
        eid = entry_id(item["project"], item["source_url"])
        store_kb.write_provenance(
            conn,
            entry={"entry_id": eid, "source_url": item["source_url"]},
            source={"source_url": item["source_url"], "source_kind": "web",
                    "content_sha256": item["content_hash"], "node_state": "active"},
            project="__global_curated__", node_id=res.node_id,
            verdict="HUMAN_PROMOTE", reviewer=reviewer)
        store_kb.set_staging_state(conn, item["id"], "ingested")
        return {"ok": True, "item_id": item["id"], "entry_id": eid,
                "node_id": res.node_id, "target": target}
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def promote_once(*, judge=None, reviewer: str, conn=None, bridge=None) -> dict:
    """汇总各项目库 approved 条目 → judge → gate(PROMOTE)。
    PROMOTE 属高危动作，gate 默认判 NEED_HUMAN（进人终审队列，不直接写精选层）。
    """
    conn = conn or _default_conn()
    bridge = bridge or library_bridge.get_backend()
    store_kb.create_tables(conn)
    approved = store_kb.list_staging(conn, state="approved")
    out: dict = {"candidates": len(approved), "need_human": [],
                 "blocked": [], "promoted": []}
    for item in approved:
        verdict = judge_mod.judge_relevance(item.get("clean_text", ""), judge=judge)
        decision = judge_mod.gate(verdict, "promote", human_confirmed=False)
        if decision == "BLOCK":
            store_kb.set_staging_state(conn, item["id"], "rejected")
            out["blocked"].append({"item_id": item["id"], "reason": verdict.reason})
        elif decision == "NEED_HUMAN":
            store_kb.set_staging_state(conn, item["id"], "judged")
            out["need_human"].append({"item_id": item["id"], "project": item["project"],
                                      "verdict": verdict.label,
                                      "confidence": verdict.confidence,
                                      "reason": verdict.reason})
        else:
            # 仅当配置把 PROMOTE 移出高危集合时才可能直接放行（非默认）
            out["promoted"].append(
                _promote_item(item, reviewer=reviewer, conn=conn, bridge=bridge))
    return out


def confirm_promotion(item_id: int, *, reviewer: str, approve: bool,
                      conn=None, bridge=None) -> dict:
    """人终审入口：批准则单向写入全局精选层；驳回则标 rejected。"""
    conn = conn or _default_conn()
    bridge = bridge or library_bridge.get_backend()
    store_kb.create_tables(conn)
    row = conn.execute("SELECT * FROM kb_staging WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return {"ok": False, "error": "条目不存在"}
    item = dict(row)
    if not approve:
        # 精选驳回只改 kb_staging.state，不写 tombstone（墓碑专用于生命周期 compress/delete）
        store_kb.set_staging_state(conn, item_id, "rejected")
        return {"ok": True, "item_id": item_id, "action": "reject_promotion"}
    return _promote_item(item, reviewer=reviewer, conn=conn, bridge=bridge)
