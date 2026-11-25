"""统一解析安装目录，避免把本机绝对路径写入仓库。"""
from __future__ import annotations

import os
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parent
INSTALL_ROOT = SERVICE_ROOT.parent
PROJECT_ROOT = Path(
    os.getenv("NEURO_PROJECT_ROOT", str(INSTALL_ROOT / "app"))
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
