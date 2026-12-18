"""蚁巢实时监视器的路径发现与监测配置。

# 语言与运行环境：Python 3.10+，Windows 为主，同时保留 POSIX 只读降级路径。
# 命名格式：函数与字段使用 snake_case，类使用 PascalCase，常量使用 UPPER_SNAKE_CASE。
# 文件目的：把“现版本源码仓库”和“当前部署运行时”解析为单一不可变配置，避免采集代码散落硬编码路径。
# 主要实现逻辑：先看显式环境变量，再读取服务层 config.local.json 的 project_root，最后回退到仓库 app/。
# 方案优势：同一个监视器既能观察开发仓库，也能观察实际安装目录，且发现过程只读取路径，不接触记忆数据库。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库，Windows 为主并提供 POSIX 只读降级。
# 命名格式：类使用 PascalCase，函数与字段使用 snake_case，常量使用 UPPER_SNAKE_CASE。
# 文件目的：集中发现监视器所属源码仓库、当前运行目录、服务目录以及需要探测的五个本地服务。
# 主要实现逻辑：显式参数优先，其次环境变量，再读取服务层配置和常见安装位置，最终形成不可变 MonitorConfig。
# 方案优势：发现逻辑集中在单处且不读取业务数据；相比在采集器里硬编码路径，安装位置变化时界面仍能正确指向真实运行时。
# 输入与输出：输入为少量可选路径提示与刷新间隔；输出为只读配置对象或被构造的数据类；除读取小文件外无副作用。
# --------------------

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ServiceSpec:
    """描述一个可从宿主机观测的服务或底座。

    输入：构造时传入稳定标识、中文名、端口、职责与候选健康地址。
    输出：供采集层生成 TCP/HTTP 探测任务。
    副作用：无；这里只保存不可变声明。
    关键实现：健康地址按顺序尝试，任一返回 HTTP 2xx/3xx 即认为接口健康。
    选择理由：Compose 中不同镜像的健康路由并不统一，候选列表比写死单一 URL 更稳健。
    """

    service_id: str
    label: str
    port: int
    role: str
    health_paths: tuple[str, ...] = ()

    @property
    def url_candidates(self) -> tuple[str, ...]:
        """生成该服务在回环地址上的候选健康地址。

        输入：无显式参数，读取实例的 ``port`` 与 ``health_paths``。
        输出：按优先级排列的 ``http://127.0.0.1:<port><path>`` 元组。
        副作用：无。
        关键实现：仅允许回环 HTTP 探测，避免把本机监控误用为远程扫描器。
        """

        return tuple(f"http://127.0.0.1:{self.port}{path}" for path in self.health_paths)


# 这些端口与 service/verify.py、service/codex_bridge.py 及 Compose 声明保持一致。
# Neo4j 的 Bolt 协议没有适合无凭据 GET 的稳定健康地址，因此只做 TCP 可达性探测。
SERVICES: tuple[ServiceSpec, ...] = (
    ServiceSpec("neo4j", "Neo4j", 7687, "MemOS 图数据库底座"),
    ServiceSpec("qdrant", "Qdrant", 6333, "MemOS 向量数据库底座", ("/healthz", "/readyz", "/collections", "/")),
    ServiceSpec("hindsight", "Hindsight", 8888, "巩固、观察与心智模型", ("/health", "/")),
    ServiceSpec("lore", "lore", 8765, "语义图谱与双时态事实", ("/health", "/")),
    ServiceSpec("mos", "MemOS", 8001, "多类型记忆调度与技能结晶", ("/docs", "/health", "/")),
)


@dataclass(frozen=True)
class MonitorConfig:
    """保存一次监视会话使用的全部路径和刷新参数。

    输入：由 :func:`discover_config` 创建，也可在测试中直接构造。
    输出：采集器、HTTP 服务和启动器共享的不可变配置。
    副作用：无；只保存 ``Path``、版本字符串和刷新秒数。
    关键实现：``runtime_root`` 指向包含 ``orchestrator/``、``data/`` 的真实运行目录；
    ``repo_root`` 指向包含 ``VERSION``、文档与源码的受控仓库。
    """

    repo_root: Path
    runtime_root: Path
    service_root: Path
    refresh_seconds: float = 1.5
    version: str = "unknown"

    @property
    def data_root(self) -> Path:
        """返回运行时业务数据根目录。

        输入：无。
        输出：``runtime_root/data``。
        副作用：无；不创建目录。
        关键实现：只做路径拼接，不检查数据库文件，也不为缺失目录制造空结构。
        """

        return self.runtime_root / "data"

    @property
    def vault_root(self) -> Path:
        """返回 Obsidian 单向投影目录。

        输入：无。
        输出：``runtime_root/obsidian-vault``。
        副作用：无。
        关键实现：监视器只统计文件元数据，不读取或修改投影正文。
        """

        return self.runtime_root / "obsidian-vault"

    @property
    def knowledge_base_root(self) -> Path:
        """返回项目向量知识库的本地数据目录。

        输入：无。
        输出：``runtime_root/data/knowledge-base``。
        副作用：无。
        """

        return self.data_root / "knowledge-base"

    @property
    def service_logs_root(self) -> Path:
        """返回会话监督器与守护进程的日志目录。

        输入：无。
        输出：``service_root/logs``。
        副作用：无。
        关键实现：日志目录只在采集阶段读取元数据和追加片段，本属性自身不遍历文件。
        """

        return self.service_root / "logs"

    @property
    def runtime_logs_root(self) -> Path:
        """返回编排器与各引擎写入的运行时日志根目录。

        输入：无。
        输出：``runtime_root/logs``。
        副作用：无。
        """

        return self.runtime_root / "logs"

    def backup_roots(self) -> tuple[Path, ...]:
        """列出可统计的备份目录，不递归跟随符号链接。

        输入：无。
        输出：运行时根目录下实际存在或候选的备份路径元组。
        副作用：无。
        关键实现：一次返回多个常见历史目录，由采集层统一去重和限制深度。
        """

        return (self.runtime_root / "backups", self.runtime_root / ".backups")

    def public_dict(self) -> dict[str, object]:
        """生成可以安全发送到本地页面的配置摘要。

        输入：无。
        输出：版本、根目录和刷新间隔组成的字典。
        副作用：无。
        关键实现：只发送路径，不发送配置文件内容、凭据或环境变量值。
        """

        return {
            "version": self.version,
            "repo_root": str(self.repo_root),
            "runtime_root": str(self.runtime_root),
            "service_root": str(self.service_root),
            "refresh_seconds": self.refresh_seconds,
        }


def _read_json_object(path: Path) -> dict[str, object]:
    """安全读取一个 UTF-8 JSON 对象。

    输入：JSON 文件路径。
    输出：解析后的字典；文件不存在、损坏或顶层不是对象时返回空字典。
    副作用：只读文件。
    关键实现：使用 ``utf-8-sig`` 兼容 Windows PowerShell 生成的 BOM，并吞掉可预期读取错误，
    让路径发现继续尝试下一个候选，而不是阻止整个监视器启动。
    """

    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _first_existing(candidates: Iterable[Path]) -> Path | None:
    """从候选路径中返回第一个已经存在的目录。

    输入：可迭代的候选 ``Path``。
    输出：首个 ``is_dir()`` 为真的路径；全部不存在时返回 ``None``。
    副作用：仅查询文件系统元数据。
    关键实现：每个元素先展开为用户路径，便于环境变量支持 ``~``。
    """

    for candidate in candidates:
        expanded = candidate.expanduser()
        if expanded.is_dir():
            return expanded.resolve()
    return None


def _service_project_root(service_root: Path) -> Path | None:
    """读取本机服务配置中的部署项目根目录。

    输入：服务编排层目录。
    输出：``config.local.json`` 中有效的 ``project_root``；缺失时返回 ``None``。
    副作用：只读配置文件。
    关键实现：这是当前安装器记录真实运行时位置的标准入口，因此优先级高于仓库示例路径。
    """

    data = _read_json_object(service_root / "config.local.json")
    raw = str(data.get("project_root") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path.resolve() if path.is_dir() else None


def _read_version(repo_root: Path) -> str:
    """读取仓库 ``VERSION`` 文件。

    输入：源码仓库根目录。
    输出：去除首尾空白的单行版本；不可读时返回 ``unknown``。
    副作用：只读单个小文本文件。
    关键实现：版本只用于界面标识，错误不会影响遥测主流程。
    """

    try:
        value = (repo_root / "VERSION").read_text(encoding="utf-8-sig").strip()
        return value or "unknown"
    except OSError:
        return "unknown"


def discover_config(
    *,
    repo_hint: str | os.PathLike[str] | None = None,
    runtime_hint: str | os.PathLike[str] | None = None,
    service_hint: str | os.PathLike[str] | None = None,
    refresh_seconds: float = 1.5,
) -> MonitorConfig:
    """解析源码仓库、运行目录和服务编排目录。

    输入：可选的显式提示；未提供时读取环境变量、服务配置与常见安装路径。
    输出：一个 :class:`MonitorConfig`。
    副作用：只读取 ``config.local.json`` 和 ``VERSION``，不创建文件。
    关键实现：显式参数优先于环境变量，环境变量优先于自动发现；确认运行目录时优先认
    ``config.local.json``，因为它代表当前真正被 Codex 使用的部署，而不是仓库发布样例。
    选择理由：监视器必须显示“现版本”，不能把源码目录中未在运行的示例数据误认为线上数据。
    """

    package_root = Path(__file__).resolve().parents[2]
    # 未显式指定时优先使用本文件所属仓库，避免用户从 Documents 等上层目录启动时把工作目录误认成仓库。
    repo_candidates = (
        (Path(repo_hint), package_root)
        if repo_hint
        else (package_root, Path.cwd())
    )
    repo_root = _first_existing(repo_candidates) or package_root.resolve()

    discovered_service = Path(service_hint) if service_hint else None
    service_candidates = [
        Path(os.getenv("ANTNEST_SERVICE_ROOT", "")) if os.getenv("ANTNEST_SERVICE_ROOT") else None,
        discovered_service,
        Path(r"C:\neuro-brain-service"),
        repo_root / "service",
        Path.cwd() / "service",
    ]
    service_root = _first_existing(path for path in service_candidates if path is not None) or (repo_root / "service").resolve()

    local_install = Path(os.getenv("LOCALAPPDATA", "")) / "NeuroBrain" / "app" if os.getenv("LOCALAPPDATA") else None
    runtime_candidates = [
        Path(runtime_hint) if runtime_hint else None,
        Path(os.getenv("ANTNEST_RUNTIME_ROOT", "")) if os.getenv("ANTNEST_RUNTIME_ROOT") else None,
        _service_project_root(service_root),
        repo_root / "app",
        local_install,
    ]
    runtime_root = _first_existing(path for path in runtime_candidates if path is not None) or (repo_root / "app").resolve()

    version_root = repo_root if (repo_root / "VERSION").is_file() else package_root.parent
    return MonitorConfig(
        repo_root=repo_root,
        runtime_root=runtime_root,
        service_root=service_root,
        refresh_seconds=max(0.5, min(float(refresh_seconds), 10.0)),
        version=_read_version(version_root),
    )
