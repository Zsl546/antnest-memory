"""知识库物理常驻容器（存储体系第 7 类容器）：项目内持久目录 + 幂等初始化。

纯加法模块，不修改任何现有内核模块。LocalFSBackend 的默认值（/tmp/neuro-library）
保持不动——多个 mock 验证脚本依赖该默认值；本模块是"项目内常驻 root"的单一事实
来源，通过显式 root 注入 / NEURO_LIBRARY_ROOT 环境变量供初始化与验证脚本使用。

常驻根目录：<项目根>/data/knowledge-base/（可用 NEURO_LIBRARY_ROOT 覆盖）
"""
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


def ensure_kb_root() -> Path:
    """常驻根目录：优先 NEURO_LIBRARY_ROOT，否则项目内 data/knowledge-base。"""
    override = os.getenv("NEURO_LIBRARY_ROOT")
    root = Path(override).expanduser().resolve() if override else DEFAULT_KB_ROOT
    root.mkdir(parents=True, exist_ok=True)
    return root


def kb_root() -> Path:
    """ensure_kb_root 的别名。"""
    return ensure_kb_root()


def project_folder(slug: str) -> str:
    """项目 folder 节点标识 = slug；与 projects.yaml / lifecycle 回退值一致。"""
    return str(slug).strip()


def subfolder_node(slug: str, subfolder: str) -> str:
    """子 folder 语义节点标识；物理层级目录树见 init_kb_containers。"""
    return f"{project_folder(slug)}/{subfolder}"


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
