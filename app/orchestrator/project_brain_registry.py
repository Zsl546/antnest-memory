"""项目向量库大脑 · 注册表与单项目大脑（纯加法模块，第六类大脑实体）。

设计依据：`02-design/项目向量库大脑接入总脑-架构设计.md` §7/§8/§9。
红线（本模块严格遵守）：
  - 不 import 修改任何现有模块行为；只复用其公共 API。
  - 签名公式 `sha(content|env|anchor)` 与 brain_hub 完全一致（_sha 复现），
    这样项目 Presented 能被现有 Cortex.verify 零改动验过。
  - 注册表按 slug 声明式 1:1 建库；brain 实例按需临时构造、用完即弃，
    本类不把 KBM/backend 句柄暴露给 Cortex 长期持有。
  - 身份编码：env="kb:{slug}"，mem_type="project_knowledge"。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# 与 kb_container 共享“全局精选层”名称的单一事实源，避免两处常量漂移。
from .kb_container import GLOBAL_CURATED_FOLDER  # noqa: F401  (重导出供上层引用)

# ---------------- §8.1 常量 ----------------
KB_ENV_PREFIX: str = "kb:"
PROJECT_KNOWLEDGE: str = "project_knowledge"
COMMIT_TARGETS: tuple[str, ...] = ("self", "global_curated")


def _sha(text: str) -> str:
    """复现 brain_hub._sha：sha256(text utf-8).hexdigest()。签名公式一致才可过 verify。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------- §8.1 身份编解码 ----------------
def project_env(slug: str) -> str:
    """slug -> 项目大脑 env 标识，'kb:' + slug。确定性。"""
    return KB_ENV_PREFIX + str(slug)


def parse_project_env(env: str) -> str | None:
    """'kb:slug' -> slug；非项目 env -> None。"""
    s = str(env or "")
    if s.startswith(KB_ENV_PREFIX) and len(s) > len(KB_ENV_PREFIX):
        return s[len(KB_ENV_PREFIX):]
    return None


def brain_kind(env: str) -> str:
    """env 以 'kb:' 开头 -> 'project_kb'（专业支撑），否则 -> 'environment'（通用决策）。"""
    return "project_kb" if str(env or "").startswith(KB_ENV_PREFIX) else "environment"


# ---------------- §9 数据结构 ----------------
@dataclass(frozen=True)
class BrainRef:
    """大脑引用抽象：environment=通用决策环境；project_kb=项目专业支撑。"""
    kind: str
    id: str
    slug: str | None = None

    @classmethod
    def for_env(cls, env: str) -> "BrainRef":
        slug = parse_project_env(env)
        return cls(kind=brain_kind(env), id=str(env), slug=slug)

    @classmethod
    def for_project(cls, slug: str) -> "BrainRef":
        return cls(kind="project_kb", id=project_env(slug), slug=str(slug))


@dataclass(frozen=True)
class ProjectSpec:
    """项目大脑声明（projects.yaml 单一事实源的一行）。"""
    slug: str
    folder_node_id: str
    title: str = ""
    subfolders: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProjectBrainPolicy:
    """行为策略（config/project_cortex.yaml 驱动）。"""
    submit_target: str = "global_curated"   # global_curated | self
    top_k: int = 8
    max_workers: int = 4
    relevance_judge_enabled: bool = False   # 语义复核默认关：无真实 LLM 不伪造语义判断
    max_output_items: int = 12
    max_redistill: int = 2


@dataclass(frozen=True)
class ClaimResult:
    """可观测的认领结果（E8 依赖此结构）。"""
    slug: str
    env: str
    claimed: int
    claim_method: str                       # explicit | vector_only | judge+vector
    error: str | None = None


# ---------------- §8.2 ProjectBrain ----------------
class ProjectBrain:
    """单项目大脑：被动检索/存储单元，无推理循环。

    recall 固定 targets=[spec.folder_node_id]，不暴露 targets 入参 —— 跨项目不串味（R3）。
    """

    def __init__(self, spec: ProjectSpec, *, root: str,
                 backend, manager) -> None:
        self.spec = spec
        self.root = str(root)
        self.backend = backend
        self.manager = manager
        self.last_claim: ClaimResult | None = None

    @property
    def env(self) -> str:
        return project_env(self.spec.slug)

    def recall(self, query: str, top_k: int = 8) -> list[dict]:
        """固定 targets=[spec.folder_node_id] —— 跨项目隔离的结构性保证。"""
        return self.manager.search(query, targets=[self.spec.folder_node_id])[:top_k]

    def present(self, anchor, task: str, top_k: int = 8,
                *, relevance_judge=None) -> list:
        """命中即认领；生成 Presented(env=kb:slug, mem_type=project_knowledge, sig=复用公式)。

        relevance_judge(query, content) -> bool：可选语义复核（默认 None，即 vector_only）。
        命中即认领时记录 last_claim（ClaimResult），供上层可观测。
        """
        hits = self.recall(task, top_k=top_k)
        kept: list[dict] = []
        if relevance_judge is None:
            method = "vector_only"
            kept = list(hits)
        else:
            method = "judge+vector"
            for h in hits:
                try:
                    if bool(relevance_judge(task, str(h.get("content") or ""))):
                        kept.append(h)
                except Exception:
                    # judge 异常降级：该项零认领，不伪造语义判断
                    continue
        out: list = []
        for h in kept:
            content = str(h.get("content") or "")
            sig = _sha(content + "|" + self.env + "|" + anchor.digest)
            # 延迟导入避免模块层循环；Presented 是现有类型，零改动复用。
            from .brain_hub import Presented
            out.append(Presented(self.env, content, PROJECT_KNOWLEDGE, sig))
        self.last_claim = ClaimResult(
            slug=self.spec.slug, env=self.env, claimed=len(out), claim_method=method)
        return out

    def promote(self, content: str, *, target_folder: str,
                source_url: str | None = None):
        """经注入 backend.clip 写节点；source_url 稳定 -> node_id 幂等。"""
        url = source_url or (
            f"project-kb://{self.spec.slug}/{_sha(content)[:16]}")
        return self.backend.clip(url, parent_node_id=target_folder, content=content)

    def status(self) -> dict:
        return {
            "slug": self.spec.slug,
            "env": self.env,
            "kind": brain_kind(self.env),
            "folder": self.spec.folder_node_id,
            "root": self.root,
        }


# ---------------- §8.2 ProjectBrainRegistry ----------------
def _default_backend_factory(root: str):
    """默认本地降级 backend；显式 root 注入，不触碰 library_bridge 全局默认值。"""
    from .library_bridge import LocalFSBackend
    return LocalFSBackend(root=root)


def _default_manager_factory(root, backend, *, now_fn=None, judge=None, config=None):
    from .kb_manager import KnowledgeBaseManager
    return KnowledgeBaseManager(root=root, backend=backend,
                                judge=judge, config=config, now_fn=now_fn)


class ProjectBrainRegistry:
    """声明式注册表：projects.yaml 单一事实源 + 内存 spec 缓存 + 幂等建库。

    只接受注入的 backend_factory / manager_factory，自身不 new 真实凭证后端
    （以默认本地降级作为无注入时的可运行兜底）。
    """

    def __init__(self, specs: dict[str, ProjectSpec], *,
                 kb_root: str | Path | None = None,
                 backend_factory: Callable | None = None,
                 manager_factory: Callable | None = None,
                 policy: ProjectBrainPolicy | None = None,
                 now_fn: Callable[[], float] | None = None,
                 projects_cfg: dict | None = None) -> None:
        from .kb_container import ensure_kb_root
        self.kb_root = str(Path(kb_root).expanduser().resolve()) if kb_root is not None \
            else str(ensure_kb_root())
        self._specs: dict[str, ProjectSpec] = dict(specs)
        self._policy = policy or ProjectBrainPolicy()
        self._backend_factory = backend_factory or _default_backend_factory
        self._manager_factory = manager_factory or _default_manager_factory
        self._now_fn = now_fn
        self._projects_cfg = projects_cfg or {"projects": [
            {"slug": s.slug, "folder_node_id": s.folder_node_id,
             "subfolders": s.subfolders} for s in self._specs.values()]}
        self._brains: dict[str, ProjectBrain] = {}
        self._initialized: set[str] = set()

    # -------- 声明式加载 --------
    @classmethod
    def from_projects_yaml(cls, path: str | Path,
                           *, policy: ProjectBrainPolicy | None = None,
                           policy_path: str | Path | None = None,
                           **kw) -> "ProjectBrainRegistry":
        """同时加载项目清单（projects.yaml）与策略（project_cortex.yaml）。

        projects.yaml 不改现有值：只读 slug/folder_node_id/title/subfolders。
        policy_path 缺省时取同目录 project_cortex.yaml（不存在则用默认策略）。
        """
        import yaml
        p = Path(path)
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}

        if policy is None:
            pp = Path(policy_path) if policy_path else p.parent / "project_cortex.yaml"
            if pp.is_file():
                pcfg = yaml.safe_load(pp.read_text(encoding="utf-8")) or {}
                policy = ProjectBrainPolicy(
                    submit_target=str(pcfg.get("submit_target", "global_curated")),
                    top_k=int(pcfg.get("top_k", 8)),
                    max_workers=int(pcfg.get("max_workers", 4)),
                    relevance_judge_enabled=bool(pcfg.get("relevance_judge_enabled", False)),
                    max_output_items=int(pcfg.get("max_output_items", 12)),
                    max_redistill=int(pcfg.get("max_redistill", 2)),
                )
            else:
                policy = ProjectBrainPolicy()

        specs: dict[str, ProjectSpec] = {}
        for item in cfg.get("projects") or []:
            slug = str(item.get("slug") or "").strip()
            if not slug:
                continue
            specs[slug] = ProjectSpec(
                slug=slug,
                folder_node_id=str(item.get("folder_node_id") or slug),
                title=str(item.get("title") or ""),
                subfolders=dict(item.get("subfolders") or {}),
            )
        return cls(specs, policy=policy, projects_cfg=cfg, **kw)

    # -------- 幂等建库 / 取用 --------
    def _init_dirs(self) -> None:
        """在【注入的 kb_root】下幂等建容器树。

        注意：不能调用 kb_container.init_kb_containers——它内部走 ensure_kb_root()
        （读全局 NEURO_LIBRARY_ROOT / 默认生产路径），会忽略本注册表的 kb_root，
        从而在验证时污染生产 data/knowledge-base。这里复用其结构常量与 _safe_name，
        把 root 显式绑定到 self.kb_root，保持目录结构一致且零污染。
        """
        from . import kb_container
        from .library_bridge import _safe_name
        root = Path(self.kb_root)

        def mkdir(p: Path) -> None:
            p.mkdir(parents=True, exist_ok=True)

        mkdir(root / kb_container.ROOT_FOLDER)
        for proj in self._projects_cfg.get("projects") or []:
            slug = kb_container.project_folder(str(proj.get("slug") or ""))
            if not slug:
                continue
            mkdir(root / _safe_name(slug))
            base = root / kb_container.ROOT_FOLDER / slug
            mkdir(base)
            subs = proj.get("subfolders") or {}
            for key in kb_container.SUBFOLDER_KEYS:
                mkdir(base / str(subs.get(key) or kb_container.SUBFOLDER_DEFAULTS[key]))
        mkdir(root / kb_container.ROOT_FOLDER / kb_container.GLOBAL_CURATED_FOLDER)
        mkdir(root / _safe_name(kb_container.GLOBAL_CURATED_FOLDER))

    def _new_brain(self, slug: str) -> ProjectBrain:
        spec = self._specs[slug]
        backend = self._backend_factory(self.kb_root)
        manager = self._manager_factory(self.kb_root, backend, now_fn=self._now_fn)
        return ProjectBrain(spec, root=self.kb_root, backend=backend, manager=manager)

    def ensure_project_brain(self, slug: str) -> ProjectBrain:
        """幂等：建目录 + 绑定独立 KBM；重复调用返回同一实例身份（E1）。"""
        if slug not in self._specs:
            raise KeyError(f"未声明的项目 slug: {slug}")
        self._init_dirs()
        if slug not in self._brains:
            self._brains[slug] = self._new_brain(slug)
            self._initialized.add(slug)
        return self._brains[slug]

    def make_brain(self, slug: str) -> ProjectBrain | None:
        """临时构造 brain（不长期持句柄），供 Cortex 调用期间使用、用完即弃。"""
        if slug not in self._specs:
            return None
        self._init_dirs()
        return self._new_brain(slug)

    def get(self, slug: str) -> ProjectBrain | None:
        return self._brains.get(slug)

    def slugs(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    def specs(self) -> dict[str, ProjectSpec]:
        return dict(self._specs)

    @property
    def policy(self) -> ProjectBrainPolicy:
        return self._policy

    def resolve_commit_target(self, slug: str,
                              target: str | None = None) -> tuple[str, str]:
        """白名单校验：返回 (target, target_folder)。越界抛 ValueError（E3）。

        - 'global_curated'/None -> 全局精选层 folder（默认落点）
        - 'self'               -> 本项目 folder（按 slug 解析）
        """
        t = target or self._policy.submit_target
        if t not in COMMIT_TARGETS:
            raise ValueError(f"越界的提交目标: {t!r}；仅允许 {COMMIT_TARGETS}")
        if t == "self":
            if slug not in self._specs:
                raise KeyError(f"未声明的项目 slug: {slug}")
            folder = self._specs[slug].folder_node_id
        else:
            folder = GLOBAL_CURATED_FOLDER
        return t, folder

    def status(self) -> dict:
        return {
            "kb_root": self.kb_root,
            "project_count": len(self._specs),
            "slugs": list(self.slugs()),
            "initialized": sorted(self._initialized),
            "submit_target": self._policy.submit_target,
        }
