"""S1 · 内存态状态易失 —— 严格 WAL 事件日志 + 启动回放（设计 §1）。

纯加法：`SnapshotCortex(ProjectAwareCortex)` 为新子类，仅 override
broadcast / propose_distill / submit_project / review 四个方法，每行 super()
前后只插入事件写入，父类方法体逐字不动；红线 7 文件与半红线文件零触碰。

严格 WAL（anchor/pending）：先算确定性结果并落盘，再调 super() 改内存。
半 WAL（need_human，诚实标注）：judge 结果须先调 super() 才知道，故「先判定
后落盘」，存在单条审计丢失窗口（设计 §1.7）。

零污染：conn / now_fn 全部注入，本模块不读路径、不写死时钟。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：S1 · 内存态状态易失 —— 严格 WAL 事件日志 + 启动回放（设计 §1）。 纯加法：`SnapshotCortex(ProjectAwareCortex)` 为新子类，仅 override broadcast / propose_distill / submit_project / review 四个方法，每行 super() 前后只插入事件写入，父类方法体逐字不动；红线 7 文件与半红线文件零触碰。 严格 WAL（anchor/pending）：先算确定性结果并落
# 主要实现逻辑：先加载依赖与符号，定义 3 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SnapshotConfig`。
# 目的：定义 `SnapshotConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class SnapshotConfig:
    replay_on_init: bool = True
    max_events: int = 100_000
    keep_events_after_compact: int = 20_000


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `CortexSnapshotStore`。
# 目的：WAL 事件日志：append / events / compact / stats，全部走注入 conn。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `SnapshotConfig`、`clock`、`hstore.create_tables`、`self.conn.execute`、`json.dumps`、`float`、`self.now_fn`、`self.conn.commit` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class CortexSnapshotStore:
    """WAL 事件日志：append / events / compact / stats，全部走注入 conn。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`conn`（sqlite3.Connection）、`cfg`（SnapshotConfig | None），默认 `None`、`now_fn`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `SnapshotConfig`、`clock`、`hstore.create_tables`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, conn: sqlite3.Connection, cfg: SnapshotConfig | None = None,
                 now_fn=None):
        self.conn = conn
        self.cfg = cfg or SnapshotConfig()
        self.now_fn = clock(now_fn)
        hstore.create_tables(conn)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `append`。
    # 目的：实现 `append` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `kind`（str）、关键字参数 `payload`（dict）、关键字参数 `note`（str），默认 `''`。
    # 输出：返回类型声明为 `int`。
    # 副作用：函数体直接调用 `self.conn.execute`、`json.dumps`、`float`、`self.now_fn`、`self.conn.commit`、`int`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def append(self, *, kind: str, payload: dict, note: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO cortex_event_log(kind,payload,at,note) VALUES (?,?,?,?)",
            (kind, json.dumps(payload, ensure_ascii=False, default=str),
             float(self.now_fn()), note))
        self.conn.commit()
        return int(cur.lastrowid)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `events`。
    # 目的：实现 `events` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、关键字参数 `after_seq`（int），默认 `0`。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT seq,kind,payload,at,note FROM cortex_event_log WHERE seq>? ORDER BY seq', (int(after_seq),)).fetchall`、`self.conn.execute`、`int`、`dict`、`json.loads`、`out.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_rebuild`。
    # 目的：从事件序列还原三类状态；state_snapshot 带 upto_seq，仅重放其后增量。
    # 输入：实例自身、`evs`（list[dict]）。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `int`、`(e.get('payload') or {}).get`、`e.get`、`p.get`、`Anchor`、`DistillItem`、`dict`、`pending.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `compact`。
    # 目的：把 seq<=cutoff 的早事件折叠为 1 条 state_snapshot，再删旧事件。 绝不丢在途项：快照保存三类全量状态；保留最近 keep_recent 条增量事件； 水位写 op_state('cortex.compact.last_seq') 供审计。
    # 输入：实例自身、关键字参数 `keep_recent`（int | None），默认 `None`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `int`、`max`、`self.events`、`len`、`self._rebuild`、`asdict`、`anchors.values`、`dict` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `stats`。
    # 目的：实现 `stats` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.conn.execute('SELECT kind, COUNT(*) c FROM cortex_event_log GROUP BY kind').fetchall`、`self.conn.execute`、`self.conn.execute('SELECT COUNT(*) FROM cortex_event_log').fetchone`、`self.conn.execute('SELECT MAX(seq) FROM cortex_event_log').fetchone`、`hstore.op_get_float`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def stats(self) -> dict:
        rows = self.conn.execute(
            "SELECT kind, COUNT(*) c FROM cortex_event_log GROUP BY kind").fetchall()
        total = self.conn.execute("SELECT COUNT(*) FROM cortex_event_log").fetchone()[0]
        last = self.conn.execute("SELECT MAX(seq) FROM cortex_event_log").fetchone()[0]
        return {"total": total, "by_kind": {r["kind"]: r["c"] for r in rows},
                "last_seq": last or 0,
                "compact_last_seq": hstore.op_get_float(self.conn, "cortex.compact.last_seq")}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SnapshotCortex`。
# 目的：带 WAL 回放的项目感知总大脑；super() 原逻辑逐字不动。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `super().__init__`、`super`、`clock`、`self.replay`、`self._snapshot._rebuild`、`self._snapshot.events`、`len`、`Anchor` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class SnapshotCortex(ProjectAwareCortex):
    """带 WAL 回放的项目感知总大脑；super() 原逻辑逐字不动。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、可变参数 `*args`、关键字参数 `snapshot_store`（CortexSnapshotStore）、关键字参数 `now_fn`，默认 `None`、关键字参数 `review_queue_guard`，默认 `None`、额外关键字参数 `**kwargs`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `super().__init__`、`super`、`clock`、`self.replay`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `replay`。
    # 目的：实现 `replay` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self._snapshot._rebuild`、`self._snapshot.events`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `broadcast`。
    # 目的：实现 `broadcast` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`task`（str）。
    # 输出：返回类型声明为 `Anchor`。
    # 副作用：函数体直接调用 `Anchor`、`_sha`、`float`、`self.now_fn`、`self._snapshot.append`、`asdict`、`super().broadcast`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def broadcast(self, task: str) -> Anchor:
        a = Anchor(task=task, digest=_sha(task), created_at=float(self.now_fn()))
        self._snapshot.append(kind=_KIND_ANCHOR, payload=asdict(a))
        return super().broadcast(task)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `propose_distill`。
    # 目的：实现 `propose_distill` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`anchor`、`env`、`content`、`mem_type`，默认 `'fact'`。
    # 输出：返回类型声明为 `DistillItem`。
    # 副作用：函数体直接调用 `DistillItem`、`self._snapshot.append`、`asdict`、`super().propose_distill`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def propose_distill(self, anchor, env, content, mem_type="fact") -> DistillItem:
        item = DistillItem(env=env, content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._snapshot.append(kind=_KIND_PENDING, payload=asdict(item))
        return super().propose_distill(anchor, env, content, mem_type)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `submit_project`。
    # 目的：提交任务、输出或变更请求
    # 输入：实例自身、`anchor`、`slug`、`content`、关键字参数 `mem_type`（str），默认 `PROJECT_KNOWLEDGE`。
    # 输出：返回类型声明为 `DistillItem`。
    # 副作用：函数体直接调用 `DistillItem`、`project_env`、`self._snapshot.append`、`asdict`、`super().submit_project`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def submit_project(self, anchor, slug, content,
                       *, mem_type: str = PROJECT_KNOWLEDGE) -> DistillItem:
        item = DistillItem(env=project_env(slug), content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._snapshot.append(kind=_KIND_PENDING, payload=asdict(item))
        return super().submit_project(anchor, slug, content, mem_type=mem_type)

    # ---------- 半 WAL：先 super() 判定，NEED_HUMAN 再落盘（诚实标注）----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `review`。
    # 目的：根据规则和证据生成审核结论
    # 输入：实例自身、`item`（DistillItem）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `len`、`super().review`、`super`、`rv.get`、`dict`、`self._snapshot.append`、`self._review_guard.enforce`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `super().status`、`super`、`self._snapshot.stats`、`dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def status(self) -> dict:
        st = super().status()
        st["snapshot_wal"] = self._snapshot.stats()
        st["last_replay"] = dict(self._last_replay)
        st["review_queue_guard"] = self._review_guard is not None
        return st
