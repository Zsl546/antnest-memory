"""项目向量库大脑接入总大脑双循环（纯加法，第六类大脑实体）。

设计依据：`02-design/项目向量库大脑接入总脑-架构设计.md` §8.3 / §4 / §13。

红线（本模块严格遵守）：
  - `ProjectAwareCortex(Cortex)` 只新增方法 + override status；
    **不 override** broadcast/present/verify/cycle_a/propose_distill/review/commit/cycle_b
    这 8 个现有方法（E5 零退化）。
  - 本类不持有任何 KBM/backend/项目库句柄；brain 经 registry.make_brain 临时构造、
    用完即弃；status() 断言 holds_env_db_handle=False 且 holds_project_kb_handle=False。
  - commit_project 独立实现，**绝不调用**父类 commit（否则写 envs/kb:slug.db 污染）。
  - 提交落点白名单 {self, global_curated}，默认落 _全局精选。
  - 不硬编码语义裁决：命中即认领用向量召回；relevance 复核默认关、judge 可选注入；
    judge=None 走 NEED_HUMAN，不伪造语义判断。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict

from .brain_hub import Cortex, DistillItem, Presented, _sha
from .config import FusionConfig
from .fusion import rrf_fuse
from .hub_config import ENVIRONMENTS
from .project_brain_registry import (
    KB_ENV_PREFIX,
    PROJECT_KNOWLEDGE,
    ClaimResult,
    ProjectBrainPolicy,
    ProjectBrainRegistry,
    ProjectSpec,
    brain_kind,
    parse_project_env,
    project_env,
)

# 【纯加法·REDISTILL 降级】确定性重提炼的候选长度上限（非语义提纯，仅规整/截断）。
_REDISTILL_MAX_CHARS = 512


class ProjectAwareCortex(Cortex):
    """总大脑子类：在现有双循环之外，增加"项目大脑"的认领/提交入口。"""

    def __init__(self, hub_cfg=None, judge=None, *,
                 registry: ProjectBrainRegistry | None = None,
                 relevance_judge=None):
        super().__init__(hub_cfg=hub_cfg, judge=judge)
        self._registry: ProjectBrainRegistry | None = None
        # 轻量语义复核回调（可选）：无真实 LLM 时保持 None → 不伪造语义判断。
        self._relevance_judge = relevance_judge
        if registry is not None:
            self.attach_registry(registry)

    # ---------- 装配 ----------
    def attach_registry(self, registry: ProjectBrainRegistry) -> None:
        """插件式注入项目注册表；本类只存 spec 容器引用，不缓存任何 KBM/backend 句柄。"""
        if not isinstance(registry, ProjectBrainRegistry):
            raise TypeError("registry 必须是 ProjectBrainRegistry")
        self._registry = registry

    def register_project_brain(self, spec: ProjectSpec):
        """登记单个项目 spec 并幂等建库（由注册表持有 brain，Cortex 不自持）。"""
        if self._registry is None:
            raise RuntimeError("未注入 ProjectBrainRegistry")
        if spec.slug not in self._registry.specs():
            # 注册表 specs 为只读副本；通过直接更新底层字典完成声明式增项
            self._registry._specs[spec.slug] = spec  # noqa: SLF001
        return self._registry.ensure_project_brain(spec.slug)

    # 与 §8.3 命名对齐的别名
    register_project_kb = register_project_brain

    def _project_brain(self, slug: str):
        """经 registry.make_brain 临时取 brain；本类不缓存 KBM/backend 实例。"""
        if self._registry is None:
            return None
        return self._registry.make_brain(slug)

    # ---------- 循环 A · 项目认领 ----------
    def present_project(self, anchor, slug: str, task: str,
                        top_k: int = 8) -> list[Presented]:
        """独立入口（不复用 present）：项目大脑命中即认领，产出可过 verify 的 Presented。

        显式 slug 绑定优先；anchor 必须为本总大脑广播过的锚点，否则返回空。
        relevance_judge 默认关 → claim_method="vector_only"。
        """
        if anchor.digest not in self._anchors:
            return []
        brain = self._project_brain(slug)
        if brain is None:
            return []
        return brain.present(
            anchor, task, top_k=top_k,
            relevance_judge=self._relevance_judge,
        )

    def _fuse_with_source(self, anchor, copies: list[Presented],
                          max_output_items: int) -> list[dict]:
        """复用现有 verify + rrf_fuse；按 env 字符串排序保证融合输入确定；附 source_kind。"""
        verified = self.verify(anchor, copies)  # 复用父类 verify，零改动
        rankings: dict[str, list[int]] = {}
        texts: dict[int, str] = {}
        kinds: dict[int, str] = {}
        for c in verified:
            key = int(_sha(c.content)[:12], 16)
            texts[key] = c.content
            kinds[key] = brain_kind(c.env)
            rankings.setdefault(c.env, []).append(key)
        ordered = {env: rankings[env] for env in sorted(rankings)}  # 确定性顺序
        fused = rrf_fuse(ordered, FusionConfig()) if ordered else []
        return [{"content": texts[k], "score": round(s, 4),
                 "source_kind": kinds[k]} for k, s in fused[:max_output_items]]

    def cycle_a_with_projects(self, task: str, *, envs=None, slugs=None,
                              top_k: int = 8) -> dict:
        """广播 → 环境侧风扇出 + 项目侧有界并行召回 → verify → RRF 融合。

        - 环境侧走父类 present（通用决策，source_kind=environment）；
        - 项目侧走 present_project（专业支撑，source_kind=project_kb）；
        - 单项目召回异常 → 记 errors、该项目零认领，不中断全局；
        - 显式 slugs 绑定优先；缺省则遍历注册表全部已声明 slug。
        """
        policy: ProjectBrainPolicy = (
            self._registry.policy if self._registry else ProjectBrainPolicy())
        envs = tuple(envs) if envs is not None else tuple(
            e for e in self.hub.environments if e != "global")
        anchor = self.broadcast(task)

        copies: list[Presented] = []
        for env in envs:
            copies.extend(self.present(anchor, env))  # 父类方法，零改动

        errors: list[dict] = []
        claims: list[dict] = []
        project_slugs = tuple(slugs) if slugs is not None else (
            self._registry.slugs() if self._registry else ())
        if project_slugs:
            workers = max(1, min(policy.max_workers, len(project_slugs)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {
                    pool.submit(self.present_project, anchor, slug, task, top_k): slug
                    for slug in project_slugs
                }
                for fut in as_completed(futures):
                    slug = futures[fut]
                    try:
                        pc = fut.result()
                    except Exception as e:  # 瞬时/永久故障 → 零认领 + 结构化回喂
                        reason = f"{type(e).__name__}: {str(e)[:120]}"
                        errors.append({"slug": slug, "reason": reason})
                        claims.append(asdict(ClaimResult(
                            slug=slug, env=project_env(slug), claimed=0,
                            claim_method="vector_only", error=reason)))
                        continue
                    copies.extend(pc)
                    claims.append(asdict(ClaimResult(
                        slug=slug, env=project_env(slug), claimed=len(pc),
                        claim_method=("judge+vector" if self._relevance_judge is not None
                                      else "vector_only"))))
        claims.sort(key=lambda d: d["slug"])

        output = self._fuse_with_source(anchor, copies, policy.max_output_items)
        return {
            "anchor": anchor.digest,
            "presented": len(copies),
            "output": output,
            "claims": claims,
            "errors": errors,
            "brain_kinds": self._brain_kinds(),
            "envs": list(envs),
            "project_slugs": list(project_slugs),
        }

    # ---------- 循环 B · 提交 ----------
    def submit_project(self, anchor, slug: str, content: str,
                       *, mem_type: str = PROJECT_KNOWLEDGE) -> DistillItem:
        """与 propose_distill 同构，env 前缀化为 kb:slug 后入 _pending（不落库）。"""
        item = DistillItem(env=project_env(slug), content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._pending.append(item)
        return item

    def commit_project(self, item: DistillItem, *, target: str | None = None) -> dict:
        """白名单校验 + 临时 brain.promote 幂等落库。绝不调用父类 commit（防污染）。"""
        slug = parse_project_env(item.env)
        if slug is None:
            return {"decision": "REJECT", "reason": f"非项目 env 不可提交: {item.env!r}"}
        if self._registry is None:
            return {"decision": "REJECT", "reason": "未注入 ProjectBrainRegistry"}
        try:
            resolved, folder = self._registry.resolve_commit_target(slug, target)
        except (ValueError, KeyError) as e:
            return {"decision": "REJECT", "reason": str(e)}

        brain = self._project_brain(slug)  # 临时句柄，用完即弃
        if brain is None:
            return {"decision": "REJECT", "reason": f"项目未声明: {slug}"}
        result = brain.promote(item.content, target_folder=folder)
        if not result.ok:
            return {"decision": "REJECT", "reason": f"落库失败: {result.error}",
                    "target": resolved, "target_folder": folder}
        return {"decision": "COMMIT", "env": item.env, "target": resolved,
                "target_folder": folder, "node_id": result.node_id,
                "source_kind": brain_kind(item.env)}

    # ---------- 循环 B · REDISTILL 迭代/熔断（纯加法）----------
    def _deterministic_redistill(self, item: DistillItem) -> tuple[DistillItem, dict]:
        """诚实降级：无注入式重提炼 LLM 时，仅做确定性规整/截断作为回喂候选。

        绝不伪造语义提纯——返回的 meta 如实标注 method / semantic=False /
        llm_used=False，并附输入/输出长度与哈希供审计。新候选仍是 DistillItem，
        review 只看其字段（生成者与评估者分离），锚点哈希原样保留以过复算。
        """
        src = str(item.content or "")
        lines = [" ".join(str(ln).split()) for ln in src.splitlines()]
        text = "\n".join(ln for ln in lines if ln)
        truncated = len(text) > _REDISTILL_MAX_CHARS
        if truncated:
            text = text[:_REDISTILL_MAX_CHARS].rstrip()
        candidate = DistillItem(env=item.env, content=text,
                                mem_type=item.mem_type, anchor_hash=item.anchor_hash)
        meta = {
            "method": "deterministic_normalize_truncate",
            "semantic": False,
            "llm_used": False,
            "note": "无真实 LLM，未做语义提纯；仅确定性规整/截断后回喂 judge",
            "truncated": truncated,
            "input_chars": len(src),
            "output_chars": len(text),
            "input_sha": _sha(src),
            "output_sha": _sha(text),
        }
        return candidate, meta

    def cycle_b_with_projects(self, task: str,
                              submissions: list[tuple[str, str]],
                              *, auto_commit: bool = False) -> dict:
        """广播 → 逐项 submit_project 入 pending → review(judge/NEED_HUMAN) → 可选落库。

        【REDISTILL 迭代/熔断】judge 返回 REDISTILL 时，最多重提炼迭代
        `max_redistill`（策略配置驱动，缺省 2）次后重新 review；超过预算仍
        REDISTILL → 强制转 NEED_HUMAN 熔断（记入 _need_human，不落库）。
        无真实 LLM 时重提炼走确定性规整/截断，迭代方式与次数如实记入新增字段，
        不伪造语义提纯；语义裁决仍只由 judge 做，review 父类方法零改动。

        兼容：首轮 `reviews[*]["decision"]` 保留审计原值（仍为 REDISTILL），
        `commits` / `need_human` 现有语义不变；迭代/熔断信息用新增字段表达。
        """
        anchor = self.broadcast(task)
        items = [self.submit_project(anchor, slug, content)
                 for slug, content in submissions]
        policy: ProjectBrainPolicy = (
            self._registry.policy if self._registry else ProjectBrainPolicy())
        max_redistill = max(0, int(policy.max_redistill))

        reviews: list[dict] = []
        commits: list[dict] = []
        redistill_trace: list[dict] = []
        redistill_errors: list[dict] = []  # §4.1 错误回喂：观察结果回到产出 errors
        circuit_breaks = 0

        for it in items:
            current = it
            final = self.review(current)          # 父类 review，零改动
            reviews.append(dict(final))           # 首轮审计原值，保留 REDISTILL 语义
            redistill_count = 1 if final["decision"] == "REDISTILL" else 0
            attempts = 0
            circuit_broken = False

            while final["decision"] == "REDISTILL":
                if attempts >= max_redistill or redistill_count > max_redistill:
                    circuit_broken = True
                    break
                candidate, meta = self._deterministic_redistill(current)
                attempts += 1
                redistill_trace.append(dict(meta, attempt=attempts, env=current.env))
                final = self.review(candidate)
                current = candidate
                if final["decision"] == "REDISTILL":
                    redistill_count += 1
                    redistill_errors.append({
                        "env": current.env,
                        "attempt": attempts,
                        "redistill_count": redistill_count,
                        "observation": (
                            f"judge 第 {redistill_count} 次 REDISTILL"
                            f"（迭代 {attempts}/{max_redistill}，确定性降级非语义提纯）"),
                    })

            if circuit_broken:
                circuit_breaks += 1
                self._need_human.append({
                    "env": current.env,
                    "reason": (f"REDISTILL 熔断：连续 {redistill_count} 次 REDISTILL "
                               f"超过 max_redistill={max_redistill}"),
                    "content_sha": _sha(current.content),
                })
                redistill_errors.append({
                    "env": current.env,
                    "attempt": attempts,
                    "redistill_count": redistill_count,
                    "observation": "REDISTILL 超预算 → 强制转 NEED_HUMAN 熔断（不落库）",
                })

            if auto_commit and final["decision"] == "PASS":
                commits.append(self.commit_project(current))

        return {"anchor": anchor.digest, "pending": len(items),
                "reviews": reviews, "commits": commits,
                "need_human": len(self._need_human),
                # —— 以下为纯加法字段，供 codex/审计消费 REDISTILL 迭代与熔断 ——
                "max_redistill": max_redistill,
                "redistill_attempts": len(redistill_trace),
                "redistill_trace": redistill_trace,
                "redistill_errors": redistill_errors,
                "circuit_breaks": circuit_breaks}

    # ---------- 可观测性 ----------
    def _brain_kinds(self) -> dict:
        project_ids = [project_env(s) for s in
                       (self._registry.slugs() if self._registry else ())]
        return {
            "environment": {
                "count": len(self.hub.environments),
                "role": "通用决策",
                "ids": list(self.hub.environments),
            },
            "project_kb": {
                "count": len(project_ids),
                "role": "项目专业支撑",
                "ids": project_ids,
            },
        }

    def status(self) -> dict:
        """super().status() 原样保留 + additive 角色/隔离断言字段（E4/E6）。"""
        st = super().status()
        st["holds_project_kb_handle"] = False
        st["brain_kinds"] = self._brain_kinds()
        st["project_slugs"] = list(self._registry.slugs()) if self._registry else []
        st["registry_attached"] = self._registry is not None
        return st
