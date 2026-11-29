"""项目向量库大脑接入总脑双循环 — 独立对抗验证脚本（P3，独立于编码者自检）。

纪律：
  - 固定时钟 + 临时 root + 全量依赖注入（backend_factory / manager_factory / now_fn /
    HubConfig.db_root），零污染生产 data/knowledge-base 与 ~/.neuro-brain。
  - 不照抄编码者 verify_project_cortex.py：输入构造、断言角度、边界/非法/依赖失效
    维度全部独立设计；重点覆盖设计反例 R1-R5 与编码者 4 项遗留。
  - 向量假阳性做成【可判定用例】：明确区分「跨项目串味（E2，硬 FAIL 判定）」与
    「项目内假阳性（R4，本地 backend 降级边界，判 claim_method 诚实标注）」。
  - 每条 PASS/FAIL + 真实证据；GAP 为能力缺口标注（不计入 PASS/FAIL）；
    末尾 X/Y PASS；任一 FAIL → 退出码 1。
  - 只测不改：本脚本绝不修改任何产品代码。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：项目向量库大脑接入总脑双循环 — 独立对抗验证脚本（P3，独立于编码者自检）。 纪律： - 固定时钟 + 临时 root + 全量依赖注入（backend_factory / manager_factory / now_fn / HubConfig.db_root），零污染生产 data/knowledge-base 与 ~/.neuro-brain。 - 不照抄编码者 verify_project_cortex.py：输入构造、断言角度、边界/非法/依赖失效 维度全部独立设
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 19 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator.brain_hub import Cortex, DistillItem, Presented            # noqa: E402
from orchestrator.hub_config import ENVIRONMENTS, HubConfig                  # noqa: E402
from orchestrator.library_bridge import LocalFSBackend, _safe_name           # noqa: E402
from orchestrator.project_brain_registry import (                            # noqa: E402
    COMMIT_TARGETS, PROJECT_KNOWLEDGE, ClaimResult, ProjectBrainPolicy,
    ProjectBrainRegistry, ProjectSpec, brain_kind, parse_project_env,
    project_env,
)
from orchestrator.project_cortex import ProjectAwareCortex                   # noqa: E402

FIXED_NOW = 1_700_000_000.0
now_fn = lambda: FIXED_NOW                                                   # noqa: E731
DEFAULT_POLICY = ProjectBrainPolicy(submit_target="global_curated", top_k=8,
                                    max_workers=4, relevance_judge_enabled=False,
                                    max_output_items=12, max_redistill=2)

SLUG_A, SLUG_B = "adv-alpha", "adv-beta"

# 语义可分种子（对照组，确保主路径真能命中）
CONTENT_A = "量子纠缠编译器的缓存淘汰策略与一致性哈希实现，采用LRU与布隆过滤器组合方案"
CONTENT_B = "PostgreSQL 数据库连接池 pgbouncer 事务模式配置与连接复用参数调优"

# 跨项目诱饵：与 A 任务高度相关 + 与 A 内容共享中文高频 bigram（项目/的/实现/方案）
# 放进 B 目录；若 A 能认领它 = 真实跨项目串味 = E2 FAIL（结构上不应发生）
LURE_FOR_A_IN_B = ("项目阿尔法的量子纠缠编译器缓存淘汰策略与一致性哈希实现方案，"
                   "这是放在B项目库里的高相关诱饵，绝不应被A任务认领")

# 项目内噪声：语义无关但共享高频 bigram（项目/实现），放进 A 目录，量化假阳性
NOISE_IN_A = ("我们项目组本阶段的工作安排与会议记录，需要大家准时参加，"
              "谢谢大家的配合与实现落地")
TASK_A_BIGRAM = "项目阿尔法的一致性哈希缓存淘汰策略实现与优化"

RESULT: list[tuple[str, bool, str]] = []
GAPS: list[str] = []
WORKSPACE = Path(tempfile.mkdtemp(prefix="pb-cortex-adversarial-"))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`ok`（bool）、`evidence`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `RESULT.append`、`bool`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, ok: bool, evidence: str = "") -> None:
    RESULT.append((name, bool(ok), evidence))
    print(f"{'PASS' if ok else 'FAIL'} | {name}" + (f" | {evidence}" if evidence else ""))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `gap`。
# 目的：实现 `gap` 对应的单一职责，供模块内或外部调用
# 输入：`name`（str）、`evidence`（str）。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `GAPS.append`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def gap(name: str, evidence: str) -> None:
    GAPS.append(name)
    print(f"[GAP] | {name} | {evidence}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `fresh`。
# 目的：实现 `fresh` 对应的单一职责，供模块内或外部调用
# 输入：`name`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `p.mkdir`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def fresh(name: str) -> str:
    p = WORKSPACE / name
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `seed`。
# 目的：实现 `seed` 对应的单一职责，供模块内或外部调用
# 输入：`root`（str）、`slug`（str）、`content`（str）、`tag`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `LocalFSBackend`、`be.clip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def seed(root: str, slug: str, content: str, tag: str) -> str:
    be = LocalFSBackend(root=root)
    r = be.clip(f"https://seed.local/{tag}", parent_node_id=slug, content=content)
    assert r.ok, f"seed 失败: {r.error}"
    return r.node_id


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `default_specs`。
# 目的：实现 `default_specs` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict[str, ProjectSpec]`。
# 副作用：函数体直接调用 `ProjectSpec`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def default_specs() -> dict[str, ProjectSpec]:
    return {
        SLUG_A: ProjectSpec(slug=SLUG_A, folder_node_id=SLUG_A, title="Alpha"),
        SLUG_B: ProjectSpec(slug=SLUG_B, folder_node_id=SLUG_B, title="Beta"),
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_registry`。
# 目的：构造测试夹具、临时对象或可复用实例
# 输入：`root`（str）、关键字参数 `backend_factory`，默认 `None`、关键字参数 `specs`，默认 `None`、关键字参数 `policy`，默认 `None`。
# 输出：返回类型声明为 `ProjectBrainRegistry`。
# 副作用：函数体直接调用 `ProjectBrainRegistry`、`default_specs`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_registry(root: str, *, backend_factory=None, specs=None,
                  policy=None) -> ProjectBrainRegistry:
    return ProjectBrainRegistry(
        specs if specs is not None else default_specs(), kb_root=root,
        backend_factory=backend_factory, now_fn=now_fn,
        policy=policy or DEFAULT_POLICY,
    )


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_cx`。
# 目的：构造测试夹具、临时对象或可复用实例
# 输入：`root`（str）、关键字参数 `judge`，默认 `None`、关键字参数 `backend_factory`，默认 `None`、关键字参数 `specs`，默认 `None`、关键字参数 `relevance_judge`，默认 `None`。
# 输出：返回类型声明为 `tuple[ProjectAwareCortex, ProjectBrainRegistry]`。
# 副作用：函数体直接调用 `make_registry`、`ProjectAwareCortex`、`HubConfig`、`fresh`、`Path`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_cx(root: str, *, judge=None, backend_factory=None, specs=None,
            relevance_judge=None) -> tuple[ProjectAwareCortex, ProjectBrainRegistry]:
    reg = make_registry(root, backend_factory=backend_factory, specs=specs)
    cx = ProjectAwareCortex(
        hub_cfg=HubConfig(db_root=fresh(Path(root).name + "_envs")),
        judge=judge, registry=reg, relevance_judge=relevance_judge)
    return cx, reg


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `prod_snapshot`。
# 目的：实现 `prod_snapshot` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `set[str]`。
# 副作用：函数体直接调用 `root.exists`、`set`、`str`、`p.relative_to`、`root.rglob`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def prod_snapshot() -> set[str]:
    root = PROJECT_ROOT / "data" / "knowledge-base"
    if not root.exists():
        return set()
    return {str(p.relative_to(root)) for p in root.rglob("*")}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `home_kb_dbs`。
# 目的：实现 `home_kb_dbs` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `Path.home`、`d.exists`、`str`、`d.glob`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def home_kb_dbs() -> list[str]:
    d = Path.home() / ".neuro-brain" / "envs"
    return [str(p) for p in d.glob("kb:*.db")] if d.exists() else []


# =====================================================================
# A组 · 身份编解码 + 声明式加载 + 幂等（E1 / R5 / 非法输入）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_a`。
# 目的：实现 `group_a` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `project_env`、`parse_project_env`、`brain_kind`、`check`、`ProjectBrainRegistry.from_projects_yaml`、`fresh`、`reg.slugs`、`len` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_a() -> None:
    # A1 身份编解码边界值：正常 / 空 / 纯前缀 / 特殊字符 / None
    ok = (project_env(SLUG_A) == "kb:" + SLUG_A
          and parse_project_env("kb:" + SLUG_A) == SLUG_A
          and parse_project_env("chat") is None
          and parse_project_env("kb:") is None          # 纯前缀不得解析出空 slug
          and parse_project_env("") is None
          and parse_project_env(None) is None           # type: ignore[arg-type]
          and brain_kind("kb:" + SLUG_A) == "project_kb"
          and brain_kind("chat") == "environment")
    check("A1 身份编解码含边界值(空/纯前缀/None)", ok,
          f"parse('kb:')={parse_project_env('kb:')}, parse(None)={parse_project_env(None)}, "
          f"kinds={brain_kind('kb:x')}/{brain_kind('chat')}")

    # A2 声明式加载真实 projects.yaml（单一事实源）+ policy 文件
    reg = ProjectBrainRegistry.from_projects_yaml(
        PROJECT_ROOT / "config" / "projects.yaml",
        policy_path=PROJECT_ROOT / "config" / "project_cortex.yaml",
        kb_root=fresh("a2"), now_fn=now_fn)
    slugs = reg.slugs()
    check("A2 声明式加载 projects.yaml", len(slugs) >= 1 and slugs == tuple(sorted(slugs)),
          f"slugs={slugs}, submit_target={reg.policy.submit_target}")

    # A3 同 slug 连续 ensure 5 次：同一实例 + 目录数不增（R5）
    root = fresh("a3")
    reg3 = make_registry(root)
    b1 = reg3.ensure_project_brain(SLUG_A)
    dirs_before = sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_dir())
    for _ in range(4):
        bn = reg3.ensure_project_brain(SLUG_A)
    dirs_after = sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_dir())
    same = all(b is b1 for b in (bn, reg3.get(SLUG_A))) and b1.env == project_env(SLUG_A)
    check("A3 重复 ensure×5 幂等(同一实例+目录不增)", same and dirs_before == dirs_after,
          f"same_obj={same}, env={b1.env}, dirs {len(dirs_before)}->{len(dirs_after)}")

    # A4 非法输入：未声明 slug 必须 KeyError（不静默建库）
    try:
        reg3.ensure_project_brain("ghost-project")
        rejected = False
        err = "未抛异常"
    except KeyError as e:
        rejected = True
        err = f"KeyError({e})"
    check("A4 未声明 slug 被拒(非法输入)", rejected, f"ghost-project -> {err}")

    # A5 BrainRef 工厂身份一致性
    from orchestrator.project_brain_registry import BrainRef
    ref = BrainRef.for_project(SLUG_A)
    ref2 = BrainRef.for_env(project_env(SLUG_A))
    check("A5 BrainRef 两种工厂身份一致",
          ref.kind == ref2.kind == "project_kb" and ref.id == ref2.id
          and ref.slug == ref2.slug == SLUG_A,
          f"for_project={ref}, for_env={ref2}")


# =====================================================================
# B组 · 跨项目隔离 / 假阳性可判定用例（E2 / R1 / R3 / R4 / 遗留#2）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_b`。
# 目的：实现 `group_b` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`seed`、`make_cx`、`cx.broadcast`、`cx.present_project`、`check`、`len`、`_safe_name` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_b() -> None:
    # B1【可判定·跨项目串味】B 目录放"与A任务高度相关+共享高频词"的诱饵；
    #     A 目录放 A 自己的内容。present_project(A) 结果中绝不允许出现 B 诱饵。
    #    expected: 零 B 内容（targets=[A] 硬隔离）→ 否则 E2 FAIL。
    root = fresh("b1")
    seed(root, SLUG_A, CONTENT_A, "a")
    seed(root, SLUG_B, LURE_FOR_A_IN_B, "b-lure")
    cx, _ = make_cx(root)
    anchor = cx.broadcast("量子纠缠编译器")
    pa = cx.present_project(anchor, SLUG_A, "量子纠缠编译器")
    b_leaked = [c.content for c in pa if LURE_FOR_A_IN_B[:12] in c.content]
    check("B1 跨项目零认领(诱饵在B,A绝不认领)[E2/R3]", len(b_leaked) == 0,
          f"A命中={len(pa)}, 泄漏B诱饵={len(b_leaked)}, "
          f"A_env={[c.env for c in pa]}, 诱饵目标目录={_safe_name(SLUG_B)}")

    # B2 结构断言：A 的 recall 结果 parent_node_id 全为 A（targets 硬编码）
    brain = make_registry(root).make_brain(SLUG_A)
    hits = brain.recall("量子纠缠编译器")
    parents = {h.get("parent_node_id") for h in hits}
    check("B2 recall 的 targets 硬隔离(全来自A目录)",
          bool(hits) and parents == {SLUG_A},
          f"hits={len(hits)}, parents={parents}")

    # B3【可判定·项目内假阳性】A 目录放语义无关但共享高频 bigram 的噪声；
    #     量化 _score，并断言：若被认领，claim_method 必须是 vector_only（R4 诚实边界），
    #     且内容仍来自 A 目录（非跨项目）。expected 明确写在此。
    root3 = fresh("b3")
    seed(root3, SLUG_A, NOISE_IN_A, "noise")
    cx3, reg3 = make_cx(root3)
    scorer = LocalFSBackend(root=root3)
    score = scorer._score(TASK_A_BIGRAM, NOISE_IN_A)
    an3 = cx3.broadcast(TASK_A_BIGRAM)
    pa3 = cx3.present_project(anchor=an3, slug=SLUG_A, task=TASK_A_BIGRAM)
    tmpbrain = reg3.make_brain(SLUG_A)
    tmpbrain.present(an3, TASK_A_BIGRAM)
    method = tmpbrain.last_claim.claim_method if tmpbrain.last_claim else None
    kept_noise = [c.content for c in pa3 if NOISE_IN_A[:12] in c.content]
    # expected（明确可判定）：
    #   score>0.01（本地 hash 投影假阳性发生）→ 噪声必被认领，且 claim_method 必须
    #   vector_only（R4 诚实边界）；噪声 seed 在 A 目录，故不构成 E2 跨项目违反。
    #   score<=0.01 → 阈值挡住，噪声不应被认领。
    if score > 0.01:
        expected_ok = len(kept_noise) >= 1 and method == "vector_only"
    else:
        expected_ok = len(kept_noise) == 0
    check("B3 项目内假阳性量化+R4诚实标注(可判定)", expected_ok,
          f"score={score:.4f}(>0.01={score > 0.01}), 认领数={len(pa3)}, "
          f"噪声被认领={len(kept_noise)}, claim_method={method}; "
          f"expected=score>0.01→必认领且vector_only / score<=0.01→零认领")

    # B4【R1 静默失效】present_project 必须真产出（若误用父类 present 对未知 env 会静默返回空）
    root4 = fresh("b4")
    seed(root4, SLUG_A, CONTENT_A, "a")
    cx4, _ = make_cx(root4)
    an4 = cx4.broadcast("量子纠缠编译器")
    pa4 = cx4.present_project(an4, SLUG_A, "量子纠缠编译器")
    check("B4 present_project 未静默失效(独立入口)[R1]",
          len(pa4) >= 1 and all(c.env == "kb:" + SLUG_A for c in pa4),
          f"presented={len(pa4)}, env={[c.env for c in pa4]}")

    # B5 隔离键 = folder_node_id（配置责任边界的可观测验证）
    root5 = fresh("b5")
    seed(root5, SLUG_A, CONTENT_A, "a")
    spec_gamma = ProjectSpec(slug="adv-gamma", folder_node_id=SLUG_A)  # slug≠folder
    reg5 = make_registry(root5, specs={"adv-gamma": spec_gamma})
    bg = reg5.make_brain("adv-gamma")
    hg = bg.recall("量子纠缠编译器")
    parents_g = {h.get("parent_node_id") for h in hg}
    check("B5 隔离键由 folder_node_id 决定(非 slug 名)",
          bool(hg) and parents_g == {SLUG_A},
          f"env={bg.env}, folder={bg.spec.folder_node_id}, parents={parents_g}")

    # B6【缓解手段验证】启用 relevance_judge 相关性门 → B3 的项目内假阳性被过滤。
    #     回应遗留#2「是否叠加更严格相关性门」：系统确实提供该门，只是默认关。
    root6 = fresh("b6")
    seed(root6, SLUG_A, NOISE_IN_A, "noise")
    cx6, _ = make_cx(root6, relevance_judge=lambda q, c: False)  # 严格门：一律判不相关
    an6 = cx6.broadcast(TASK_A_BIGRAM)
    pa6 = cx6.present_project(an6, SLUG_A, TASK_A_BIGRAM)
    sc6 = LocalFSBackend(root=root6)._score(TASK_A_BIGRAM, NOISE_IN_A)
    check("B6 相关性门(relevance_judge)可过滤假阳性",
          len(pa6) == 0,
          f"无门score={sc6:.4f}→认领1; 有门(判全不相关)→认领{len(pa6)}")

    # B7【依赖失效】relevance_judge 抛异常 → 该项零认领、不伪造语义、不崩溃
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `boom_judge`。
    # 目的：实现 `boom_judge` 对应的单一职责，供模块内或外部调用
    # 输入：`q`、`c`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `RuntimeError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def boom_judge(q, c):
        raise RuntimeError("模拟 relevance judge 故障")

    root7 = fresh("b7")
    seed(root7, SLUG_A, CONTENT_A, "a")
    cx7, _ = make_cx(root7, relevance_judge=boom_judge)
    an7 = cx7.broadcast("量子纠缠编译器")
    try:
        pa7 = cx7.present_project(an7, SLUG_A, "量子纠缠编译器")
        ok7 = isinstance(pa7, list) and len(pa7) == 0
        ev7 = f"judge异常后认领数={len(pa7)}(未伪造语义)"
    except Exception as e:  # noqa: BLE001
        ok7 = False
        ev7 = f"意外抛异常: {e}"
    check("B7 relevance_judge 异常降级为零认领(不崩溃)", ok7, ev7)


# =====================================================================
# C组 · 提交落点 / 白名单 / 防污染（E3 / R2 / 遗留#1）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_c`。
# 目的：实现 `group_c` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`seed`、`make_cx`、`cx._env_brain`、`Path`、`p.stat`、`env_root.glob`、`cx.broadcast` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_c() -> None:
    root = fresh("c")
    seed(root, SLUG_A, CONTENT_A, "a")
    seed(root, SLUG_B, CONTENT_B, "b")
    judge = lambda c, m: "PASS"                                              # noqa: E731
    cx, reg = make_cx(root, judge=judge)

    # 真实创建 5 环境库并快照 mtime
    for e in ENVIRONMENTS:
        cx._env_brain(e)
    env_root = Path(cx.hub.db_root)
    env_snap = {p.name: p.stat().st_mtime_ns for p in env_root.glob("*.db")}

    an = cx.broadcast("提交任务")
    item = cx.submit_project(an, SLUG_A, "项目A新沉淀：向量召回一致性升级方案")
    rv = cx.review(item)
    check("C1 submit→review(PASS)", rv["decision"] == "PASS" and item.env == "kb:" + SLUG_A,
          f"decision={rv['decision']}, env={item.env}")

    b_flat = Path(root) / _safe_name(SLUG_B)
    b_snap = sorted(p.name for p in b_flat.glob("*.node.json"))
    commit = cx.commit_project(item)
    curated = Path(root) / _safe_name("_全局精选")
    nodes = sorted(curated.glob("*.node.json"))
    parents = {json.loads(p.read_text(encoding="utf-8")).get("parent_node_id") for p in nodes}
    check("C2 默认落全局精选层+归属正确[E3]",
          commit["decision"] == "COMMIT" and commit.get("target") == "global_curated"
          and len(nodes) >= 1 and parents == {"_全局精选"},
          f"target={commit.get('target')}, folder={commit.get('target_folder')}, "
          f"nodes={len(nodes)}, parents={parents}")

    # C3 污染 bug 回归：无 kb:*.db（临时 root + home）+ 5 环境库 mtime 未变 + 其他项目未变
    home_before = set(home_kb_dbs())
    tmp_kb_db = [str(p) for p in Path(root).rglob("kb:*.db")]
    env_root_kb = list(env_root.glob("kb:*.db"))
    env_snap_after = {p.name: p.stat().st_mtime_ns for p in env_root.glob("*.db")}
    b_after = sorted(p.name for p in b_flat.glob("*.node.json"))
    check("C3 无 kb:*.db 生成(临时/home)[R2/遗留#1]",
          not tmp_kb_db and not env_root_kb and set(home_kb_dbs()) == home_before,
          f"root={tmp_kb_db}, env_root={env_root_kb}, home_delta={set(home_kb_dbs()) - home_before}")
    check("C4 5环境库 mtime 未变 + 其他项目目录未变",
          env_snap == env_snap_after and b_snap == b_after and len(env_snap) >= 1,
          f"env_dbs={len(env_snap)}, mtime_changed="
          f"{[k for k in env_snap if env_snap[k] != env_snap_after.get(k)]}, "
          f"B_before={len(b_snap)}, B_after={len(b_after)}")

    # C5 越界 target → REJECT（R2）
    it_bad = cx.submit_project(an, SLUG_A, "越界提交内容")
    n_curated = len(nodes)
    c_bad = cx.commit_project(it_bad, target="evil/target")
    nodes_after = list(curated.glob("*.node.json"))
    check("C5 越界 target 被 REJECT 且不落库",
          c_bad["decision"] == "REJECT" and len(nodes_after) == n_curated,
          f"reason={c_bad.get('reason')}, curated {n_curated}->{len(nodes_after)}")

    # C6 伪造 env：非项目前缀 / 纯前缀 / 未声明 slug，全部 REJECT
    fake_envs = ["chat", "kb:", "kb:ghost"]
    rejects = []
    for fe in fake_envs:
        fi = DistillItem(env=fe, content="伪造", mem_type=PROJECT_KNOWLEDGE, anchor_hash=an.digest)
        rejects.append((fe, cx.commit_project(fi)["decision"]))
    check("C6 伪造 env 全部 REJECT", all(d == "REJECT" for _, d in rejects),
          f"results={rejects}")

    # C7 target=self 落回本项目目录
    it_self = cx.submit_project(an, SLUG_A, "项目A自留沉淀：本地回灌策略")
    c_self = cx.commit_project(it_self, target="self")
    a_flat = Path(root) / _safe_name(SLUG_A)
    self_nodes = [p for p in a_flat.glob("*.node.json")
                  if json.loads(p.read_text(encoding="utf-8")).get("source_url", "").startswith("project-kb://")]
    check("C7 target=self 落回本项目", c_self["decision"] == "COMMIT"
          and c_self.get("target") == "self" and len(self_nodes) >= 1,
          f"folder={c_self.get('target_folder')}, kb_nodes={len(self_nodes)}")

    # C8 证据版本绑定：篡改 anchor_hash → review REJECT
    tampered = DistillItem(env=item.env, content=item.content,
                           mem_type=item.mem_type, anchor_hash="0" * 64)
    rv_bad = cx.review(tampered)
    check("C8 篡改 anchor_hash 被 REJECT(版本绑定)", rv_bad["decision"] == "REJECT",
          f"decision={rv_bad['decision']}, reason={rv_bad.get('reason')}")

    # C9 稳定 source_url 幂等：同内容重复 commit → 同一 node_id
    it1 = cx.submit_project(an, SLUG_A, "幂等内容-K")
    r1 = cx.commit_project(it1)
    it2 = cx.submit_project(an, SLUG_A, "幂等内容-K")
    r2 = cx.commit_project(it2)
    check("C9 同内容重复 commit 生成同一 node_id(幂等)",
          r1.get("node_id") == r2.get("node_id") and r1["decision"] == "COMMIT",
          f"nid1={r1.get('node_id')}, nid2={r2.get('node_id')}")

    check("C10 COMMIT_TARGETS 白名单精确", set(COMMIT_TARGETS) == {"self", "global_curated"},
          f"targets={COMMIT_TARGETS}")


# =====================================================================
# D组 · 隔离命门（E4）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_d`。
# 目的：实现 `group_d` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`make_cx`、`any`、`hasattr`、`cx.status`、`check`、`seed`、`cx.broadcast` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_d() -> None:
    root = fresh("d")
    cx, reg = make_cx(root)
    no_handle = not any(hasattr(cx, a) for a in ("backend", "manager", "_kb_handle", "brain"))
    st = cx.status()
    check("D1 Cortex 无 KBM/backend/brain 句柄属性", no_handle,
          f"attrs={[a for a in ('backend','manager','_kb_handle','brain') if hasattr(cx,a)]}")
    check("D2 status 双隔离断言 False[E4]",
          st["holds_env_db_handle"] is False and st["holds_project_kb_handle"] is False,
          f"env={st['holds_env_db_handle']}, project={st['holds_project_kb_handle']}")

    # D3 全流程后 Cortex 自身 dict 仍无句柄引用
    seed(root, SLUG_A, CONTENT_A, "a")
    an = cx.broadcast("隔离任务")
    cx.present_project(an, SLUG_A, "隔离任务")
    it = cx.submit_project(an, SLUG_A, "隔离提交")
    cx.commit_project(it)
    leaked = [k for k, v in vars(cx).items()
              if k in ("backend", "manager", "_kb_handle", "brain")
              or (hasattr(v, "clip") and hasattr(v, "search"))]
    check("D3 全流程后 Cortex 不缓存任何库句柄", not leaked,
          f"leaked_keys={leaked}, registry_attached={st['registry_attached']}")

    # D4 make_brain 不缓存到 registry._brains（用完即弃）
    n0 = len(reg._brains)
    for _ in range(3):
        reg.make_brain(SLUG_A)
    n1 = len(reg._brains)
    check("D4 make_brain 用完即弃不缓存", n0 == n1,
          f"_brains count {n0}->{n1}")


# =====================================================================
# E组 · 旧行为零退化（E5）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_e`。
# 目的：实现 `group_e` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `check`、`make_cx`、`fresh`、`Cortex.status`、`cx.status`、`set(base).issubset`、`set`、`all` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_e() -> None:
    core = ("broadcast", "present", "verify", "cycle_a",
            "propose_distill", "review", "commit", "cycle_b")
    overridden = [m for m in core if m in ProjectAwareCortex.__dict__]
    check("E1 现有8个双循环方法未被 override[E5]", not overridden,
          f"overridden={overridden}")

    cx, _ = make_cx(fresh("e"))
    base = Cortex.status(cx)
    new = cx.status()
    check("E2 super().status() 键值原样保留",
          set(base).issubset(set(new)) and all(new[k] == v for k, v in base.items()),
          f"missing={set(base)-set(new)}, base={base}")

    old = Cortex(hub_cfg=HubConfig(db_root=fresh("e_old_envs")))
    a = old.broadcast("旧循环回归")
    st = old.cycle_a("旧循环回归")
    cb = old.cycle_b("旧循环B", [("chat", "团队决定采用 Redis 缓存", "fact")])
    check("E3 父类 cycle_a/cycle_b 行为不变",
          isinstance(st.get("output"), list) and cb["pending"] == 1
          and cb["reviews"][0]["decision"] == "NEED_HUMAN",
          f"cycle_a_keys={sorted(st)}, review={cb['reviews'][0]['decision']}, "
          f"anchors={len(a.digest)}")


# =====================================================================
# F组 · 角色可观测（E6）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_f`。
# 目的：实现 `group_f` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`seed`、`make_cx`、`cx.status`、`check`、`cx.cycle_a_with_projects`、`len`、`bool`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_f() -> None:
    root = fresh("f")
    seed(root, SLUG_A, CONTENT_A, "a")
    cx, _ = make_cx(root)
    bk = cx.status()["brain_kinds"]
    check("F1 brain_kinds 含两类角色[E6]",
          bk["environment"]["count"] == 5 and bk["environment"]["role"] == "通用决策"
          and bk["project_kb"]["count"] == 2 and bk["project_kb"]["role"] == "项目专业支撑",
          f"env={bk['environment']['count']}/{bk['environment']['role']}, "
          f"kb={bk['project_kb']['count']}/{bk['project_kb']['role']}")

    res = cx.cycle_a_with_projects("量子纠缠编译器", envs=(), slugs=(SLUG_A,))
    kinds = {o["source_kind"] for o in res["output"]}
    proj_claim = [c for c in res["claims"] if c["slug"] == SLUG_A]
    check("F2 output 带 source_kind + 项目认领可观测",
          len(res["output"]) >= 1 and kinds <= {"environment", "project_kb"}
          and bool(proj_claim) and proj_claim[0]["claimed"] >= 1,
          f"output={len(res['output'])}, kinds={kinds}, claims={proj_claim}")


# =====================================================================
# G组 · 签名兼容与篡改检测（E7）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_g`。
# 目的：实现 `group_g` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`seed`、`make_cx`、`cx.broadcast`、`cx.present_project`、`check`、`len`、`cx.verify` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_g() -> None:
    root = fresh("g")
    seed(root, SLUG_A, CONTENT_A, "a")
    cx, _ = make_cx(root)
    an = cx.broadcast("量子纠缠编译器")
    pa = cx.present_project(an, SLUG_A, "量子纠缠编译器")
    check("G1 present_project 产出全过 verify[E7]",
          len(pa) >= 1 and len(cx.verify(an, pa)) == len(pa),
          f"presented={len(pa)}, verified={len(cx.verify(an, pa))}")

    t_content = [Presented(c.env, c.content + "篡改", c.mem_type, c.sig) for c in pa]
    t_env = [Presented("kb:EVIL", c.content, c.mem_type, c.sig) for c in pa]
    t_sig = [Presented(c.env, c.content, c.mem_type, c.sig + "00") for c in pa]
    fake = [Presented("kb:" + SLUG_A, "完全伪造内容", PROJECT_KNOWLEDGE, "0" * 64)]
    check("G2 篡改 content 被验签拒绝",
          len(cx.verify(an, t_content)) == 0, f"verified={len(cx.verify(an, t_content))}")
    check("G3 篡改 env 被验签拒绝",
          len(cx.verify(an, t_env)) == 0, f"verified={len(cx.verify(an, t_env))}")
    check("G4 篡改 sig 被验签拒绝",
          len(cx.verify(an, t_sig)) == 0, f"verified={len(cx.verify(an, t_sig))}")
    check("G5 完全伪造 Presented 被拒",
          len(cx.verify(an, fake)) == 0, f"verified={len(cx.verify(an, fake))}")


# =====================================================================
# H组 · 无 LLM 降级 / 异常隔离 / 边界值 / REDISTILL 探查（E8 / 遗留#3）
# =====================================================================
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FaultyBackend`。
# 目的：定义 `FaultyBackend` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `RuntimeError`、`super().search`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class FaultyBackend(LocalFSBackend):
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `search`。
    # 目的：实现 `search` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、关键字参数 `targets`（list[str]）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `RuntimeError`、`super().search`、`super`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def search(self, query: str, *, targets: list[str]) -> list[dict]:
        if targets and targets[0] == SLUG_B:
            raise RuntimeError("模拟B项目召回故障")
        return super().search(query, targets=targets)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_h`。
# 目的：实现 `group_h` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `fresh`、`seed`、`make_cx`、`cx.broadcast`、`cx.submit_project`、`cx.review`、`check`、`cx.cycle_a_with_projects` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_h() -> None:
    root = fresh("h")
    seed(root, SLUG_A, CONTENT_A, "a")
    cx, _ = make_cx(root, judge=None)  # judge=None
    an = cx.broadcast("无LLM任务")
    it = cx.submit_project(an, SLUG_A, "无judge时的沉淀")
    rv = cx.review(it)
    check("H1 judge=None → NEED_HUMAN 不抛异常[E8]",
          rv["decision"] == "NEED_HUMAN", f"decision={rv['decision']}")

    res = cx.cycle_a_with_projects("量子纠缠编译器", envs=(), slugs=(SLUG_A,))
    methods = {c["claim_method"] for c in res["claims"]}
    check("H2 relevance 关 → claim_method=vector_only",
          methods == {"vector_only"}, f"methods={methods}")

    # H3 依赖失效：B 项目召回抛错 → errors 记录，A 仍正常产出
    regf = make_registry(root, backend_factory=lambda r: FaultyBackend(root=r))
    cxf = ProjectAwareCortex(hub_cfg=HubConfig(db_root=fresh("h_fault_envs")), registry=regf)
    resf = cxf.cycle_a_with_projects("量子纠缠编译器", envs=(), slugs=(SLUG_A, SLUG_B))
    err_slugs = {e["slug"] for e in resf["errors"]}
    check("H3 部分召回异常记 errors 且其余正常[E8]",
          SLUG_B in err_slugs and len(resf["output"]) >= 1,
          f"errors={resf['errors']}, output={len(resf['output'])}, "
          f"claims={[(c['slug'], c['claimed'], c.get('error')) for c in resf['claims']]}")

    # H4 边界值：空任务 / 极长任务 不崩溃
    empty = cx.present_project(an, SLUG_A, "")
    long_task = "项目" * 5000
    try:
        long_res = cx.present_project(an, SLUG_A, long_task)
        long_ok = isinstance(long_res, list)
    except Exception as e:  # noqa: BLE001
        long_ok = False
        long_res = f"EXC:{e}"
    check("H4 空任务/极长任务边界不崩溃", isinstance(empty, list) and long_ok,
          f"empty_hits={len(empty)}, long_len={len(long_task)}, "
          f"long_result={len(long_res) if isinstance(long_res, list) else long_res}")

    # H5 空 slugs / 空 envs：广播仍产出，零项目认领不报错
    r5 = cx.cycle_a_with_projects("空扇出任务", envs=(), slugs=())
    check("H5 空扇出(envs/slugs均空)优雅返回",
          isinstance(r5.get("output"), list) and r5["claims"] == [] and r5["errors"] == [],
          f"output={len(r5['output'])}, claims={r5['claims']}, errors={r5['errors']}")

    # H6【REDISTILL 探查·遗留#3】judge 恒返 REDISTILL 时的真实行为：
    #     当前实现 reviews 记 REDISTILL、auto_commit 不落库，但不做重提炼、不转 NEED_HUMAN。
    #     这里断言"当前真实行为"以留证；是否算缺口在报告中按 E1-E8 判定。
    judge_rd = lambda c, m: "REDISTILL"                                       # noqa: E731
    cxr, _ = make_cx(fresh("h_redistill"), judge=judge_rd)
    res6 = cxr.cycle_b_with_projects("REDISTILL探查", [(SLUG_A, "待重提炼内容")],
                                     auto_commit=True)
    dec = res6["reviews"][0]["decision"]
    check("H6 REDISTILL 决策被记录且误落库被挡(当前行为)",
          dec == "REDISTILL" and res6["commits"] == [],
          f"decision={dec}, commits={len(res6['commits'])}, need_human={res6['need_human']}")
    if dec == "REDISTILL" and res6["need_human"] == 0:
        gap("GAP-REDISTILL", "judge 恒返 REDISTILL 时未做≤2次重提炼迭代、未转 NEED_HUMAN"
            "（设计 §4.1/§13#3 提及，但 E1-E8 无对应验收项）")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `group_z`。
# 目的：实现 `group_z` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：按函数体顺序完成内部处理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def group_z() -> None:
    # 生产库零污染兜底：首尾快照对比 + home 无 kb:*.db
    pass  # 快照对比在 main 首尾执行


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `print`、`Path.cwd`、`sys.version.split`、`len`、`prod_snapshot`、`home_kb_dbs`、`group_a`、`group_b` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    print("=== 项目向量库大脑 · P3 独立对抗验证 ===")
    print(f"cwd={Path.cwd()} | python={sys.version.split()[0]} | fixed_now={FIXED_NOW}")
    print(f"临时root={WORKSPACE}")
    print(f"生产KB基线条目数={len(prod_snapshot())} | home kb:*.db={home_kb_dbs()}\n")

    prod_before = prod_snapshot()
    group_a()
    group_b()
    group_c()
    group_d()
    group_e()
    group_f()
    group_g()
    group_h()
    prod_after = prod_snapshot()
    added = sorted(prod_after - prod_before)
    removed = sorted(prod_before - prod_after)
    check("Z1 零污染生产 data/knowledge-base",
          prod_after == prod_before,
          f"before={len(prod_before)}, after={len(prod_after)}, added={added}, removed={removed}")
    check("Z2 home 无 kb:*.db", not home_kb_dbs(), f"home_kb_dbs={home_kb_dbs()}")

    shutil.rmtree(WORKSPACE, ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULT if ok)
    total = len(RESULT)
    print(f"\n=== 对抗验证结果：{passed}/{total} PASS | GAP={len(GAPS)} ===")
    if GAPS:
        for g in GAPS:
            print(f"  [GAP] {g}")
    if passed != total:
        print("\n失败项：")
        for name, ok, ev in RESULT:
            if not ok:
                print(f"  - {name} | {ev}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
