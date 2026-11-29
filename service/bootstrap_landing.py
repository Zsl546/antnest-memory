"""本地记忆系统落盘引导：幂等补齐未落盘项，使 Codex 可完整对接。

设计约束：
  - 纯加法：不改任何现有工具的业务分派语义，不改既有表结构。
  - 幂等：可重复执行；环境库 IF NOT EXISTS、项目节点 source_url 稳定、溯源追加前查重。
  - 环境变量与 C:\\neuro-brain-service\\codex_bridge.py 逐项对齐。
  - 每阶段独立 try，单阶段失败不影响其他阶段，最终输出 JSON 报告。

用法：
  python C:\\neuro-brain-service\\bootstrap_landing.py                     # 默认全量（含 lore 自愈，不含 outbox 重放）
  python C:\\neuro-brain-service\\bootstrap_landing.py --only lorekey,loremodel,outbox,verify
  python C:\\neuro-brain-service\\bootstrap_landing.py --only verify

lore 引擎自愈（2026-11-24）：
  lore 是 SQLite solo 模式，首次启动 bootstrap 会随机生成 root key 写入
  ~/.lore/key.txt，但 7 处部署配置统一写死 LORE_API_KEY=<LOCAL_LORE_KEY>，
  两边对不上 → 401。同时 embedding 模型布局与代码期望不符 → 写入 500。
  lorekey / loremodel 两个 stage 纯加法对齐，零配置改动、幂等可重跑。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：本地记忆系统落盘引导：幂等补齐未落盘项，使 Codex 可完整对接。 设计约束： - 纯加法：不改任何现有工具的业务分派语义，不改既有表结构。 - 幂等：可重复执行；环境库 IF NOT EXISTS、项目节点 source_url 稳定、溯源追加前查重。 - 环境变量与 C:\neuro-brain-service\codex_bridge.py 逐项对齐。 - 每阶段独立 try，单阶段失败不影响其他阶段，最终输出 JSON 报告。 用法： python C:\neuro
# 主要实现逻辑：先加载依赖与符号，定义 12 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

from paths import MAIN_DB, PROJECT_ROOT, VAULT

CFG_DIR = PROJECT_ROOT / "config"
ENV_ROOT = Path(os.getenv("NEURO_HUB_DB_ROOT", str(Path.home() / ".neuro-brain" / "envs")))
LORE_KEY = os.getenv("LORE_API_KEY", "")
LORE_HOME = Path.home() / ".lore"
LORE_DB = LORE_HOME / "lore.db"
LORE_KEY_FILE = LORE_HOME / "key.txt"
LORE_MODEL_DST = LORE_HOME / "models" / "all-MiniLM-L6-v2"
LORE_MODEL_SRC = PROJECT_ROOT / "models" / "minilm-onnx"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `align_env`。
# 目的：与 codex_bridge.py 的 setdefault 完全对齐。
# 输入：无显式参数。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `os.environ.pop`、`os.environ.setdefault`、`str`、`os.chdir`、`sys.path.insert`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后循环处理，然后状态准备，然后条件分支；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def align_env() -> None:
    """与 codex_bridge.py 的 setdefault 完全对齐。"""
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
                "ALL_PROXY", "all_proxy"):
        os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"
    os.environ["PYTHONUTF8"] = "1"
    os.environ.setdefault("PYTHONPATH", str(PROJECT_ROOT))
    os.environ["NEURO_DB_PATH"] = str(MAIN_DB)
    os.environ["NEURO_VAULT_PATH"] = str(VAULT)
    os.environ.setdefault("NEURO_ENABLE_HINDSIGHT", "1")
    os.environ.setdefault("NEURO_ENABLE_LORE", "1")
    os.environ.setdefault("NEURO_ENABLE_MOS", "1")
    os.environ.setdefault("HINDSIGHT_URL", "http://127.0.0.1:8888")
    os.environ.setdefault("LORE_API_URL", "http://127.0.0.1:8765")
    if LORE_KEY:
        os.environ.setdefault("LORE_API_KEY", LORE_KEY)
    os.environ.setdefault("MOS_API_URL", "http://127.0.0.1:8001")
    os.chdir(str(PROJECT_ROOT))
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_sha16`。
# 目的：封装内部步骤 `_sha16`，限制实现细节的可见范围
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_envs`。
# 目的：建 5 个环境大脑独立库（结构落盘，MemoryStore 自动建表）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ENV_ROOT.mkdir`、`path.exists`、`str`、`NeuroBrain`、`brain.store.conn.execute`、`brain.store.conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`brain.store.close`、`path.stat` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_envs() -> dict:
    """建 5 个环境大脑独立库（结构落盘，MemoryStore 自动建表）。"""
    from orchestrator.hub_config import ENVIRONMENTS
    from orchestrator.brain import NeuroBrain

    ENV_ROOT.mkdir(parents=True, exist_ok=True)
    out = {}
    for env in ENVIRONMENTS:
        path = ENV_ROOT / f"{env}.db"
        preexisted = path.exists()
        os.environ["NEURO_DB_PATH"] = str(path)
        brain = NeuroBrain()
        tables = [r[0] for r in brain.store.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        memories = brain.store.conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        brain.store.close()
        out[env] = {"db": str(path), "preexisted": preexisted,
                    "bytes": path.stat().st_size, "tables": len(tables),
                    "memories": memories}
    os.environ["NEURO_DB_PATH"] = str(MAIN_DB)
    return {"root": str(ENV_ROOT), "count": len(out), "envs": out}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_vault`。
# 目的：把 active 记忆投影到 Obsidian vault（单向，不反向污染）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `str`、`NeuroBrain`、`brain.snapshot_to_vault`、`brain.store.close`、`sorted`、`p.relative_to`、`VAULT.rglob`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_vault() -> dict:
    """把 active 记忆投影到 Obsidian vault（单向，不反向污染）。"""
    from orchestrator.brain import NeuroBrain
    os.environ["NEURO_DB_PATH"] = str(MAIN_DB)
    os.environ["NEURO_VAULT_PATH"] = str(VAULT)
    brain = NeuroBrain()
    projected = brain.snapshot_to_vault()
    brain.store.close()
    files = sorted(str(p.relative_to(VAULT)) for p in VAULT.rglob("*.md"))
    return {"vault": str(VAULT), "projected": projected, "files": files}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_deferred`。
# 目的：补跑 deferred：幂等 promote 到项目库 + 追加 stored 溯源行（保留原 deferred 审计行）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `ProjectBrainRegistry.from_projects_yaml`、`str`、`sqlite3.connect`、`dict`、`conn.execute`、`conn.execute("SELECT COUNT(*) FROM ingest_provenance WHERE mem_id=? AND project=? AND sync_status='stored'", (mem_id, project)).fetchone`、`conn.execute('SELECT content FROM memories WHERE id=?', (mem_id,)).fetchone`、`failed.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_deferred() -> dict:
    """补跑 deferred：幂等 promote 到项目库 + 追加 stored 溯源行（保留原 deferred 审计行）。"""
    from orchestrator.project_brain_registry import ProjectBrainRegistry
    from orchestrator import ingest_provenance

    reg = ProjectBrainRegistry.from_projects_yaml(str(CFG_DIR / "projects.yaml"))
    conn = sqlite3.connect(str(MAIN_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "SELECT id,mem_id,source,project,at FROM ingest_provenance "
        "WHERE sync_status='deferred' ORDER BY id")]
    done, skipped, failed = 0, 0, []
    for r in rows:
        mem_id, project, source = r["mem_id"], r["project"], r["source"]
        already = conn.execute(
            "SELECT COUNT(*) FROM ingest_provenance "
            "WHERE mem_id=? AND project=? AND sync_status='stored'",
            (mem_id, project)).fetchone()[0]
        if already:
            skipped += 1
            continue
        mrow = conn.execute("SELECT content FROM memories WHERE id=?", (mem_id,)).fetchone()
        if mrow is None:
            failed.append({"mem_id": mem_id, "reason": "memories 中无此 id"})
            continue
        content = mrow["content"]
        try:
            pbrain = reg.make_brain(project)
            if pbrain is None:
                failed.append({"mem_id": mem_id, "reason": f"未声明项目 {project}"})
                continue
            folder = pbrain.spec.folder_node_id or project
            src = f"user://ingest/{source}/{project}/{_sha16(content)}"
            res = pbrain.promote(content, target_folder=folder, source_url=src)
            if not getattr(res, "ok", False):
                failed.append({"mem_id": mem_id, "reason": str(getattr(res, "error", "promote 失败"))[:100]})
                continue
            ingest_provenance.write(
                conn, mem_id=mem_id, source=source, project=project,
                kb_node_id=getattr(res, "node_id", None), sync_status="stored", at=time.time())
            done += 1
        except Exception as e:
            failed.append({"mem_id": mem_id, "reason": str(e)[:100]})
    conn.close()
    return {"deferred_rows": len(rows), "stored_added": done,
            "already_stored": skipped, "failed": failed,
            "note": "append-only：原 deferred 行保留，状态按 mem_id 取最新 stored 行"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_lorekey`。
# 目的：对齐 lore solo 模式的 root key 与部署配置（纯加法，幂等）。 lore 服务端鉴权走 get_store().lookup_api_key_by_hash()，key_hash 存于 ~/.lore/lore.db 的 api_keys 表；而 codex_bridge / config.toml / 等 7 处 配置统一使用 LORE_
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `LORE_DB.exists`、`hashlib.sha256(LORE_KEY.encode('utf-8')).hexdigest`、`hashlib.sha256`、`LORE_KEY.encode`、`sqlite3.connect`、`str`、`conn.execute('SELECT id,key_hash FROM api_keys WHERE revoked_at IS NULL ORDER BY id').fetchall`、`conn.execute` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_lorekey() -> dict:
    """对齐 lore solo 模式的 root key 与部署配置（纯加法，幂等）。

    lore 服务端鉴权走 get_store().lookup_api_key_by_hash()，key_hash 存于
    ~/.lore/lore.db 的 api_keys 表；而 codex_bridge / config.toml / 等 7 处
    配置统一使用 LORE_API_KEY=<LOCAL_LORE_KEY>。本 stage 把库内 active root
    key 与 ~/.lore/key.txt 一并对齐到该值，避免改动任何现有配置。
    """
    import shutil
    if not LORE_DB.exists():
        return {"skipped": "lore.db 不存在（服务尚未启动，无需对齐）"}
    want = hashlib.sha256(LORE_KEY.encode("utf-8")).hexdigest()
    conn = sqlite3.connect(str(LORE_DB), timeout=15)
    try:
        rows = conn.execute(
            "SELECT id,key_hash FROM api_keys WHERE revoked_at IS NULL ORDER BY id"
        ).fetchall()
        action = "already_aligned"
        if not rows:
            conn.execute(
                "INSERT INTO api_keys (id,org_id,name,key_hash,key_prefix,project,"
                "is_root,revoked_at,role,workspace_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("key_codex_pinned", "solo", "codex-pinned", want, LORE_KEY[:12],
                 None, 1, None, "admin", "solo"))
            conn.commit()
            action = "inserted"
        elif rows[0][1] != want:
            conn.execute("UPDATE api_keys SET key_hash=?, key_prefix=? WHERE id=?",
                         (want, LORE_KEY[:12], rows[0][0]))
            conn.commit()
            action = "updated"
        matched = conn.execute(
            "SELECT COUNT(*) FROM api_keys WHERE key_hash=? AND revoked_at IS NULL",
            (want,)).fetchone()[0]
    finally:
        conn.close()

    key_action = "already_aligned"
    cur = LORE_KEY_FILE.read_text().strip() if LORE_KEY_FILE.exists() else ""
    if cur != LORE_KEY:
        if LORE_KEY_FILE.exists():
            shutil.copy2(LORE_KEY_FILE, str(LORE_KEY_FILE) + ".bak")
        LORE_KEY_FILE.write_text(LORE_KEY + "\n")
        key_action = "rewritten"
    return {"action": action, "key_file": key_action,
            "matched_active_keys": matched,
            "key_prefix": LORE_KEY[:12],
            "note": "不改动 config.toml / watchdog.ps1 / codex_bridge.py 等任何配置"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_loremodel`。
# 目的：补齐 lore embedding 模型到代码期望路径（纯复制，幂等）。 lore/embed/local.py 的 _ensure_model 检查 ~/.lore/models/all-MiniLM-L6-v2/model.onnx 作为就绪标记，缺失时直连 HuggingFace 下载；本机离线 → WinError 10060 → POST /v1/
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `LORE_MODEL_DST.mkdir`、`src.exists`、`missing.append`、`dst.exists`、`dst.stat`、`src.stat`、`skipped.append`、`shutil.copy2` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_loremodel() -> dict:
    """补齐 lore embedding 模型到代码期望路径（纯复制，幂等）。

    lore/embed/local.py 的 _ensure_model 检查
    ~/.lore/models/all-MiniLM-L6-v2/model.onnx 作为就绪标记，缺失时直连
    HuggingFace 下载；本机离线 → WinError 10060 → POST /v1/memories 500。
    项目内已有同一模型（models/minilm-onnx/onnx/model_quantized.onnx），
    按期望文件名补齐即可，不下网络、不改第三方包。
    """
    import shutil
    pairs = [
        (LORE_MODEL_SRC / "onnx" / "model_quantized.onnx", LORE_MODEL_DST / "model.onnx"),
        (LORE_MODEL_SRC / "tokenizer.json", LORE_MODEL_DST / "tokenizer.json"),
        (LORE_MODEL_SRC / "tokenizer_config.json", LORE_MODEL_DST / "tokenizer_config.json"),
        (LORE_MODEL_SRC / "config.json", LORE_MODEL_DST / "config.json"),
        (LORE_MODEL_SRC / "vocab.txt", LORE_MODEL_DST / "vocab.txt"),
    ]
    LORE_MODEL_DST.mkdir(parents=True, exist_ok=True)
    copied, skipped, missing = [], [], []
    for src, dst in pairs:
        if not src.exists():
            missing.append(src.name)
            continue
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            skipped.append(dst.name)
            continue
        shutil.copy2(src, dst)
        copied.append(dst.name)
    return {"dst": str(LORE_MODEL_DST), "copied": copied, "skipped": skipped,
            "missing_source": missing,
            "ready": (LORE_MODEL_DST / "model.onnx").exists()
                     and (LORE_MODEL_DST / "tokenizer.json").exists()}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_outbox_pending`。
# 目的：封装内部步骤 `_outbox_pending`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`str`、`conn.execute("SELECT COUNT(*) FROM outbox WHERE status='pending'").fetchone`、`conn.execute`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _outbox_pending() -> int:
    conn = sqlite3.connect(str(MAIN_DB), timeout=10)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM outbox WHERE status='pending'").fetchone()[0]
    finally:
        conn.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_outbox_throttled`。
# 目的：封装内部步骤 `_outbox_throttled`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`str`、`conn.execute("SELECT COUNT(*) FROM outbox WHERE status='pending' AND last_error LIKE '%429%'").fetchone`、`conn.execute`、`conn.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _outbox_throttled() -> int:
    conn = sqlite3.connect(str(MAIN_DB), timeout=10)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM outbox WHERE status='pending' "
            "AND last_error LIKE '%429%'").fetchone()[0]
    finally:
        conn.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_outbox`。
# 目的：循环排空失败投递队列（依赖 lore 鉴权与 embedding 均可用）。 lore 服务端默认限流 RATE_LIMIT_MAX=100 / RATE_LIMIT_WINDOW=60s， 批量重放超过阈值会返回 429。因此： - 若队列已有 429 痕迹，先等一个窗口滑出（61s，留 1s 余量）； - 每批保守取 90 条（低于 100，给其他请求留
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `str`、`NeuroBrain`、`_outbox_throttled`、`time.sleep`、`range`、`drain_once`、`rounds.append`、`_outbox_pending` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_outbox() -> dict:
    """循环排空失败投递队列（依赖 lore 鉴权与 embedding 均可用）。

    lore 服务端默认限流 RATE_LIMIT_MAX=100 / RATE_LIMIT_WINDOW=60s，
    批量重放超过阈值会返回 429。因此：
      - 若队列已有 429 痕迹，先等一个窗口滑出（61s，留 1s 余量）；
      - 每批保守取 90 条（低于 100，给其他请求留余量）；
      - 一批打满配额或出现失败时，等窗口滑出并让指数退避过期再继续。
    失败条目不会被删除，始终保留在队列中等下次重跑。
    """
    from orchestrator.brain import NeuroBrain
    from orchestrator.outbox import drain_once, reconcile
    os.environ["NEURO_DB_PATH"] = str(MAIN_DB)
    brain = NeuroBrain()
    rounds, total_ok, total_retry, waits = [], 0, 0, 0

    if _outbox_throttled():
        time.sleep(61)
        waits += 1

    for i in range(1, 11):
        r = drain_once(brain, max_items=90)
        rounds.append({"round": i, "processed": r["processed"],
                       "ok": r["ok"], "retry": r["retry"]})
        total_ok += r["ok"]
        total_retry += r["retry"]
        if r["processed"] == 0 or _outbox_pending() == 0:
            break
        if r["ok"] == 0 or r["ok"] >= 90:
            time.sleep(61)
            waits += 1
    result = {"rounds": rounds, "total_ok": total_ok, "total_retry": total_retry,
              "rate_limit_waits": waits, "reconcile": reconcile(brain)}
    brain.store.close()
    return result


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `stage_verify`。
# 目的：只读汇总落盘状态。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `sqlite3.connect`、`MAIN_DB.as_posix`、`str`、`conn.execute('SELECT COUNT(*) FROM memories').fetchone`、`conn.execute`、`dict`、`conn.execute('SELECT sync_status,COUNT(*) c FROM ingest_provenance GROUP BY sync_status').fetchall`、`conn.execute('SELECT status,COUNT(*) c FROM outbox GROUP BY status').fetchall` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def stage_verify() -> dict:
    """只读汇总落盘状态。"""
    conn = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    out = {
        "main_db": str(MAIN_DB),
        "memories": conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
        "provenance": dict(conn.execute(
            "SELECT sync_status,COUNT(*) c FROM ingest_provenance GROUP BY sync_status").fetchall()),
        "outbox": dict(conn.execute(
            "SELECT status,COUNT(*) c FROM outbox GROUP BY status").fetchall()),
        "env_dbs": {},
        "vault_md": len(list(VAULT.rglob("*.md"))) if VAULT.exists() else 0,
        "kb_nodes": len(list((PROJECT_ROOT / "data" / "knowledge-base").rglob("n_*.node.json"))),
    }
    conn.close()
    for env in ("chat", "decision", "exec", "collect", "global"):
        p = ENV_ROOT / f"{env}.db"
        out["env_dbs"][env] = {"exists": p.exists(),
                               "bytes": p.stat().st_size if p.exists() else 0}
    return out


STAGES = {"envs": stage_envs, "vault": stage_vault, "deferred": stage_deferred,
          "lorekey": stage_lorekey, "loremodel": stage_loremodel,
          "outbox": stage_outbox, "verify": stage_verify}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`ap.add_argument`、`ap.parse_args`、`align_env`、`s.strip`、`args.only.split`、`errors.append`、`STAGES[name]` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    ap = argparse.ArgumentParser(prog="bootstrap_landing")
    ap.add_argument("--only", default="envs,vault,deferred,lorekey,loremodel,verify",
                    help="逗号分隔的阶段：envs,vault,deferred,lorekey,loremodel,outbox,verify")
    args = ap.parse_args()
    align_env()
    report, errors = {}, []
    for name in [s.strip() for s in args.only.split(",") if s.strip()]:
        if name not in STAGES:
            errors.append(f"未知阶段 {name}")
            continue
        try:
            report[name] = STAGES[name]()
            print(f"OK   {name}", flush=True)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
            report[name] = {"error": str(e)}
            print(f"FAIL {name}: {e}", flush=True)
    print(json.dumps({"report": report, "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
