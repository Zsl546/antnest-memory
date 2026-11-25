"""用户资料入库 · P3 独立对抗验证脚本（测试工程师，独立于编码者）。

不复用 demo/verify_user_ingest.py 的 24 条断言；针对设计 R1 §3/§5/§7 与实现代码
自行设计反例，专攻编码者用例覆盖不到的薄弱面：
  - Q3 非法 max_items（负数/字符串/0/超限）、600 条硬上限、items 优先级
  - Q1 dispatch 空参不崩、mcp_server.brain 未被重绑、工具清单
  - Q2 磁盘级落点（.node.json 实体 + source_url）、批次级聚合（多条成功+多条失败
    交错，验证计数不被后条覆盖）、promote 失败时 provenance.sync_status 如实标注、
    共享 OutputBridge.store 零待审写入
  - Q4 provenance 字段齐全、list_by_project、append-only 3 连击、rejected 不写
  - B 组：门控不被绕过（insert 计数探针）、超长单条不硬切、非字符串输入不崩
  - C 组：零污染含 .baseline.json、无 Key 降级、provenance 失败降级

纪律：tempfile + NEURO_DB_PATH/VAULT/LIBRARY 全部指向临时目录 + 固定时钟
FIXED_NOW + 注入 kb_factory；运行前后对生产 ~/.neuro-brain、data/knowledge-base、
demo/.baseline.json 做 sha256 快照，零漂移。绝不修改实现代码。

用法：.venv/bin/python demo/verify_user_ingest_adversarial.py
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import sys
import tempfile
import time
import types
from dataclasses import asdict

# ---- 零污染：在任何 orchestrator import 之前重定向生产默认路径 ----
_TMP_ROOT = tempfile.mkdtemp(prefix="neuro-ingest-adv-")
os.environ["NEURO_DB_PATH"] = os.path.join(_TMP_ROOT, "memory.db")
os.environ["NEURO_VAULT_PATH"] = os.path.join(_TMP_ROOT, "vault")
os.environ["NEURO_LIBRARY_ROOT"] = os.path.join(_TMP_ROOT, "kb")
for _k in ("NEURO_ENABLE_HINDSIGHT", "NEURO_ENABLE_LORE", "NEURO_ENABLE_MOS"):
    os.environ[_k] = "0"

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PROJECT_ROOT)

FIXED_NOW = 1_700_000_000.0
_EIGHT = {"fact", "decision", "preference", "skill",
          "entity", "temporal", "summary", "feedback"}
_HOME_NEURO = os.path.expanduser("~/.neuro-brain")
_PROD_KB = os.path.join(_PROJECT_ROOT, "data", "knowledge-base")
_BASELINE = os.path.join(_PROJECT_ROOT, "demo", ".baseline.json")
_FACT = "用户决定缓存层采用一致性哈希，TTL 设为 30 分钟。"
_PROJ = "api-microsaas-chrome"


def _snapshot(path: str) -> dict:
    out: dict = {}
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            out["__file__"] = hashlib.sha256(fh.read()).hexdigest()
        return out
    if not os.path.isdir(path):
        return out
    for root, _dirs, files in os.walk(path):
        for fname in files:
            p = os.path.join(root, fname)
            rel = os.path.relpath(p, path)
            try:
                with open(p, "rb") as fh:
                    out[rel] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                out[rel] = "READ_ERROR"
    return out


def req(cond, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


class Sandbox:
    def __init__(self, *, kb_factory=True):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=_TMP_ROOT)
        self.db = os.path.join(self.dir, "memory.db")
        self.kbroot = os.path.join(self.dir, "kb")
        from orchestrator.config import Config
        from orchestrator.brain import NeuroBrain
        from orchestrator.project_brain_registry import ProjectBrainRegistry
        from orchestrator.user_ingest import UserIngestService
        self.cfg = Config(db_path=self.db,
                          vault_path=os.path.join(self.dir, "vault"))
        self.brain = NeuroBrain(self.cfg)
        self.registry = ProjectBrainRegistry.from_projects_yaml(
            os.path.join(_PROJECT_ROOT, "config", "projects.yaml"),
            kb_root=self.kbroot, now_fn=lambda: FIXED_NOW)
        self.kb_factory = (lambda slug: self.registry.make_brain(slug)) if kb_factory else None
        self.svc = UserIngestService(self.brain, kb_factory=self.kb_factory,
                                     now_fn=lambda: FIXED_NOW)

    def ingest(self, **kw):
        return self.svc.ingest(**kw)

    def prov(self, mem_id):
        from orchestrator import ingest_provenance as ip
        return ip.list_by_mem_id(self.brain.store.conn, mem_id)

    def prov_count(self):
        return self.brain.store.conn.execute(
            "SELECT COUNT(*) FROM ingest_provenance").fetchone()[0]


_RESULTS: list = []
_BEFORE = {}
_BEFORE_KB = {}
_BEFORE_BASE = {}


def run(cid, desc, fn):
    try:
        ev = fn() or ""
        _RESULTS.append((cid, True, str(ev)))
        print(f"[PASS] {cid} {desc} :: {ev}")
    except Exception as e:  # noqa: BLE001
        msg = f"{type(e).__name__}: {e}"
        _RESULTS.append((cid, False, msg))
        print(f"[FAIL] {cid} {desc} :: {msg}")


def _all_node_jsons(kbroot):
    out = []
    for root, _dirs, files in os.walk(kbroot):
        for f in files:
            if f.endswith(".node.json"):
                p = os.path.join(root, f)
                with open(p, encoding="utf-8") as fh:
                    try:
                        out.append(json.load(fh))
                    except ValueError:
                        pass
    return out


# ==================== A 组：工具入口 / 批量上限 / 拆条 ====================

def a1_tools_and_no_rebind():
    from orchestrator import mcp_server
    names = [getattr(t, "name", None) or (t.get("name") if isinstance(t, dict) else None)
             for t in mcp_server.TOOLS]
    req(len(names) == 7, f"工具数={len(names)}!=7")
    req("neuro_ingest" in names, "缺 neuro_ingest")
    original = mcp_server.brain
    sb = Sandbox()
    mcp_server.brain = sb.brain
    mcp_server._kb_factory = sb.kb_factory
    try:
        raw = mcp_server.dispatch("neuro_ingest", {"items": [_FACT], "project": _PROJ})
    finally:
        mcp_server.brain, mcp_server._kb_factory = original, None
    req(mcp_server.brain is original, "dispatch 后 mcp_server.brain 被重绑")
    payload = json.loads(raw)
    req(payload.get("stored") == 1, f"dispatch stored={payload.get('stored')}")
    return f"TOOLS=7 brain未被重绑 dispatch stored=1"


def a2_empty_args_no_crash():
    from orchestrator import mcp_server
    sb = Sandbox()
    original = mcp_server.brain
    mcp_server.brain = sb.brain
    mcp_server._kb_factory = sb.kb_factory
    try:
        raw = mcp_server.dispatch("neuro_ingest", {})
    finally:
        mcp_server.brain, mcp_server._kb_factory = original, None
    p = json.loads(raw)
    req(p.get("ok") is False, f"空参 ok 应为 False，实际 {p.get('ok')}")
    req(any("至少其一" in e for e in p.get("errors", [])), f"缺错误提示 {p.get('errors')}")
    for k in ("project_sync", "summary", "review", "provenance"):
        req(isinstance(p.get(k), dict) and p[k], f"空参回执缺 {k} 段")
    return "空参返回 ok=False + 错误提示 + 回执齐全，不崩"


def a3_hard_cap_600():
    sb = Sandbox()
    items = [f"用户决定把第 {i} 号缓存节点纳入一致性哈希分片方案以提升命中率。"
             for i in range(600)]
    ack = sb.ingest(items=items, max_items=600, project=_PROJ)
    req(ack.total == 600, f"total={ack.total}")
    req(len(ack.stored_ids) + len(ack.duplicate_ids) + ack.rejected == 500,
        f"实处理条数!=500 stored={ack.stored} dup={ack.duplicate} rej={ack.rejected}")
    req(ack.truncated == 100, f"truncated={ack.truncated}!=100")
    return "max_items=600 被硬截断到500 truncated=100 如实计数"


def a4_default_cap_200():
    sb = Sandbox()
    items = [f"用户决定把第 {i} 号缓存节点纳入一致性哈希分片方案以提升命中率。"
             for i in range(600)]
    ack = sb.ingest(items=items, project=_PROJ)
    req(len(ack.stored_ids) + len(ack.duplicate_ids) + ack.rejected == 200,
        f"默认未截到200")
    req(ack.truncated == 400, f"truncated={ack.truncated}!=400")
    return "默认 max_items=200 生效 truncated=400"


def a5_illegal_max_items():
    sb = Sandbox()
    # 负数：cap 钳到 0，全部截断，不崩
    neg = sb.ingest(items=[_FACT], project=_PROJ, max_items=-5)
    req(neg.truncated == 1 and len(neg.stored_ids) == 0,
        f"负数行为异常 truncated={neg.truncated} stored={neg.stored}")
    # 非数字字符串：int() 抛错回退硬上限，不崩
    sb2 = Sandbox()
    bad = sb2.ingest(items=[_FACT], project=_PROJ, max_items="abc")
    req(bad.stored == 1, f"字符串 max_items 导致入库失败 stored={bad.stored}")
    # 数字字符串可解析
    sb3 = Sandbox()
    ok = sb3.ingest(items=[_FACT, "用户决定订单服务改用消息队列解耦以提升吞吐。"],
                    project=_PROJ, max_items="1")
    req(len(ok.stored_ids) + len(ok.duplicate_ids) == 1 and ok.truncated == 1,
        f"数字字符串解析异常")
    # 0
    sb4 = Sandbox()
    zero = sb4.ingest(items=[_FACT], project=_PROJ, max_items=0)
    req(zero.truncated == 1 and zero.stored == 0, "max_items=0 行为异常")
    return "负数钳0/字符串回退/数字字符串解析/0 全不崩"


def a6_items_precedence():
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], content="我偏好用 Vim 编辑所有的 Python 源代码文件。",
                    project=_PROJ)
    req(ack.total == 1, f"items 优先失败 total={ack.total}")
    req(any("一致性哈希" in (d.get("mem_type") or "") for d in []) or ack.stored == 1,
        "items 未生效")
    req(ack.details[0]["status"] == "stored", "items 那条未入库")
    return "items/content 同时给时 items 优先 total=1"


def a7_long_item_not_hard_cut():
    from orchestrator.user_ingest import split_conservative
    # 单条无句读的连续超长事实（不含 。；！？/. 等切句符），才可测"不硬切"。
    # 若用多句文档，按 D3 规则本就应切成多条，那是正确行为而非缺陷。
    long_text = "团队决定采用一致性哈希路由并设定三十分钟过期时间" * 400
    req(len(long_text) > 8000, f"测试数据不够长 {len(long_text)}")
    parts = split_conservative(long_text)
    req(len(parts) == 1, f"超长单条被硬切成 {len(parts)} 段")
    req(parts[0] == long_text.strip(), "超长单条内容被改动")
    return f"len={len(long_text)} 超长单条保留为1段不硬切"


def a8_paragraph_sentence_split():
    from orchestrator.user_ingest import split_conservative
    content = ("用户决定采用一致性哈希缓存方案；团队偏好使用 Redis 做会话存储。\n\n"
               "订单服务决定迁移到消息队列解耦；不要再用旧的明文传输协议。")
    parts = split_conservative(content)
    req(len(parts) == 4, f"分句数={len(parts)}!=4 :: {parts}")
    return f"空行分段+句读切分得到4条 :: {[p[:12] for p in parts]}"


def a9_nonstr_input_no_crash():
    sb = Sandbox()
    ack = sb.ingest(items=[123, None, _FACT], project=_PROJ)
    req(ack.stored >= 1, "有效项未入库")
    req(len(ack.errors) >= 2, f"非字符串项未记错误 {ack.errors}")
    return f"非字符串项记 errors 不崩 errors={len(ack.errors)} stored={ack.stored}"


def a10_shared_state_isolation():
    """同一 service 实例连续两次调用，回执计数/id 不得跨调用累加（共享可变状态探针）。"""
    sb = Sandbox()
    r1 = sb.ingest(items=[_FACT], project=_PROJ)
    r2 = sb.ingest(items=["用户决定订单服务改用消息队列解耦以提升吞吐。"],
                   project=_PROJ)
    req(r1.stored == 1 and r2.stored == 1, f"计数跨调用污染 r1={r1.stored} r2={r2.stored}")
    req(len(r2.stored_ids) == 1 and len(r2.project_sync["node_ids"]) == 1,
        f"id/node_ids 跨调用累加 {r2.stored_ids} {r2.project_sync['node_ids']}")
    req(len(r2.details) == 1, f"details 跨调用累加 {len(r2.details)}")
    return "同实例两次调用计数/id/details 完全隔离"


# ==================== B 组：磁盘落点 / 批次聚合 / 免审 ====================

def b1_disk_level_landing():
    sb = Sandbox()
    before = _all_node_jsons(sb.kbroot)
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    after = _all_node_jsons(sb.kbroot)
    req(len(after) > len(before), f"磁盘 .node.json 未新增 {len(before)}->{len(after)}")
    nid = ack.project_sync["node_ids"][0]
    node = next((n for n in after if n.get("node_id") == nid), None)
    req(node is not None, "回执 node_id 在磁盘找不到")
    url = str(node.get("source_url", ""))
    req(url.startswith("user://ingest/"), f"source_url 非 user:// {url}")
    req("output-" not in url, f"伪装成 codex 输出 {url}")
    req(f"/{_PROJ}/" in url, f"source_url 未含项目 slug {url}")
    return f"磁盘新增.node.json node={nid} url={url}"


def b2_no_pending_in_shared_store():
    from orchestrator import mcp_server
    # 注入一个带真实 dict store 的假 OutputBridge，dispatch 后确认待审队列零写入
    class _FakeOB:
        def __init__(self, *a, **k):
            self.store = {}
        def submit(self, *a, **k):
            raise AssertionError("neuro_ingest 不应调用 OutputBridge.submit")
        def get_guidance(self, *a, **k):
            raise AssertionError("不应调用 get_guidance")
    guard = types.ModuleType("orchestrator.output_bridge")
    guard.OutputBridge = _FakeOB
    guard.OutputSubmission = object
    old_ob = sys.modules.get("orchestrator.output_bridge")
    sb = Sandbox()
    fb = _FakeOB()
    sys.modules["orchestrator.output_bridge"] = guard
    old_bridge = mcp_server.bridge
    old_brain = mcp_server.brain
    mcp_server.bridge = fb
    mcp_server.brain = sb.brain
    mcp_server._kb_factory = sb.kb_factory
    try:
        raw = mcp_server.dispatch("neuro_ingest", {"items": [_FACT], "project": _PROJ})
    finally:
        mcp_server.bridge, mcp_server.brain = old_bridge, old_brain
        mcp_server._kb_factory = None
        if old_ob is not None:
            sys.modules["orchestrator.output_bridge"] = old_ob
        else:
            sys.modules.pop("orchestrator.output_bridge", None)
    p = json.loads(raw)
    req(len(fb.store) == 0, f"待审队列被写入 {fb.store}")
    rev = p["review"]
    req(rev["decision"] == "ACCEPTED_DIRECT" and rev["reviewer"] == "user_authoritative",
        f"review 标注错 {rev}")
    req(rev["pending_id"] is None and rev["pending_count"] == 0, f"待审计数错 {rev}")
    return "共享 OutputBridge.store 零待审写入 review=ACCEPTED_DIRECT"


def b3_batch_aggregate_mixed():
    """关键反例：多条成功 + 多条失败交错，验证批次级计数累加不被后条覆盖。"""
    from orchestrator.user_ingest import UserIngestService
    sb = Sandbox(kb_factory=False)
    state = {"seq": 0, "last": ""}

    class _Clip:
        def __init__(self, ok, node_id="", error=None):
            self.ok, self.node_id, self.error = ok, node_id, error

    class _Mgr:
        def distill(self, node_id, *, now=None, force=False):
            if "摘要坏" in state["last"]:
                raise RuntimeError("注入 distill 失败")
            return {"ok": True, "summary_node_id": "sum-" + node_id,
                    "method": "extractive", "skipped": False}

    class _Spec:
        folder_node_id = _PROJ

    class _PBrain:
        def __init__(self):
            self.spec, self.manager = _Spec(), _Mgr()
        def promote(self, content, *, target_folder, source_url=None):
            state["last"] = content
            state["seq"] += 1
            if "坏项目" in content:
                return _Clip(False, error="注入 promote 失败")
            return _Clip(True, node_id=f"n-{state['seq']:03d}")

    svc = UserIngestService(sb.brain, kb_factory=lambda slug: _PBrain(),
                            now_fn=lambda: FIXED_NOW)
    items = [
        "好消息：团队决定缓存层采用一致性哈希方案以提升整体命中率。",   # 0 stored/done
        "好消息：订单服务决定迁移到消息队列解耦以提升系统吞吐。",       # 1 stored/done
        "摘要坏：这条摘要提炼故意失败，但项目库落库成功并记录节点。",   # 2 stored/failed-summary
        "test",                                                        # 3 rejected
        "坏项目：这条项目库落库故意失败，用于验证计数累加不丢失。",     # 4 promote failed (末条)
    ]
    ack = svc.ingest(items=items, project=_PROJ)
    ps, sm = ack.project_sync, ack.summary
    req(ack.stored == 4 and ack.rejected == 1,
        f"用户向计数错 stored={ack.stored} rej={ack.rejected}")
    req(ps["stored"] == 3, f"project_sync.stored 被后条覆盖={ps['stored']}!=3")
    req(ps["failed"] == 1, f"project_sync.failed={ps['failed']}!=1")
    req(ps["skipped"] == 1, f"project_sync.skipped={ps['skipped']}!=1")
    req(len(ps["node_ids"]) == 3, f"node_ids 数={len(ps['node_ids'])}!=3")
    req(sm["done"] == 2, f"summary.done 被后条覆盖={sm['done']}!=2")
    req(sm["failed"] == 1, f"summary.failed={sm['failed']}!=1")
    req(sm["skipped"] == 2, f"summary.skipped={sm['skipped']}!=2")
    req(ack.provenance["rows_written"] == 4 and ack.provenance["skipped"] == 1,
        f"provenance 计数错 {ack.provenance}")
    req(ack.ok is False, "摘要失败时 ok 不应为真")
    req(len(ack.details) == 5, f"details 数={len(ack.details)}!=5")
    d = ack.details
    req([x["project_sync_status"] for x in d] ==
        ["stored", "stored", "stored", "skipped", "failed"],
        f"逐条 p_status 错 {[x['project_sync_status'] for x in d]}")
    req([x["summary_status"] for x in d] ==
        ["done", "done", "failed", "skipped", "skipped"],
        f"逐条 s_status 错 {[x['summary_status'] for x in d]}")
    return ("批次级聚合成功：stored=3/failed=1/skipped=1 且 summary done=2/failed=1，"
            "末条为失败仍未覆盖前序计数")


def b4_promote_fail_provenance_truth():
    """promote 失败时 provenance.sync_status 必须如实记 failed，kb_node_id=None。"""
    from orchestrator.user_ingest import UserIngestService
    sb = Sandbox(kb_factory=False)

    class _Clip:
        ok, node_id, error = False, "", "注入落库失败"

    class _Spec:
        folder_node_id = _PROJ

    class _PBrain:
        spec = _Spec()
        def promote(self, content, *, target_folder, source_url=None):
            return _Clip()

    svc = UserIngestService(sb.brain, kb_factory=lambda slug: _PBrain(),
                            now_fn=lambda: FIXED_NOW)
    ack = svc.ingest(items=[_FACT], project=_PROJ)
    req(ack.project_sync["status"] == "failed", f"ps.status={ack.project_sync['status']}")
    rows = sb.prov(ack.stored_ids[0])
    req(len(rows) == 1 and rows[0]["sync_status"] == "failed",
        f"provenance 未如实记 failed {rows}")
    req(rows[0]["kb_node_id"] is None, f"落地失败却记了 node_id {rows[0]['kb_node_id']}")
    return f"promote失败→sync_status=failed kb_node_id=None 不伪装成功"


def b5_gate_not_bypassed():
    """[R2 测试资产同步] 插入计数探针：噪音必须在 gate 阶段短路，绝不触达 DB 插入。
    R2·V3 后 brain.remember 的原子插入走 store.insert_if_absent（原 store.insert 保留兼容但
    不再在主链调用）；故探针同步 spy 实际调用路径 insert_if_absent，断言强度不变：
    2 条噪音零插入调用、1 条有效恰好 1 次——门控未被绕过。"""
    sb = Sandbox()
    calls = {"n": 0}
    real_insert = sb.brain.store.insert
    real_iia = sb.brain.store.insert_if_absent
    def spy(*a, **kw):
        calls["n"] += 1
        return real_insert(*a, **kw)
    def spy_iia(*a, **kw):
        calls["n"] += 1
        return real_iia(*a, **kw)
    sb.brain.store.insert = spy
    sb.brain.store.insert_if_absent = spy_iia
    ack = sb.ingest(items=["test", "嗯嗯嗯", _FACT], project=_PROJ)
    req(ack.rejected == 2 and ack.stored == 1,
        f"门控结果错 rej={ack.rejected} stored={ack.stored}")
    req(calls["n"] == 1, f"insert_if_absent 被调用 {calls['n']} 次（应仅有效项1次）——疑似绕过门控")
    return "2条噪音零插入调用，1条有效恰好1次——未绕过 QualityGate"


def b6_project_idempotent_disk():
    """同内容两次 ingest：node_id 幂等且磁盘 .node.json 实体文件数不增。"""
    sb = Sandbox()
    a = sb.ingest(items=[_FACT], project=_PROJ)
    n1 = a.project_sync["node_ids"][0]
    files1 = sum(len(f) for _, _, f in os.walk(sb.kbroot)
                 if f and all(x.endswith(".node.json") for x in f))
    b = sb.ingest(items=[_FACT], project=_PROJ)
    req(b.duplicate == 1 and b.stored == 0, f"二批去重错 dup={b.duplicate} stored={b.stored}")
    req(b.project_sync["node_ids"] == [n1], f"node_id 不幂等 {a.project_sync['node_ids']} vs {b.project_sync['node_ids']}")
    files2 = sum(len(f) for _, _, f in os.walk(sb.kbroot)
                 if f and all(x.endswith(".node.json") for x in f))
    req(files2 == files1, f"项目库 .node.json 文件数增长 {files1}->{files2}")
    return f"duplicate=1 node_id幂等={n1} 磁盘节点文件数={files1}未增"


def b7_default_project_soft_degrade():
    """缺省 project：通用库照写、project_sync=deferred、summary=skipped、明确提示、不硬失败。"""
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT])
    req(ack.stored == 1, "缺省 project 时通用库未写")
    req(ack.project_sync["status"] == "deferred", f"ps={ack.project_sync['status']}")
    req(ack.summary["status"] == "skipped", f"summary={ack.summary['status']}")
    blob = " ".join(ack.errors) + " " + ack.note
    req("请传 project" in blob, f"缺明确提示 {blob}")
    req(ack.ok is True, "软降级不应判整体失败")
    # 缺省 project 不得在磁盘生成任何项目节点
    req(len(_all_node_jsons(sb.kbroot)) == 0, "缺省 project 却落了项目节点")
    return "通用库stored=1 ps=deferred summary=skipped 有提示 ok=True 磁盘零项目节点"


def b8_near_duplicate_inbatch():
    """批内近似重复（改1-2字，精确哈希不同）：Jaccard 后备命中 duplicate。"""
    sb = Sandbox()
    ack = sb.ingest(items=[
        "团队决定采用一致性哈希算法来做分布式缓存的分片路由方案",
        "团队决定采用一致性哈希算法来做分布式缓存的分片处理方案",
    ])
    req(ack.stored == 1 and ack.duplicate == 1,
        f"近似重复未合并 stored={ack.stored} dup={ack.duplicate}")
    req(sb.brain.store.stats()["total"] == 1, "库内非1行")
    return "批内 Jaccard>=0.6 命中 duplicate 库内1行"


def b9_classify_and_layers():
    """自动分类 + 显式指定正确；layers 符合 route_map（零 Key 下非 lore_kb 层为空是既有正确行为）。"""
    sb = Sandbox()
    auto = sb.ingest(items=[
        "我们决定采用一致性哈希作为缓存路由方案。",
        "我偏好用 VS Code 编辑 Python 代码。",
        "不要再用之前那套过时的缓存方案了。",
    ])
    got = [d["mem_type"] for d in auto.details]
    req(got == ["decision", "preference", "feedback"], f"自动分类错 {got}")
    route_map = sb.cfg.router.route_map
    enabled = sb.brain.router.enabled
    for d in auto.details:
        expected = [l for l in route_map.get(d["mem_type"], ["hindsight"])
                    if enabled.get(l, False)]
        req(d["layers"] == expected,
            f"{d['mem_type']} layers={d['layers']} != route_map预期 {expected}")
    # decision → lore_kb 恒启，故非空（设计 A1『layers 非空』即针对此类）
    req(bool(auto.details[0]["layers"]), "decision 的 layers 应含 lore_kb 非空")
    sb2 = Sandbox()
    fixed = sb2.ingest(items=[
        "缓存集群当前有十二个节点对外提供服务。",
        "订单服务完成数据库读写分离改造工作。",
    ], mem_type="fact")
    req(all(d["mem_type"] == "fact" for d in fixed.details), "显式类型未生效")
    return (f"自动分类={got} decision.layers={auto.details[0]['layers']}非空; "
            f"其余零Key下按route_map为空(正确); 显式fact两条生效")


def b10_single_item_exception():
    """单条 remember 抛异常：其余继续、记 errors、不抛到 dispatch(MCP) 层。"""
    from orchestrator import mcp_server
    sb = Sandbox()
    original = sb.brain.remember
    calls = {"n": 0}
    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("注入第2条失败")
        return original(*a, **kw)
    sb.brain.remember = flaky
    mcp_orig = mcp_server.brain
    mcp_server.brain = sb.brain
    mcp_server._kb_factory = sb.kb_factory
    try:
        raw = mcp_server.dispatch("neuro_ingest", {"items": [
            "缓存集群部署了十二个节点用于分担读取压力。",
            "订单服务完成了数据库读写分离的改造工作。",
            "搜索引擎的索引更新频率提升到了每分钟一次。",
        ], "project": _PROJ})
    finally:
        mcp_server.brain, mcp_server._kb_factory = mcp_orig, None
    p = json.loads(raw)
    req(p["stored"] == 2, f"其余未继续 stored={p['stored']}")
    req(any("[1]" in e for e in p["errors"]), f"errors 缺索引 {p['errors']}")
    return "单条异常其余2条入库 errors含[1] dispatch未抛异常"


def b11_custom_source_propagates():
    """自定义 source 参数须贯穿 provenance.source 与 user:// source_url。"""
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], project=_PROJ, source="human-reviewer")
    req(ack.source == "human-reviewer", f"ack.source={ack.source}")
    rows = sb.prov(ack.stored_ids[0])
    req(rows[0]["source"] == "human-reviewer", f"provenance.source={rows[0]['source']}")
    node = next(n for n in _all_node_jsons(sb.kbroot)
                if n.get("node_id") == ack.project_sync["node_ids"][0])
    req("/human-reviewer/" in str(node["source_url"]),
        f"source_url 未含自定义 source {node['source_url']}")
    req(str(node["source_url"]).startswith("user://ingest/"), "非 user:// 前缀")
    return f"source=human-reviewer 贯穿 ack/provenance/source_url={node['source_url']}"


# ==================== C 组：provenance / 零污染 / 降级 ====================

def c1_provenance_fields_complete():
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    rows = sb.prov(ack.stored_ids[0])
    req(len(rows) == 1, f"行数={len(rows)}")
    r = rows[0]
    need = {"id", "mem_id", "source", "project", "kb_node_id", "sync_status", "at"}
    req(need.issubset(r.keys()), f"字段缺失 {need - set(r.keys())}")
    req(r["mem_id"] == ack.stored_ids[0] and r["source"] == "user", f"关键字段错 {r}")
    req(r["project"] == _PROJ and r["at"] == FIXED_NOW, f"project/at 错 {r}")
    req(r["kb_node_id"] == ack.project_sync["node_ids"][0], "kb_node_id 未记落点")
    cols = [x[1] for x in sb.brain.store.conn.execute(
        "PRAGMA table_info(ingest_provenance)").fetchall()]
    req(need - {"id"} <= set(cols), f"DDL 列缺失 {cols}")
    return f"7字段齐全 DDL={cols}"


def c2_list_by_project():
    from orchestrator import ingest_provenance as ip
    sb = Sandbox()
    ip.create_tables(sb.brain.store.conn)
    sb.ingest(items=[_FACT], project=_PROJ)
    sb.ingest(items=["用户决定订单服务改用消息队列解耦以提升吞吐。"],
              project="another-project")
    rows = ip.list_by_project(sb.brain.store.conn, _PROJ)
    req(len(rows) == 1 and rows[0]["project"] == _PROJ, f"list_by_project 错 {rows}")
    other = ip.list_by_project(sb.brain.store.conn, "another-project")
    req(len(other) == 1, f"跨项目查询错 {other}")
    return f"list_by_project: {_PROJ}=1行 another=1行 只读可用"


def c3_append_only_triple():
    sb = Sandbox()
    sb.ingest(items=[_FACT])
    a = sb.ingest(items=[_FACT])
    b = sb.ingest(items=[_FACT])
    req(a.duplicate == 1 and b.duplicate == 1, "后两批未判 duplicate")
    mid = sb.prov_count() and sb.brain.store.all_fingerprints()[0][0]
    rows = sb.prov(mid)
    req(len(rows) == 3, f"append-only 应有3行实际{len(rows)}")
    req(all(r["mem_id"] == mid for r in rows), "未全部记在原 id")
    ids = [r["id"] for r in rows]
    req(ids == sorted(ids), f"非追加顺序 {ids}")
    return f"3次命中→3条溯源 append-only 同记原id={mid}"


def c4_rejected_no_write():
    sb = Sandbox()
    from orchestrator import ingest_provenance as ip
    ip.create_tables(sb.brain.store.conn)
    before = sb.prov_count()
    ack = sb.ingest(items=["test", "嗯嗯", "https://example.com/abcdefgh"], project=_PROJ)
    after = sb.prov_count()
    req(ack.rejected == 3, f"rejected={ack.rejected}")
    req(after == before, f"rejected 却写了溯源 {before}->{after}")
    req(ack.provenance["skipped"] == 3, f"skipped={ack.provenance['skipped']}")
    return "3条噪音全 rejected 溯源表零增长 skipped=3"


def c5_no_signature_change():
    from orchestrator.brain import NeuroBrain
    from orchestrator import store
    from orchestrator import ingest_provenance as ip
    params = inspect.signature(NeuroBrain.remember).parameters
    req("meta" not in params, "remember 被加了 meta 参数")
    req("ingest_provenance" not in store.SCHEMA, "store.SCHEMA 被并入新表")
    req("CREATE TABLE IF NOT EXISTS memories" in store.SCHEMA, "memories DDL 丢失")
    sb = Sandbox()
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    row = sb.brain.store.get(ack.stored_ids[0])
    req(row["meta"] == "{}", f"既有 meta 被污染 {row['meta']}")
    req(callable(ip.write) and callable(ip.list_by_project), "溯源函数不可用")
    return "remember签名/store.SCHEMA/既有meta 全部未变"


def c6_provenance_failure_degrade():
    from orchestrator.user_ingest import UserIngestService
    sb = Sandbox()

    class _FailProv:
        def create_tables(self, conn):
            pass
        def write(self, conn, **kw):
            raise RuntimeError("注入溯源写失败")
    svc = UserIngestService(sb.brain, kb_factory=sb.kb_factory,
                            provenance_store=_FailProv(), now_fn=lambda: FIXED_NOW)
    ack = svc.ingest(items=[_FACT, "用户决定订单服务改用消息队列解耦以提升吞吐。"],
                     project=_PROJ)
    req(ack.stored == 2, f"主写入被破坏 stored={ack.stored}")
    req(ack.provenance["failed"] == 2 and ack.provenance["status"] == "partial",
        f"溯源降级标注错 {ack.provenance}")
    req(ack.ok is False, "溯源全失败时 ok 不应为真")
    req(sum("provenance 写入失败" in e for e in ack.errors) == 2, "errors 缺溯源失败")
    return "主写入保留2条 provenance.failed=2/partial ok=False 不抛异常"


def c7_zero_pollution():
    after = _snapshot(_HOME_NEURO)
    after_kb = _snapshot(_PROD_KB)
    after_base = _snapshot(_BASELINE)
    req(_BEFORE == after, f"生产 ~/.neuro-brain 漂移 {set(_BEFORE)^set(after)}")
    req(_BEFORE_KB == after_kb, f"生产 data/knowledge-base 漂移")
    req(_BEFORE_BASE == after_base, "demo/.baseline.json 被改动")
    tmp_files = sum(len(f) for _, _, f in os.walk(_TMP_ROOT))
    req(tmp_files > 0, "临时目录无写入")
    return f"三处生产快照零漂移 临时目录文件数={tmp_files}（含 .baseline.json）"


def c8_degraded_mode():
    sb = Sandbox()
    req(sb.cfg.degraded() is True, "非降级模式")
    ack = sb.ingest(items=[_FACT], project=_PROJ)
    req(ack.stored == 1 and ack.degraded is True, f"降级入库失败 {ack.stored}/{ack.degraded}")
    req(all("整体异常" not in e for e in ack.errors), f"降级却报整体异常 {ack.errors}")
    return "零Key降级 stored=1 degraded=True 项目库照落 无异常"


# ============================== 主流程 ==============================

def main() -> int:
    global _BEFORE, _BEFORE_KB, _BEFORE_BASE
    _BEFORE = _snapshot(_HOME_NEURO)
    _BEFORE_KB = _snapshot(_PROD_KB)
    _BEFORE_BASE = _snapshot(_BASELINE)

    orig = time.time
    time.time = lambda: FIXED_NOW
    try:
        cases = [
            ("A1", "工具清单+brain未重绑", a1_tools_and_no_rebind),
            ("A2", "空参返回error不崩", a2_empty_args_no_crash),
            ("A3", "600条硬上限500", a3_hard_cap_600),
            ("A4", "默认上限200", a4_default_cap_200),
            ("A5", "非法max_items", a5_illegal_max_items),
            ("A6", "items优先级", a6_items_precedence),
            ("A7", "超长单条不硬切", a7_long_item_not_hard_cut),
            ("A8", "段落分句拆分", a8_paragraph_sentence_split),
            ("A9", "非字符串输入不崩", a9_nonstr_input_no_crash),
            ("A10", "共享状态隔离", a10_shared_state_isolation),
            ("B1", "磁盘级落点+source_url", b1_disk_level_landing),
            ("B2", "共享store零待审", b2_no_pending_in_shared_store),
            ("B3", "批次级聚合正反交错", b3_batch_aggregate_mixed),
            ("B4", "promote失败溯源如实", b4_promote_fail_provenance_truth),
            ("B5", "门控不被绕过", b5_gate_not_bypassed),
            ("B6", "项目库幂等(磁盘)", b6_project_idempotent_disk),
            ("B7", "缺省project软降级", b7_default_project_soft_degrade),
            ("B8", "批内近似重复", b8_near_duplicate_inbatch),
            ("B9", "分类分层", b9_classify_and_layers),
            ("B10", "单条异常其余继续", b10_single_item_exception),
            ("B11", "自定义source贯穿", b11_custom_source_propagates),
            ("C1", "溯源7字段齐全", c1_provenance_fields_complete),
            ("C2", "list_by_project", c2_list_by_project),
            ("C3", "append-only三连击", c3_append_only_triple),
            ("C4", "rejected零写溯源", c4_rejected_no_write),
            ("C5", "既有签名行为未变", c5_no_signature_change),
            ("C6", "溯源失败降级", c6_provenance_failure_degrade),
            ("C7", "零污染含baseline", c7_zero_pollution),
            ("C8", "零Key降级", c8_degraded_mode),
        ]
        print("=" * 76)
        print("用户资料入库 · P3 独立对抗验证（测试工程师，独立于编码者）")
        print("=" * 76)
        for cid, desc, fn in cases:
            run(cid, desc, fn)
    finally:
        time.time = orig

    _AFT = _snapshot(_HOME_NEURO)
    _AFT_KB = _snapshot(_PROD_KB)
    _AFT_BASE = _snapshot(_BASELINE)
    print("=" * 76)
    try:
        req(_BEFORE == _AFT and _BEFORE_KB == _AFT_KB and _BEFORE_BASE == _AFT_BASE,
            "终局生产快照漂移")
        print("[PASS] C7b 终局生产目录复核 :: 三处零漂移")
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] C7b 终局生产目录复核 :: {e}")
        _RESULTS.append(("C7b", False, str(e)))

    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    total = len(_RESULTS)
    print("=" * 76)
    print(f"==== {passed}/{total} PASS ====")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
