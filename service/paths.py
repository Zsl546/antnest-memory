"""统一解析安装目录，避免把本机绝对路径写入仓库。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：统一解析安装目录，避免把本机绝对路径写入仓库。
# 主要实现逻辑：先加载依赖与符号，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import os
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
INSTALL_ROOT = SERVICE_ROOT.parent


def _configured_project_root() -> str:
    """读取安装器生成的 config.local.json 中的项目根目录。

    输入：无参数，读取 SERVICE_ROOT/config.local.json。
    输出：配置中的 project_root；文件缺失、损坏或未提供时返回空字符串。
    副作用：只读本机配置，不修改环境变量或配置。
    关键实现：显式环境变量始终优先；仅当环境变量不存在时才使用本机配置，
    避免开发机和生产安装目录互相覆盖。
    """
    path = SERVICE_ROOT / "config.local.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        value = data.get("project_root") if isinstance(data, dict) else ""
        return str(value or "").strip()
    except (OSError, ValueError, TypeError):
        return ""


PROJECT_ROOT = Path(
    os.getenv("NEURO_PROJECT_ROOT")
    or _configured_project_root()
    or str(INSTALL_ROOT / "app")
).resolve()
MAIN_DB = Path(
    os.getenv("NEURO_DB_PATH", str(PROJECT_ROOT / "data" / "memory.db"))
).resolve()
VAULT = Path(
    os.getenv("NEURO_VAULT_PATH", str(PROJECT_ROOT / "obsidian-vault"))
).resolve()
PYTHON_EXE = Path(
    os.getenv("NEURO_PYTHON_EXE", str(PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"))
).resolve()
BRIDGE_PATH = SERVICE_ROOT / "codex_bridge.py"
