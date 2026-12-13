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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：项目向量库大脑 · 注册表与单项目大脑（纯加法模块，第六类大脑实体）。 设计依据：`02-design/项目向量库大脑接入总脑-架构设计.md` §7/§8/§9。 红线（本模块严格遵守）： - 不 import 修改任何现有模块行为；只复用其公共 API。 - 签名公式 `sha(content|env|anchor)` 与 brain_hub 完全一致（_sha 复现）， 这样项目 Presented 能被现有 Cortex.verify 零改动验过。 - 注册表按 sl
# 主要实现逻辑：先加载依赖与符号，定义 6 个类，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_sha`。
# 目的：复现 brain_hub._sha：sha256(text utf-8).hexdigest()。签名公式一致才可过 verify。
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _sha(text: str) -> str:
    """复现 brain_hub._sha：sha256(text utf-8).hexdigest()。签名公式一致才可过 verify。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------- §8.1 身份编解码 ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `project_env`。
# 目的：slug -> 项目大脑 env 标识，'kb:' + slug。确定性。
# 输入：`slug`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def project_env(slug: str) -> str:
    """slug -> 项目大脑 env 标识，'kb:' + slug。确定性。"""
    return KB_ENV_PREFIX + str(slug)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `parse_project_env`。
# 目的：'kb:slug' -> slug；非项目 env -> None。
# 输入：`env`（str）。
# 输出：返回类型声明为 `str | None`。
# 副作用：函数体直接调用 `str`、`s.startswith`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def parse_project_env(env: str) -> str | None:
    """'kb:slug' -> slug；非项目 env -> None。"""
    s = str(env or "")
    if s.startswith(KB_ENV_PREFIX) and len(s) > len(KB_ENV_PREFIX):
        return s[len(KB_ENV_PREFIX):]
    return None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `brain_kind`。
# 目的：env 以 'kb:' 开头 -> 'project_kb'（专业支撑），否则 -> 'environment'（通用决策）。
# 输入：`env`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `str(env or '').startswith`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def brain_kind(env: str) -> str:
    """env 以 'kb:' 开头 -> 'project_kb'（专业支撑），否则 -> 'environment'（通用决策）。"""
    return "project_kb" if str(env or "").startswith(KB_ENV_PREFIX) else "environment"


# ---------------- §9 数据结构 ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `BrainRef`。
# 目的：大脑引用抽象：environment=通用决策环境；project_kb=项目专业支撑。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `parse_project_env`、`cls`、`brain_kind`、`str`、`project_env`、`dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class BrainRef:
    """大脑引用抽象：environment=通用决策环境；project_kb=项目专业支撑。"""
    kind: str
    id: str
    slug: str | None = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `for_env`。
    # 目的：实现 `for_env` 对应的单一职责，供模块内或外部调用
    # 输入：类自身、`env`（str）。
    # 输出：返回类型声明为 `'BrainRef'`。
    # 副作用：函数体直接调用 `parse_project_env`、`cls`、`brain_kind`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @classmethod
    def for_env(cls, env: str) -> "BrainRef":
        slug = parse_project_env(env)
        return cls(kind=brain_kind(env), id=str(env), slug=slug)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `for_project`。
    # 目的：实现 `for_project` 对应的单一职责，供模块内或外部调用
    # 输入：类自身、`slug`（str）。
    # 输出：返回类型声明为 `'BrainRef'`。
    # 副作用：函数体直接调用 `cls`、`project_env`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @classmethod
    def for_project(cls, slug: str) -> "BrainRef":
        return cls(kind="project_kb", id=project_env(slug), slug=str(slug))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProjectSpec`。
# 目的：项目大脑声明（projects.yaml 单一事实源的一行）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class ProjectSpec:
    """项目大脑声明（projects.yaml 单一事实源的一行）。"""
    slug: str
    folder_node_id: str
    title: str = ""
    subfolders: dict = field(default_factory=dict)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProjectBrainPolicy`。
# 目的：行为策略（config/project_cortex.yaml 驱动）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class ProjectBrainPolicy:
    """行为策略（config/project_cortex.yaml 驱动）。"""
    submit_target: str = "global_curated"   # global_curated | self
    top_k: int = 8
    max_workers: int = 4
    relevance_judge_enabled: bool = False   # 语义复核默认关：无真实 LLM 不伪造语义判断
    max_output_items: int = 12
    max_redistill: int = 2


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ClaimResult`。
# 目的：可观测的认领结果（E8 依赖此结构）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `dataclass`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass(frozen=True)
class ClaimResult:
    """可观测的认领结果（E8 依赖此结构）。"""
    slug: str
    env: str
    claimed: int
    claim_method: str                       # explicit | vector_only | judge+vector
    error: str | None = None


# ---------------- §8.2 ProjectBrain ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProjectBrain`。
# 目的：单项目大脑：被动检索/存储单元，无推理循环。 recall 固定 targets=[spec.folder_node_id]，不暴露 targets 入参 —— 跨项目不串味（R3）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `str`、`project_env`、`self.manager.search`、`self.recall`、`list`、`getattr`、`bool`、`relevance_judge` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class ProjectBrain:
    """单项目大脑：被动检索/存储单元，无推理循环。

    recall 固定 targets=[spec.folder_node_id]，不暴露 targets 入参 —— 跨项目不串味（R3）。
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`spec`（ProjectSpec）、关键字参数 `root`（str）、关键字参数 `backend`、关键字参数 `manager`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, spec: ProjectSpec, *, root: str,
                 backend, manager) -> None:
        self.spec = spec
        self.root = str(root)
        self.backend = backend
        self.manager = manager
        self.last_claim: ClaimResult | None = None

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `env`。
    # 目的：实现 `env` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `str`。
    # 副作用：函数体直接调用 `project_env`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @property
    def env(self) -> str:
        return project_env(self.spec.slug)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall`。
    # 目的：固定 targets=[spec.folder_node_id] —— 跨项目隔离的结构性保证。
    # 输入：实例自身、`query`（str）、`top_k`（int），默认 `8`。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `self.manager.search`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall(self, query: str, top_k: int = 8) -> list[dict]:
        """固定 targets=[spec.folder_node_id] —— 跨项目隔离的结构性保证。"""
        return self.manager.search(query, targets=[self.spec.folder_node_id])[:top_k]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `present`。
    # 目的：命中即认领；生成 Presented(env=kb:slug, mem_type=project_knowledge, sig=复用公式)。 relevance_judge(query, content) -> bool：可选语义复核（默认 None，即 vector_only）。 命中即认领时记录 last_claim（ClaimResult），供上层可观
    # 输入：实例自身、`anchor`、`task`（str）、`top_k`（int），默认 `8`、关键字参数 `relevance_judge`，默认 `None`。
    # 输出：返回类型声明为 `list`。
    # 副作用：函数体直接调用 `self.recall`、`list`、`str`、`getattr`、`bool`、`relevance_judge`、`h.get`、`kept.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
            method = str(getattr(relevance_judge, "mode", "judge+vector"))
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `promote`。
    # 目的：经注入 backend.clip 写节点；source_url 稳定 -> node_id 幂等。
    # 输入：实例自身、`content`（str）、关键字参数 `target_folder`（str）、关键字参数 `source_url`（str | None），默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `_sha`、`self.backend.clip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def promote(self, content: str, *, target_folder: str,
                source_url: str | None = None):
        """经注入 backend.clip 写节点；source_url 稳定 -> node_id 幂等。"""
        url = source_url or (
            f"project-kb://{self.spec.slug}/{_sha(content)[:16]}")
        return self.backend.clip(url, parent_node_id=target_folder, content=content)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `brain_kind`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def status(self) -> dict:
        return {
            "slug": self.spec.slug,
            "env": self.env,
            "kind": brain_kind(self.env),
            "folder": self.spec.folder_node_id,
            "root": self.root,
        }


# ---------------- §8.2 ProjectBrainRegistry ----------------
# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_default_backend_factory`。
# 目的：默认本地降级 backend；显式 root 注入，不触碰 library_bridge 全局默认值。
# 输入：`root`（str）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `LocalFSBackend`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_backend_factory(root: str):
    """默认本地降级 backend；显式 root 注入，不触碰 library_bridge 全局默认值。"""
    from .library_bridge import LocalFSBackend
    return LocalFSBackend(root=root)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_default_manager_factory`。
# 目的：封装内部步骤 `_default_manager_factory`，限制实现细节的可见范围
# 输入：`root`、`backend`、关键字参数 `now_fn`，默认 `None`、关键字参数 `judge`，默认 `None`、关键字参数 `config`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `KnowledgeBaseManager`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_manager_factory(root, backend, *, now_fn=None, judge=None, config=None):
    from .kb_manager import KnowledgeBaseManager
    return KnowledgeBaseManager(root=root, backend=backend,
                                judge=judge, config=config, now_fn=now_fn)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProjectBrainRegistry`。
# 目的：声明式注册表：projects.yaml 单一事实源 + 内存 spec 缓存 + 幂等建库。 只接受注入的 backend_factory / manager_factory，自身不 new 真实凭证后端 （以默认本地降级作为无注入时的可运行兜底）。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `str`、`Path(kb_root).expanduser().resolve`、`Path(kb_root).expanduser`、`Path`、`ensure_kb_root`、`dict`、`ProjectBrainPolicy`、`self._specs.values` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class ProjectBrainRegistry:
    """声明式注册表：projects.yaml 单一事实源 + 内存 spec 缓存 + 幂等建库。

    只接受注入的 backend_factory / manager_factory，自身不 new 真实凭证后端
    （以默认本地降级作为无注入时的可运行兜底）。
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`specs`（dict[str, ProjectSpec]）、关键字参数 `kb_root`（str | Path | None），默认 `None`、关键字参数 `backend_factory`（Callable | None），默认 `None`、关键字参数 `manager_factory`（Callable | None），默认 `None`、关键字参数 `policy`（ProjectBrainPolicy | None），默认 `None`、关键字参数 `now_fn`（Callable[[], float] | None），默认 `None`、关键字参数 `projects_cfg`（dict | None），默认 `None`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `str`、`Path(kb_root).expanduser().resolve`、`Path(kb_root).expanduser`、`Path`、`ensure_kb_root`、`dict`、`ProjectBrainPolicy`、`self._specs.values` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `from_projects_yaml`。
    # 目的：同时加载项目清单（projects.yaml）与策略（project_cortex.yaml）。 projects.yaml 不改现有值：只读 slug/folder_node_id/title/subfolders。 policy_path 缺省时取同目录 project_cortex.yaml（不存在则用默认策略）。
    # 输入：类自身、`path`（str | Path）、关键字参数 `policy`（ProjectBrainPolicy | None），默认 `None`、关键字参数 `policy_path`（str | Path | None），默认 `None`、额外关键字参数 `**kw`。
    # 输出：返回类型声明为 `'ProjectBrainRegistry'`。
    # 副作用：函数体直接调用 `Path`、`yaml.safe_load`、`p.read_text`、`pp.is_file`、`pp.read_text`、`ProjectBrainPolicy`、`str`、`pcfg.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_init_dirs`。
    # 目的：在【注入的 kb_root】下幂等建容器树。 注意：不能调用 kb_container.init_kb_containers——它内部走 ensure_kb_root() （读全局 NEURO_LIBRARY_ROOT / 默认生产路径），会忽略本注册表的 kb_root， 从而在验证时污染生产 data/knowledge-base。这里复用其结构常量与
    # 输入：实例自身。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `Path`、`mkdir`、`self._projects_cfg.get`、`kb_container.project_folder`、`str`、`proj.get`、`_safe_name`、`subs.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `mkdir`。
        # 目的：实现 `mkdir` 对应的单一职责，供模块内或外部调用
        # 输入：`p`（Path）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `p.mkdir`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_new_brain`。
    # 目的：封装内部步骤 `_new_brain`，限制实现细节的可见范围
    # 输入：实例自身、`slug`（str）。
    # 输出：返回类型声明为 `ProjectBrain`。
    # 副作用：函数体直接调用 `self._backend_factory`、`self._manager_factory`、`ProjectBrain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _new_brain(self, slug: str) -> ProjectBrain:
        spec = self._specs[slug]
        backend = self._backend_factory(self.kb_root)
        manager = self._manager_factory(self.kb_root, backend, now_fn=self._now_fn)
        return ProjectBrain(spec, root=self.kb_root, backend=backend, manager=manager)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `ensure_project_brain`。
    # 目的：幂等：建目录 + 绑定独立 KBM；重复调用返回同一实例身份（E1）。
    # 输入：实例自身、`slug`（str）。
    # 输出：返回类型声明为 `ProjectBrain`。
    # 副作用：函数体直接调用 `KeyError`、`self._init_dirs`、`self._new_brain`、`self._initialized.add`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def ensure_project_brain(self, slug: str) -> ProjectBrain:
        """幂等：建目录 + 绑定独立 KBM；重复调用返回同一实例身份（E1）。"""
        if slug not in self._specs:
            raise KeyError(f"未声明的项目 slug: {slug}")
        self._init_dirs()
        if slug not in self._brains:
            self._brains[slug] = self._new_brain(slug)
            self._initialized.add(slug)
        return self._brains[slug]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `make_brain`。
    # 目的：临时构造 brain（不长期持句柄），供 Cortex 调用期间使用、用完即弃。
    # 输入：实例自身、`slug`（str）。
    # 输出：返回类型声明为 `ProjectBrain | None`。
    # 副作用：函数体直接调用 `self._init_dirs`、`self._new_brain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def make_brain(self, slug: str) -> ProjectBrain | None:
        """临时构造 brain（不长期持句柄），供 Cortex 调用期间使用、用完即弃。"""
        if slug not in self._specs:
            return None
        self._init_dirs()
        return self._new_brain(slug)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `get`。
    # 目的：获取并返回指定对象、配置或派生值
    # 输入：实例自身、`slug`（str）。
    # 输出：返回类型声明为 `ProjectBrain | None`。
    # 副作用：函数体直接调用 `self._brains.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def get(self, slug: str) -> ProjectBrain | None:
        return self._brains.get(slug)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `slugs`。
    # 目的：实现 `slugs` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `tuple[str, ...]`。
    # 副作用：函数体直接调用 `tuple`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def slugs(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `specs`。
    # 目的：实现 `specs` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict[str, ProjectSpec]`。
    # 副作用：函数体直接调用 `dict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def specs(self) -> dict[str, ProjectSpec]:
        return dict(self._specs)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `policy`。
    # 目的：实现 `policy` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `ProjectBrainPolicy`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @property
    def policy(self) -> ProjectBrainPolicy:
        return self._policy

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `resolve_commit_target`。
    # 目的：白名单校验：返回 (target, target_folder)。越界抛 ValueError（E3）。 - 'global_curated'/None -> 全局精选层 folder（默认落点） - 'self' -> 本项目 folder（按 slug 解析）
    # 输入：实例自身、`slug`（str）、`target`（str | None），默认 `None`。
    # 输出：返回类型声明为 `tuple[str, str]`。
    # 副作用：函数体直接调用 `ValueError`、`KeyError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `len`、`list`、`self.slugs`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def status(self) -> dict:
        return {
            "kb_root": self.kb_root,
            "project_count": len(self._specs),
            "slugs": list(self.slugs()),
            "initialized": sorted(self._initialized),
            "submit_target": self._policy.submit_target,
        }
