"""项目向量库大脑接入总脑双循环 — 验收脚本（E1–E8）。

设计依据：02-design/项目向量库大脑接入总脑-架构设计.md §13 验收标准。
纪律：固定时钟 + 临时目录 + 依赖注入；零污染生产 data/knowledge-base 与 ~/.neuro-brain。
逐条打印 PASS/FAIL + 证据，末尾 X/Y PASS，失败退出码 1。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.hub_config import HubConfig, ENVIRONMENTS           # noqa: E402
from orchestrator.library_bridge import LocalFSBackend, _safe_name    # noqa: E402
from orchestrator.project_brain_registry import (                     # noqa: E402
    COMMIT_TARGETS, PROJECT_KNOWLEDGE, ProjectBrainPolicy,
    ProjectBrainRegistry, ProjectSpec, brain_kind, parse_project_env,
    project_env,
)
from orchestrator.project_cortex import ProjectAwareCortex            # noqa: E402

FIXED_NOW = 1_700_000_000.0
now_fn = lambda: FIXED_NOW                                            # noqa: E731

RESULT: list[tuple[str, bool, str]] = []
WORKSPACE = Path(tempfile.mkdtemp(prefix="pb-cortex-verify-"))

SLUG_A, SLUG_B = "proj-alpha", "proj-beta"
CONTENT_A = "量子纠缠编译器Alpha项目的缓存淘汰策略与一致性哈希实现"
# B 内容与 A 任务须在向量空间可分：本地 backend 用 64 维 hash 投影，
# 含“项目/的”等高频 bigram 会碰撞出假阳性；换用语义与向量均可分的种子内容。
CONTENT_B = "PostgreSQL 数据库连接池 pgbouncer 事务模式配置"
TASK_A = "量子纠缠编译器"


def check(name: str, ok: bool, evidence: str = "") -> None:
    RESULT.append((name, bool(ok), evidence))
    print(f"{'PASS' if ok else 'FAIL'} | {name}" + (f" | {evidence}" if evidence else ""))


def fresh(name: str) -> str:
    p = WORKSPACE / name
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def seed(root: str, slug: str, content: str, tag: str) -> None:
    """用本地 backend 真实写一个 .node.json 到项目扁平检索目录。"""
    backend = LocalFSBackend(root=root)
    r = backend.clip(f"https://seed.local/{tag}", parent_node_id=slug, content=content)
    assert r.ok, f"seed 失败: {r.error}"


def default_specs() -> dict[str, ProjectSpec]:
    return {
        SLUG_A: ProjectSpec(slug=SLUG_A, folder_node_id=SLUG_A, title="Alpha"),
        SLUG_B: ProjectSpec(slug=SLUG_B, folder_node_id=SLUG_B, title="Beta"),
    }


def make_registry(root: str, *, backend_factory=None,
                  specs=None) -> ProjectBrainRegistry:
    return ProjectBrainRegistry(
        specs or default_specs(), kb_root=root,
        backend_factory=backend_factory, now_fn=now_fn,
        policy=ProjectBrainPolicy(submit_target="global_curated", top_k=8,
                                  max_workers=4, relevance_judge_enabled=False,
                                  max_output_items=12, max_redistill=2),
    )


# ---------------- E1：1:1 建库幂等 ----------------
def e1() -> None:
    root = fresh("e1")
    reg = ProjectBrainRegistry.from_projects_yaml(
        PROJECT_ROOT / "config" / "projects.yaml",
        policy_path=PROJECT_ROOT / "config" / "project_cortex.yaml",
        kb_root=root, now_fn=now_fn,
    )
    slugs = reg.slugs()
    check("E1a 声明式加载 projects.yaml 单一事实源", len(slugs) >= 1,
          f"slugs={slugs}")

    b1 = reg.ensure_project_brain(slugs[0])
    dirs_before = sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_dir())
    b2 = reg.ensure_project_brain(slugs[0])
    dirs_after = sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_dir())
    check("E1b 重复 ensure 返回同一实例身份",
          b1 is b2 and b1.env == project_env(slugs[0]),
          f"same_obj={b1 is b2}, env={b1.env}")
    check("E1c 重复 ensure 不新增目录（init 幂等）", dirs_before == dirs_after,
          f"before={len(dirs_before)}, after={len(dirs_after)}")


# ---------------- E2：认领只认自己项目 + E7 签名兼容 ----------------
def e2_e7() -> None:
    root = fresh("e2")
    seed(root, SLUG_A, CONTENT_A, "a")
    seed(root, SLUG_B, CONTENT_B, "b")
    reg = make_registry(root)
    cx = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("e2_envs")),
                            registry=reg)
    anchor = cx.broadcast(TASK_A)

    pa = cx.present_project(anchor, SLUG_A, TASK_A)
    pb = cx.present_project(anchor, SLUG_B, TASK_A)
    check("E2a 目标项目命中即认领", len(pa) >= 1,
          f"hits={len(pa)}, env={pa[0].env if pa else None}")
    check("E2b 跨项目零认领（targets 硬隔离）", len(pb) == 0,
          f"hitsB={len(pb)}")
    check("E2c 认领内容仅来自目标 slug",
          bool(pa) and all(CONTENT_B not in c.content for c in pa),
          f"content=[{pa[0].content[:24] if pa else ''}...]")

    verified = cx.verify(anchor, pa + pb)
    check("E7a 现有 verify 全量验签通过", len(verified) == len(pa),
          f"presented={len(pa) + len(pb)}, verified={len(verified)}")
    tampered = [type(c)(c.env, c.content + "篡改", c.mem_type, c.sig) for c in pa]
    check("E7b 篡改 content 后签名被拒", len(cx.verify(anchor, tampered)) == 0,
          f"tampered_verified={len(cx.verify(anchor, tampered))}")


# ---------------- E3：提交目标 + 防污染 ----------------
def e3() -> None:
    root = fresh("e3")
    seed(root, SLUG_A, CONTENT_A, "a")
    seed(root, SLUG_B, CONTENT_B, "b")
    envs_root = fresh("e3_envs")
    reg = make_registry(root)

    judge = lambda c, m: "PASS"                                       # noqa: E731
    cx = ProjectAwareCortex(hub_cfg=HubConfig(db_root=envs_root),
                            judge=judge, registry=reg)

    # 先真实创建 5 个环境库文件并记录 mtime
    env_files = []
    for e in ENVIRONMENTS:
        cx._env_brain(e)
        fp = Path(cx.hub.db_path_for(e))
        if fp.exists():
            env_files.append(fp)
    mtimes = {f: f.stat().st_mtime_ns for f in env_files}

    anchor = cx.broadcast("提交任务")
    item = cx.submit_project(anchor, SLUG_A, "项目A新沉淀：向量召回一致性升级方案")
    rv = cx.review(item)
    check("E3a submit→review(PASS)", rv["decision"] == "PASS",
          f"decision={rv['decision']}, env={item.env}")

    b_flat = Path(root) / _safe_name(SLUG_B)
    b_snap = sorted(p.name for p in b_flat.glob("*.node.json"))

    commit = cx.commit_project(item)
    curated_dir = Path(root) / _safe_name("_全局精选")
    curated_nodes = sorted(curated_dir.glob("*.node.json"))
    check("E3b 默认落全局精选层（.node.json 存在）",
          commit["decision"] == "COMMIT" and len(curated_nodes) >= 1,
          f"target={commit.get('target')}, folder={commit.get('target_folder')}, "
          f"nodes={len(curated_nodes)}")
    curated_parent_ok = all(
        json.loads(p.read_text(encoding="utf-8")).get("parent_node_id") == "_全局精选"
        for p in curated_nodes)
    check("E3c 节点归属 _全局精选", curated_parent_ok,
          f"sample={[p.name for p in curated_nodes[:1]]}")

    # 防污染断言
    kb_db = list(Path(envs_root).glob("kb:*.db"))
    home_kb_db = list(Path.home().glob(".neuro-brain/envs/kb:*.db"))
    check("E3d 无 envs/kb:*.db 生成", not kb_db and not home_kb_db,
          f"temp={kb_db}, home={home_kb_db}")
    unchanged = all(f.exists() and f.stat().st_mtime_ns == mtimes[f] for f in env_files)
    check("E3e 5 环境库 mtime 未变", unchanged and len(env_files) >= 1,
          f"tracked={len(env_files)}")
    b_after = sorted(p.name for p in b_flat.glob("*.node.json"))
    check("E3f 其它项目目录未变", b_after == b_snap,
          f"before={b_snap}, after={b_after}")

    # target=self 落回本项目
    item2 = cx.submit_project(anchor, SLUG_A, "项目A自留沉淀：本地回灌策略")
    c_self = cx.commit_project(item2, target="self")
    a_flat = Path(root) / _safe_name(SLUG_A)
    self_nodes = [p for p in a_flat.glob("*.node.json")
                  if json.loads(p.read_text(encoding="utf-8")).get("source_url", "").startswith("project-kb://")]
    check("E3g target=self 落回本项目目录",
          c_self["decision"] == "COMMIT" and c_self["target"] == "self" and len(self_nodes) >= 1,
          f"folder={c_self.get('target_folder')}, kb_nodes={len(self_nodes)}")

    # 越界 target 被 REJECT
    item3 = cx.submit_project(anchor, SLUG_A, "越界提交测试内容")
    c_bad = cx.commit_project(item3, target="evil/target")
    check("E3h 越界 target 被 REJECT", c_bad["decision"] == "REJECT",
          f"reason={c_bad.get('reason')}")
    check("E3i 白名单恰为 {self, global_curated}",
          set(COMMIT_TARGETS) == {"self", "global_curated"},
          f"targets={COMMIT_TARGETS}")


# ---------------- E4：隔离命门断言 ----------------
def e4() -> None:
    root = fresh("e4")
    cx = ProjectAwareCortex(registry=make_registry(root))
    no_handle = not any(hasattr(cx, a) for a in ("backend", "manager", "_kb_handle"))
    check("E4a Cortex 无 KBM/backend 句柄属性", no_handle,
          f"attrs={[a for a in ('backend','manager','_kb_handle') if hasattr(cx,a)]}")
    st = cx.status()
    check("E4b status 两个隔离断言均为 False",
          st["holds_env_db_handle"] is False and st["holds_project_kb_handle"] is False,
          f"env={st['holds_env_db_handle']}, project={st['holds_project_kb_handle']}")


# ---------------- E5：旧行为零退化 ----------------
def e5() -> None:
    from orchestrator.brain_hub import Cortex
    # 现有方法未被 override（status 按设计 override 且 additive）
    core = ("broadcast", "present", "verify", "cycle_a",
            "propose_distill", "review", "commit", "cycle_b")
    overridden = [m for m in core if m in ProjectAwareCortex.__dict__]
    check("E5a 现有双循环核心方法未 override", not overridden,
          f"overridden={overridden}")

    base_keys = set(Cortex.__dict__)  # 占位，实际比较 status 键
    root = fresh("e5")
    reg = make_registry(root)
    cx = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("e5_envs")), registry=reg)
    base_status = Cortex.status(cx)          # 直接调父类实现
    new_status = cx.status()
    check("E5b super().status() 键原样保留",
          set(base_status).issubset(set(new_status)),
          f"missing={set(base_status) - set(new_status)}")
    check("E5c super().status() 值未被篡改",
          all(new_status[k] == v for k, v in base_status.items()),
          f"base={base_status}")

    # 现有 cycle_a/cycle_b 行为仍可运行
    old = Cortex(hub_cfg=HubConfig(db_root=fresh("e5_envs2")))
    a = old.broadcast("旧循环回归任务")
    st = old.cycle_a("旧循环回归任务")
    cb = old.cycle_b("旧循环回归B", [("chat", "团队决定采用 Redis 缓存", "fact")])
    check("E5d 现有 cycle_a/cycle_b 行为不变",
          isinstance(st.get("output"), list) and cb["pending"] == 1
          and cb["reviews"][0]["decision"] == "NEED_HUMAN",
          f"cycle_a keys={sorted(st)}, review={cb['reviews'][0]['decision']}")

    # 身份编解码确定性
    check("E5e 身份编解码确定",
          project_env("x") == "kb:x" and parse_project_env("kb:x") == "x"
          and parse_project_env("chat") is None and brain_kind("kb:x") == "project_kb"
          and brain_kind("chat") == "environment",
          f"env={project_env('x')}, kinds={brain_kind('kb:x')}/{brain_kind('chat')}")


# ---------------- E6：角色可观测 ----------------
def e6() -> None:
    root = fresh("e6")
    seed(root, SLUG_A, CONTENT_A, "a")
    reg = make_registry(root)
    cx = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("e6_envs")), registry=reg)
    st = cx.status()
    bk = st["brain_kinds"]
    check("E6a brain_kinds 含 environment(通用决策)",
          bk["environment"]["count"] == 5 and bk["environment"]["role"] == "通用决策",
          f"environment={bk['environment']}")
    check("E6b brain_kinds 含 project_kb(专业支撑)",
          bk["project_kb"]["count"] == 2 and bk["project_kb"]["role"] == "项目专业支撑",
          f"project_kb={bk['project_kb']}")

    res = cx.cycle_a_with_projects(TASK_A, envs=(), slugs=(SLUG_A,))
    kinds = {o["source_kind"] for o in res["output"]}
    check("E6c output 非空且每条带 source_kind",
          len(res["output"]) >= 1 and kinds <= {"environment", "project_kb"},
          f"output={len(res['output'])}, kinds={kinds}")


# ---------------- E8：无 LLM 降级 + 召回异常隔离 ----------------
class FaultyBackend(LocalFSBackend):
    def search(self, query: str, *, targets: list[str]) -> list[dict]:
        if targets and targets[0] == SLUG_B:
            raise RuntimeError("模拟项目B召回故障")
        return super().search(query, targets=targets)


def e8() -> None:
    root = fresh("e8")
    seed(root, SLUG_A, CONTENT_A, "a")
    reg = make_registry(root)
    # judge=None
    cx = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("e8_envs")),
                            judge=None, registry=reg)
    anchor = cx.broadcast("无LLM任务")
    item = cx.submit_project(anchor, SLUG_A, "无judge时的沉淀内容")
    rv = cx.review(item)
    check("E8a judge=None → NEED_HUMAN 不抛异常",
          rv["decision"] == "NEED_HUMAN", f"decision={rv['decision']}")

    res = cx.cycle_a_with_projects(TASK_A, envs=(), slugs=(SLUG_A,))
    methods = {c["claim_method"] for c in res["claims"]}
    check("E8b relevance 关 → claim_method=vector_only",
          methods == {"vector_only"}, f"methods={methods}")

    # 注入故障 backend：B 项目召回抛错 → errors 记录，A 仍正常
    regf = make_registry(root, backend_factory=lambda r: FaultyBackend(root=r))
    cxf = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("e8_envs2")), registry=regf)
    resf = cxf.cycle_a_with_projects(TASK_A, envs=(), slugs=(SLUG_A, SLUG_B))
    err_slugs = {e["slug"] for e in resf["errors"]}
    check("E8c 召回异常记入 errors 且其余项目正常",
          SLUG_B in err_slugs and len(resf["output"]) >= 1,
          f"errors={resf['errors']}, output={len(resf['output'])}")


def _prod_kb_snapshot() -> set[str]:
    """生产 KB 根相对路径快照（只列目录/文件相对路径，不读内容）。"""
    root = PROJECT_ROOT / "data" / "knowledge-base"
    if not root.exists():
        return set()
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def main() -> int:
    print("=== 项目向量库大脑接入总脑双循环 · E1-E8 验收 ===\n")
    prod_before = _prod_kb_snapshot()
    e1()
    e2_e7()
    e3()
    e4()
    e5()
    e6()
    e8()
    prod_after = _prod_kb_snapshot()
    check("E9 零污染生产 data/knowledge-base", prod_after == prod_before,
          f"before={len(prod_before)}, after={len(prod_after)}, "
          f"added={sorted(prod_after - prod_before)}")
    shutil.rmtree(WORKSPACE, ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULT if ok)
    total = len(RESULT)
    print(f"\n=== 验收结果：{passed}/{total} PASS ===")
    if passed != total:
        print("失败项：")
        for name, ok, ev in RESULT:
            if not ok:
                print(f"  - {name} | {ev}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
