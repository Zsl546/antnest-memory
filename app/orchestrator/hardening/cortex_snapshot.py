"""S1 · 内存态状态易失 —— 严格 WAL 事件日志 + 启动回放（设计 §1）。

纯加法：`SnapshotCortex(ProjectAwareCortex)` 为新子类，仅 override
broadcast / propose_distill / submit_project / review 四个方法，每行 super()
前后只插入事件写入，父类方法体逐字不动；红线 7 文件与半红线文件零触碰。

严格 WAL（anchor/pending）：先算确定性结果并落盘，再调 super() 改内存。
半 WAL（need_human，诚实标注）：judge 结果须先调 super() 才知道，故「先判定
后落盘」，存在单条审计丢失窗口（设计 §1.7）。

零污染：conn / now_fn 全部注入，本模块不读路径、不写死时钟。
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, asdict

from ..brain_hub import Cortex, Anchor, DistillItem, _sha
from ..project_cortex import ProjectAwareCortex
from ..project_brain_registry import PROJECT_KNOWLEDGE, project_env
from . import hardening_store as hstore
from .hardening_config import clock

_KIND_ANCHOR = "anchor_added"
_KIND_PENDING = "pending_added"
_KIND_NEED_HUMAN = "need_human_added"
_KIND_SNAPSHOT = "state_snapshot"


@dataclass
class SnapshotConfig:
    replay_on_init: bool = True
    max_events: int = 100_000
    keep_events_after_compact: int = 20_000


class CortexSnapshotStore:
    """WAL 事件日志：append / events / compact / stats，全部走注入 conn。"""

    def __init__(self, conn: sqlite3.Connection, cfg: SnapshotConfig | None = None,
                 now_fn=None):
        self.conn = conn
        self.cfg = cfg or SnapshotConfig()
        self.now_fn = clock(now_fn)
        hstore.create_tables(conn)

    def append(self, *, kind: str, payload: dict, note: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO cortex_event_log(kind,payload,at,note) VALUES (?,?,?,?)",
            (kind, json.dumps(payload, ensure_ascii=False, default=str),
             float(self.now_fn()), note))
        self.conn.commit()
        return int(cur.lastrowid)

    def events(self, *, after_seq: int = 0) -> list[dict]:
        rows = self.conn.execute(
            "SELECT seq,kind,payload,at,note FROM cortex_event_log "
            "WHERE seq>? ORDER BY seq", (int(after_seq),)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["payload"] = json.loads(d["payload"])
            except (ValueError, TypeError):
                d["payload"] = {}
            out.append(d)
        return out

    def _rebuild(self, evs: list[dict]):
        """从事件序列还原三类状态；state_snapshot 带 upto_seq，仅重放其后增量。"""
        anchors: dict[str, Anchor] = {}
        pending: list[DistillItem] = []
        need_human: list[dict] = []
        last_snap = None
        upto = 0
        for e in evs:
            if e["kind"] == _KIND_SNAPSHOT:
                last_snap = e
                try:
                    upto = int((e.get("payload") or {}).get("upto_seq", 0))
                except (ValueError, TypeError):
                    upto = 0
        for e in evs:
            if e["seq"] <= upto and e["kind"] != _KIND_SNAPSHOT:
                continue
            kind, p = e["kind"], (e.get("payload") or {})
            if kind == _KIND_SNAPSHOT:
                if last_snap is None or e["seq"] != last_snap["seq"]:
                    continue  # 只应用最后一条全量快照
                for d in p.get("anchors", []):
                    anchors[d["digest"]] = Anchor(**d)
                pending = [DistillItem(**d) for d in p.get("pending", [])]
                need_human = [dict(d) for d in p.get("need_human", [])]
            elif kind == _KIND_ANCHOR:
                anchors[p["digest"]] = Anchor(**p)
            elif kind == _KIND_PENDING:
                pending.append(DistillItem(**p))
            elif kind == _KIND_NEED_HUMAN:
                need_human.append(dict(p))
        last_seq = evs[-1]["seq"] if evs else 0
        return anchors, pending, need_human, last_seq

    def compact(self, *, keep_recent: int | None = None) -> dict:
        """把 seq<=cutoff 的早事件折叠为 1 条 state_snapshot，再删旧事件。

        绝不丢在途项：快照保存三类全量状态；保留最近 keep_recent 条增量事件；
        水位写 op_state('cortex.compact.last_seq') 供审计。
        """
        keep = int(keep_recent) if keep_recent is not None else max(
            1, int(self.cfg.keep_events_after_compact) - 1)
        evs = self.events()
        if len(evs) <= keep:
            return {"compacted": False, "events": len(evs), "folded": 0,
                    "cutoff_seq": 0, "kept": len(evs)}
        old = evs[:-keep]
        cutoff = int(old[-1]["seq"])
        anchors, pending, need_human, _ = self._rebuild(evs)
        snapshot_payload = {
            "upto_seq": cutoff,
            "anchors": [asdict(a) for a in anchors.values()],
            "pending": [asdict(p) for p in pending],
            "need_human": [dict(d) for d in need_human],
        }
        self.append(kind=_KIND_SNAPSHOT, payload=snapshot_payload,
                    note=f"compact:fold<={cutoff}")
        self.conn.execute("DELETE FROM cortex_event_log WHERE seq<=?", (cutoff,))
        self.conn.commit()
        hstore.op_set(self.conn, "cortex.compact.last_seq", cutoff, now_fn=self.now_fn)
        return {"compacted": True, "events": len(self.events()),
                "folded": len(old), "cutoff_seq": cutoff, "kept": keep}

    def stats(self) -> dict:
        rows = self.conn.execute(
            "SELECT kind, COUNT(*) c FROM cortex_event_log GROUP BY kind").fetchall()
        total = self.conn.execute("SELECT COUNT(*) FROM cortex_event_log").fetchone()[0]
        last = self.conn.execute("SELECT MAX(seq) FROM cortex_event_log").fetchone()[0]
        return {"total": total, "by_kind": {r["kind"]: r["c"] for r in rows},
                "last_seq": last or 0,
                "compact_last_seq": hstore.op_get_float(self.conn, "cortex.compact.last_seq")}


class SnapshotCortex(ProjectAwareCortex):
    """带 WAL 回放的项目感知总大脑；super() 原逻辑逐字不动。"""

    def __init__(self, *args, snapshot_store: CortexSnapshotStore,
                 now_fn=None, review_queue_guard=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._snapshot = snapshot_store
        self.now_fn = snapshot_store.now_fn if now_fn is None else clock(now_fn)
        self._review_guard = review_queue_guard
        self._last_replay: dict = {"anchors": 0, "pending": 0,
                                   "need_human": 0, "last_seq": 0}
        if snapshot_store.cfg.replay_on_init:
            self._last_replay = self.replay()

    def replay(self) -> dict:
        anchors, pending, need_human, last_seq = self._snapshot._rebuild(
            self._snapshot.events())
        self._anchors = anchors
        self._pending = pending
        self._need_human = need_human
        out = {"anchors": len(self._anchors), "pending": len(self._pending),
               "need_human": len(self._need_human), "last_seq": last_seq}
        self._last_replay = out
        return out

    # ---------- 严格 WAL：先落盘，再 super() 改内存 ----------
    def broadcast(self, task: str) -> Anchor:
        a = Anchor(task=task, digest=_sha(task), created_at=float(self.now_fn()))
        self._snapshot.append(kind=_KIND_ANCHOR, payload=asdict(a))
        return super().broadcast(task)

    def propose_distill(self, anchor, env, content, mem_type="fact") -> DistillItem:
        item = DistillItem(env=env, content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._snapshot.append(kind=_KIND_PENDING, payload=asdict(item))
        return super().propose_distill(anchor, env, content, mem_type)

    def submit_project(self, anchor, slug, content,
                       *, mem_type: str = PROJECT_KNOWLEDGE) -> DistillItem:
        item = DistillItem(env=project_env(slug), content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._snapshot.append(kind=_KIND_PENDING, payload=asdict(item))
        return super().submit_project(anchor, slug, content, mem_type=mem_type)

    # ---------- 半 WAL：先 super() 判定，NEED_HUMAN 再落盘（诚实标注）----------
    def review(self, item: DistillItem) -> dict:
        before = len(self._need_human)
        rv = super().review(item)
        if rv.get("decision") == "NEED_HUMAN" and len(self._need_human) > before:
            entry = dict(self._need_human[-1])
            self._snapshot.append(kind=_KIND_NEED_HUMAN, payload=entry)
            if self._review_guard is not None:
                kept, _info = self._review_guard.enforce(self._need_human)
                self._need_human[:] = kept
        return rv

    def status(self) -> dict:
        st = super().status()
        st["snapshot_wal"] = self._snapshot.stats()
        st["last_replay"] = dict(self._last_replay)
        st["review_queue_guard"] = self._review_guard is not None
        return st
