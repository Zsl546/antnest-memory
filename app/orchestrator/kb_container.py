"""知识库物理常驻容器（存储体系第 7 类容器）：项目内持久目录 + 幂等初始化。

纯加法模块，不修改任何现有内核模块。LocalFSBackend 的默认值（/tmp/neuro-library）
保持不动——多个 mock 验证脚本依赖该默认值；本模块是"项目内常驻 root"的单一事实
来源，通过显式 root 注入 / NEURO_LIBRARY_ROOT 环境变量供初始化与验证脚本使用。

常驻根目录：<项目根>/data/knowledge-base/（可用 NEURO_LIBRARY_ROOT 覆盖）
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：知识库物理常驻容器（存储体系第 7 类容器）：项目内持久目录 + 幂等初始化。 纯加法模块，不修改任何现有内核模块。LocalFSBackend 的默认值（/tmp/neuro-library） 保持不动——多个 mock 验证脚本依赖该默认值；本模块是"项目内常驻 root"的单一事实 来源，通过显式 root 注入 / NEURO_LIBRARY_ROOT 环境变量供初始化与验证脚本使用。 常驻根目录：<项目根>/data/knowledge-base/（可用 NEURO
# 主要实现逻辑：先加载依赖与符号，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

from .library_bridge import _safe_name

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_KB_ROOT = PROJECT_ROOT / "data" / "knowledge-base"

# 目录结构常量（确定性的结构命名，非内容语义判断）
ROOT_FOLDER = "NeuroBrain项目库"
GLOBAL_CURATED_FOLDER = "_全局精选"
SUBFOLDER_KEYS = ("raw", "distilled", "meta")
SUBFOLDER_DEFAULTS = {
    "raw": "原始剪藏",
    "distilled": "提炼摘要",
    "meta": "溯源清单",
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ensure_kb_root`。
# 目的：常驻根目录：优先 NEURO_LIBRARY_ROOT，否则项目内 data/knowledge-base。
# 输入：无显式参数。
# 输出：返回类型声明为 `Path`。
# 副作用：函数体直接调用 `os.getenv`、`Path(override).expanduser().resolve`、`Path(override).expanduser`、`Path`、`root.mkdir`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ensure_kb_root() -> Path:
    """常驻根目录：优先 NEURO_LIBRARY_ROOT，否则项目内 data/knowledge-base。"""
    override = os.getenv("NEURO_LIBRARY_ROOT")
    root = Path(override).expanduser().resolve() if override else DEFAULT_KB_ROOT
    root.mkdir(parents=True, exist_ok=True)
    return root


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `kb_root`。
# 目的：ensure_kb_root 的别名。
# 输入：无显式参数。
# 输出：返回类型声明为 `Path`。
# 副作用：函数体直接调用 `ensure_kb_root`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def kb_root() -> Path:
    """ensure_kb_root 的别名。"""
    return ensure_kb_root()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `project_folder`。
# 目的：项目 folder 节点标识 = slug；与 projects.yaml / lifecycle 回退值一致。
# 输入：`slug`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `str(slug).strip`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def project_folder(slug: str) -> str:
    """项目 folder 节点标识 = slug；与 projects.yaml / lifecycle 回退值一致。"""
    return str(slug).strip()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `subfolder_node`。
# 目的：子 folder 语义节点标识；物理层级目录树见 init_kb_containers。
# 输入：`slug`（str）、`subfolder`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `project_folder`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def subfolder_node(slug: str, subfolder: str) -> str:
    """子 folder 语义节点标识；物理层级目录树见 init_kb_containers。"""
    return f"{project_folder(slug)}/{subfolder}"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `init_kb_containers`。
# 目的：按配置幂等创建常驻目录树，返回可审计摘要（重复执行不新增/不删除节点）。 两套目录并存且职责分明： - 层级目录树 root/NeuroBrain项目库/<slug>/<子目录>/…：人可读的物理容器结构； - 扁平目录 root/<_safe_name(节点标识)>：LocalFSBackend.search 按 _safe_name 规则检索的真实落点（
# 输入：`projects_cfg`（Mapping[str, Any]）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ensure_kb_root`、`_mkdir`、`projects_cfg.get`、`project_folder`、`str`、`proj.get`、`_safe_name`、`subs.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def init_kb_containers(projects_cfg: Mapping[str, Any]) -> dict:
    """按配置幂等创建常驻目录树，返回可审计摘要（重复执行不新增/不删除节点）。

    两套目录并存且职责分明：
      - 层级目录树 root/NeuroBrain项目库/<slug>/<子目录>/…：人可读的物理容器结构；
      - 扁平目录 root/<_safe_name(节点标识)>：LocalFSBackend.search 按 _safe_name
        规则检索的真实落点（search 命中/项目隔离依赖它）。
    两者都在项目内 data/knowledge-base 持久目录下。
    """
    root = ensure_kb_root()
    dirs: list[str] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_mkdir`。
    # 目的：封装内部步骤 `_mkdir`，限制实现细节的可见范围
    # 输入：`p`（Path）。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `p.mkdir`、`dirs.append`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _mkdir(p: Path) -> None:
        p.mkdir(parents=True, exist_ok=True)
        dirs.append(str(p))

    _mkdir(root / ROOT_FOLDER)  # 根 folder
    for proj in projects_cfg.get("projects") or []:
        slug = project_folder(str(proj.get("slug") or ""))
        if not slug:
            continue
        _mkdir(root / _safe_name(slug))           # 扁平检索目录（search 命中用）
        base = root / ROOT_FOLDER / slug          # 层级项目 folder
        _mkdir(base)
        subs = proj.get("subfolders") or {}
        for key in SUBFOLDER_KEYS:
            name = str(subs.get(key) or SUBFOLDER_DEFAULTS[key])
            _mkdir(base / name)                    # 原始剪藏 / 提炼摘要 / 溯源清单
    _mkdir(root / ROOT_FOLDER / GLOBAL_CURATED_FOLDER)  # 层级全局精选层
    # _safe_name 会 strip 首尾下划线：_全局精选 -> 全局精选（扁平检索目录）
    _mkdir(root / _safe_name(GLOBAL_CURATED_FOLDER))    # 扁平全局精选层

    return {
        "root": str(root),
        "in_project": str(root).startswith(str(PROJECT_ROOT)),
        "dirs": dirs,
        "project_count": len(projects_cfg.get("projects") or []),
    }
