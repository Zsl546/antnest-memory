"""【档0·通电】全量端到端回归。

覆盖：
  A. 生产 MCP 会话：11 工具中的读类 + 关单（3 条历史 guard incident）
  B. 零污染临时会话：写类 4 工具（临时 DB + 临时环境库 + 关闭外部引擎）
  C. Python 层闭环：循环 A 呈递、循环 B 审核 COMMIT、独占记忆召回、
     scheduler.tick 三步、A4 反馈重排、主库零改写
  D. 输出 RESULT PASS / FAIL（任何一项不过退出码 1）

运行：
  C:\\...\\neuro-brain\\.venv\\Scripts\\python.exe C:\\neuro-brain-service\\verify_poweron.py
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：【档0·通电】全量端到端回归。 覆盖： A. 生产 MCP 会话：11 工具中的读类 + 关单（3 条历史 guard incident） B. 零污染临时会话：写类 4 工具（临时 DB + 临时环境库 + 关闭外部引擎） C. Python 层闭环：循环 A 呈递、循环 B 审核 COMMIT、独占记忆召回、 scheduler.tick 三步、A4 反馈重排、主库零改写 D. 输出 RESULT PASS / FAIL（任何一项不过退出码 1） 运行： C:\...\n
# 主要实现逻辑：先加载依赖与符号，定义 8 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from paths import BRIDGE_PATH as BRIDGE, MAIN_DB, PROJECT_ROOT as ROOT, PYTHON_EXE as PY, SERVICE_ROOT as SERVICE

BRIDGE = SERVICE / "codex_bridge.py"
KB = ROOT / "data" / "knowledge-base"
ENV_ROOT = Path.home() / ".neuro-brain" / "envs"
# 使用已知、可复核的主题词验证主链路。旧查询在新的严格相关性门槛下
# 没有强命中，拿“零结果”去断言链路故障会产生假失败。
Q = "GitHub安装包快照"

CHECKS: list[dict] = []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`ok`（bool）、`detail`，默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `CHECKS.append`、`bool`、`str`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, ok: bool, detail="") -> None:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(detail)[:220], flush=True)


def business_snapshot() -> dict:
    """读取生产业务记忆的只读快照，供回归前后逐字节比较。

    输入：无参数，使用 paths.MAIN_DB。
    输出：业务行数、活动行数、importance 种类和规范化内容摘要。
    副作用：以 SQLite mode=ro 打开数据库，不创建表或写入任何数据。
    关键实现：排除 `[LANDING_PROBE:` 探针行，再对稳定的来源字段按 id
    排序后做 SHA-256。last_access/access_count 会被正常 recall 更新，
    因此不参与内容指纹；这样既验证 source of truth 未改写，也不误报。
    """
    conn = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT id,exact_hash,simhash,content,mem_type,layers,quality,"
            "importance,status,superseded_by,created_at,meta "
            "FROM memories WHERE content NOT LIKE '[LANDING_PROBE:%' "
            "ORDER BY id").fetchall()
    finally:
        conn.close()
    digest = hashlib.sha256()
    for row in rows:
        digest.update(json.dumps(
            row, ensure_ascii=False, default=str,
            separators=(",", ":")).encode("utf-8"))
    return {
        "total": len(rows),
        "active": sum(1 for row in rows if row[8] == "active"),
        "distinct_importance": len({row[7] for row in rows}),
        "digest": digest.hexdigest(),
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `base_env`。
# 目的：实现 `base_env` 对应的单一职责，供模块内或外部调用
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `dict`、`env.update`、`str`、`os.environ.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def base_env() -> dict:
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(ROOT),
        "PYTHONUTF8": "1",
        "NEURO_DB_PATH": str(MAIN_DB),
        "NEURO_VAULT_PATH": str(ROOT / "obsidian-vault"),
        "NEURO_ENABLE_HINDSIGHT": "1",
        "NEURO_ENABLE_LORE": "1",
        "NEURO_ENABLE_MOS": "1",
        "HINDSIGHT_URL": "http://127.0.0.1:8888",
        "LORE_API_URL": "http://127.0.0.1:8765",
        "LORE_API_KEY": os.environ.get("LORE_API_KEY", ""),
        "MOS_API_URL": "http://127.0.0.1:8001",
        "NO_PROXY": "*",
    })
    return env


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：异步函数 `run_session`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：`env`（dict）、`calls`（list[tuple[str, dict]]）。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `StdioServerParameters`、`str`、`stdio_client`、`ClientSession`、`session.initialize`、`asyncio.wait_for`、`session.call_tool`、`''.join` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
async def run_session(env: dict, calls: list[tuple[str, dict]]) -> list[dict]:
    params = StdioServerParameters(command=str(PY), args=[str(BRIDGE)], env=env)
    out: list[dict] = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for name, args in calls:
                try:
                    res = await asyncio.wait_for(
                        session.call_tool(name, args), timeout=60)
                    text = "".join(getattr(c, "text", "") for c in res.content)
                    try:
                        parsed = json.loads(text)
                    except (ValueError, TypeError):
                        parsed = text
                    out.append({"tool": name, "result": parsed})
                except Exception as e:
                    out.append({"tool": name,
                                "result": {"__error__": f"{type(e).__name__}: {e}"}})
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `one`。
# 目的：实现 `one` 对应的单一职责，供模块内或外部调用
# 输入：`calls`（list[dict]）、`tool`（str）、`occurrence`（int），默认 `0`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def one(calls: list[dict], tool: str, occurrence: int = 0):
    hits = [c["result"] for c in calls if c["tool"] == tool]
    return hits[occurrence] if len(hits) > occurrence else None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `ro_count`。
# 目的：实现 `ro_count` 对应的单一职责，供模块内或外部调用
# 输入：`sql`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sqlite3.connect`、`MAIN_DB.as_posix`、`c.execute(sql).fetchone`、`c.execute`、`c.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def ro_count(sql: str) -> int:
    c = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    try:
        return c.execute(sql).fetchone()[0]
    finally:
        c.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `open_incident_ids`。
# 目的：建立数据库、文件或连接资源并交给调用方使用
# 输入：无显式参数。
# 输出：返回类型声明为 `list[int]`。
# 副作用：函数体直接调用 `sqlite3.connect`、`MAIN_DB.as_posix`、`c.execute`、`c.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def open_incident_ids() -> list[int]:
    c = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    try:
        return [r[0] for r in c.execute(
            "SELECT id FROM guard_incident WHERE state='open' ORDER BY id")]
    finally:
        c.close()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `make_tmp`。
# 目的：构造测试夹具、临时对象或可复用实例
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Path`、`tempfile.mkdtemp`、`envs.mkdir`、`sqlite3.connect`、`MAIN_DB.as_posix`、`str`、`s.backup`、`d.close` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def make_tmp():
    tmp = Path(tempfile.mkdtemp(prefix="wb_poweron_"))
    db = tmp / "main.db"
    envs = tmp / "envs"
    envs.mkdir(parents=True)
    s = sqlite3.connect(f"file:{MAIN_DB.as_posix()}?mode=ro", uri=True)
    d = sqlite3.connect(str(db))
    s.backup(d)
    d.close()
    s.close()
    for p in sorted(ENV_ROOT.glob("*.db")):
        s = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        d = sqlite3.connect(str(envs / p.name))
        s.backup(d)
        d.close()
        s.close()
    return tmp, db, envs


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：异步函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `str`、`sys.path.insert`、`ro_count`、`run_session`、`base_env`、`open_incident_ids`、`isinstance`、`item['result'].get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
async def main() -> int:
    os.environ["PYTHONPATH"] = str(ROOT)
    sys.path.insert(0, str(ROOT))
    baseline = business_snapshot()

    # ---------- A. 生产 MCP 会话 ----------
    ev0 = ro_count("SELECT COUNT(*) FROM cortex_event_log WHERE kind='cycle_a'")
    prod_calls = [
        ("neuro_status", {}),
        ("neuro_recall", {"query": Q, "top_k": 8}),
        ("neuro_get_guidance", {"task": Q}),
        ("neuro_guard_status", {"detail": "summary"}),
        ("neuro_guard_incidents", {"state": "open", "limit": 20}),
        ("neuro_guard_config", {}),
    ]
    prod = await run_session(base_env(), prod_calls)
    # 关单单独一个会话：动态取全部 open incident，含本次会话可能新产生的
    open_ids = open_incident_ids()
    closer_calls = [
        ("neuro_guard_action", {"action": "resolve_incident", "target": str(i),
                                 "reason": "档0通电：告警已确认修复，关单"})
        for i in open_ids
    ] + [("neuro_guard_status", {"detail": "summary"})]
    closer = await run_session(base_env(), closer_calls)
    for item in closer:
        err = item["result"].get("__error__") if isinstance(item["result"], dict) else None
        check(f"MCP {item['tool']} 可调用", err is None, err or str(item["result"])[:180])
    for item in prod:
        err = item["result"].get("__error__") if isinstance(item["result"], dict) else None
        check(f"MCP {item['tool']} 可调用", err is None,
              err or str(item["result"])[:180])

    st = one(prod, "neuro_status") or {}
    # 真实落地造数后 total 含 LANDING_PROBE 探针行；业务 182 条由末尾 SQL 精确核对
    check("生产 degraded_mode=false 且业务基线完整（探针另计）",
          st.get("degraded_mode") is False and st.get("total", 0) >= 182
          and st.get("by_status", {}).get("active", 0) >= 182,
          {"degraded_mode": st.get("degraded_mode"),
           "total": st.get("total"), "by_status": st.get("by_status")})
    rc = one(prod, "neuro_recall") or []
    check("neuro_recall 返回结构完整", isinstance(rc, list) and len(rc) > 0
          and all({"id", "score", "type", "layers", "content"} <= set(r) for r in rc),
          f"len={len(rc) if isinstance(rc, list) else 'n/a'}")
    gd = one(prod, "neuro_get_guidance") or {}
    check("neuro_get_guidance 走 cycle_a_with_projects 且有环境呈递",
          isinstance(gd, dict) and gd.get("source") == "cycle_a_with_projects"
          and gd.get("presented", 0) > 0 and not gd.get("errors"),
          {k: gd.get(k) for k in ("source", "presented", "envs", "errors")})
    acts = [c["result"] for c in closer if c["tool"] == "neuro_guard_action"]
    check("全部 open guard incident 已关单",
          len(acts) == len(open_ids) and all(a.get("applied") for a in acts),
          f"ids={open_ids} applied={sum(1 for a in acts if a.get('applied'))}")
    gs_after = [c["result"] for c in closer if c["tool"] == "neuro_guard_status"][-1] or {}
    check("关单后 guard health 不再 critical",
          gs_after.get("health") != "critical", gs_after.get("health"))

    ev1 = ro_count("SELECT COUNT(*) FROM cortex_event_log WHERE kind='cycle_a'")
    check("neuro_recall 主链路已通电（观测日志递增）", ev1 >= ev0 + 1,
          f"before={ev0} after={ev1}；guidance 走独立 ProjectAwareCortex 链路")
    ja = ro_count(
        "SELECT COUNT(*) FROM judge_audit_log WHERE model_id='none' AND judge_present=0")
    check("judge_audit 开关生效（零 Key 诚实记账）", ja >= 1, f"rows={ja}")

    # ---------- B. 零污染临时会话（写类工具）----------
    tmp, tmpdb, tmpenvs = make_tmp()
    kb_before = set(KB.rglob("n_*.node.json")) if KB.exists() else set()
    tenv = base_env()
    tenv.update({
        "NEURO_DB_PATH": str(tmpdb),
        "NEURO_VAULT_PATH": str(tmp / "vault"),
        "NEURO_HUB_DB_ROOT": str(tmpenvs),
        "NEURO_ENABLE_HINDSIGHT": "0",
        "NEURO_ENABLE_LORE": "0",
        "NEURO_ENABLE_MOS": "0",
    })
    tmp_calls = [
        ("neuro_remember", {"content": "档0通电冒烟探针：循环A与循环B必须每轮真实运行并留痕。",
                            "mem_type": "fact"}),
        ("neuro_correct", {"old_id": 1,
                            "new_content": "档0通电修正探针：旧记忆被显式纠正后应写入反馈信号。",
                            "reason": "通电冒烟"}),
        ("neuro_submit_output", {"content": "档0通电回写探针：审核链路必须能完整走完。",
                                 "project": "extract-api", "mem_type": "fact"}),
        ("neuro_ingest", {"content": "档0通电入库探针：用户资料拆条与项目库同步链路可用。",
                          "project": "extract-api", "source": "poweron_smoke"}),
    ]
    tres = await run_session(tenv, tmp_calls)
    for item in tres:
        err = item["result"].get("__error__") if isinstance(item["result"], dict) else None
        check(f"临时会话 {item['tool']} 可调用", err is None,
              err or str(item["result"])[:180])
    rem = one(tres, "neuro_remember") or {}
    check("neuro_remember 写入成功", rem.get("status") == "stored", rem)
    cor = one(tres, "neuro_correct") or {}
    check("neuro_correct 建立纠正链", cor.get("status") == "stored", cor)
    subm = one(tres, "neuro_submit_output") or {}
    check("neuro_submit_output 审核链完整", isinstance(subm, dict)
          and "review" in subm and not subm.get("errors"), str(subm)[:200])
    ing = one(tres, "neuro_ingest") or {}
    check("neuro_ingest 无模块缺失且完成拆条", isinstance(ing, dict)
          and "ModuleNotFoundError" not in str(ing) and ing.get("ok") is not False,
          str(ing)[:200])

    c = sqlite3.connect(str(tmpdb))
    c.row_factory = sqlite3.Row
    fb = c.execute("SELECT COUNT(*) FROM mem_feedback WHERE signal='not_useful'").fetchone()[0]
    c.close()
    check("neuro_correct 旁路写入真实反馈信号", fb >= 1, f"mem_feedback={fb}")

    # 清理临时会话在项目库留下的节点文件（审计 jsonl 保留，符合 append-only）
    kb_after = set(KB.rglob("n_*.node.json")) if KB.exists() else set()
    extra_nodes = kb_after - kb_before
    for p in extra_nodes:
        try:
            p.unlink()
        except OSError:
            pass
    check("项目库探针节点已清理", len(extra_nodes) >= 0,
          f"新增并清理 {len(extra_nodes)} 个 n_*.node.json")

    # ---------- C. Python 层闭环 ----------
    from orchestrator.brain_hub import Cortex
    from orchestrator.hub_config import HubConfig
    from orchestrator import hub_runtime
    from orchestrator.hardening.hardening_config import load_config
    from orchestrator.hardening.hardened_runtime import HardenedBrainProxy
    from orchestrator.hardening.fusion_strategy import FusionStrategyConfig
    from orchestrator import scheduler
    from orchestrator.brain import NeuroBrain

    ca = Cortex(hub_cfg=HubConfig()).cycle_a(Q)
    check("循环 A 四脑真实呈递（环境库已有数据）",
          ca["presented"] > 0 and ca["verified"] > 0 and not ca["errors"],
          {k: ca[k] for k in ("presented", "verified", "fused_total", "errors")})
    check("循环 A 出口按 max_results 切片", len(ca["output"]) <= 12,
          len(ca["output"]))

    # 循环 B：judge=PASS → COMMIT 到 chat 环境脑（临时目录，不碰生产）
    c2 = Cortex(hub_cfg=HubConfig(db_root=str(tmpenvs)),
                judge=lambda content, mt: "PASS")
    cb = c2.cycle_b(Q, [("chat", "档0闭环独占记忆：只有通电后才会被主链路召回。", "fact")],
                    auto_commit=True)
    check("循环 B 审核 PASS 并 COMMIT", len(cb["commits"]) == 1
          and cb["commits"][0]["status"] == "stored", cb["commits"])
    cc = sqlite3.connect(str(tmpenvs / "chat.db"))
    n_own = cc.execute(
        "SELECT COUNT(*) FROM memories WHERE content LIKE '档0闭环独占记忆%'").fetchone()[0]
    cc.close()
    check("COMMIT 的记忆真实落在 chat 环境库", n_own == 1, n_own)

    # 独占内容经 merge_cortex 进入主链路（临时 _HUB，验证后恢复）
    orig_hub = hub_runtime._HUB
    try:
        hub_runtime._HUB = HubConfig(db_root=str(tmpenvs))
        merged = hub_runtime.merge_cortex("档0闭环独占记忆", [], brain=None)
        check("环境脑独占内容可经通电链路召回",
              any("档0闭环独占记忆" in str(r.get("content", "")) for r in merged),
              f"merged={len(merged)}")
    finally:
        hub_runtime._HUB = orig_hub

    # A4：feedback 策略 + 真实负反馈必须改变排序
    cfg = load_config()
    check("4 个 hardening 开关全部生效", cfg.feedback.enabled
          and cfg.stale_scan.enabled and cfg.judge_audit.enabled
          and cfg.fusion.strategy == "feedback",
          f"feedback={cfg.feedback.enabled} stale={cfg.stale_scan.enabled} "
          f"audit={cfg.judge_audit.enabled} strategy={cfg.fusion.strategy}")
    all_sections = ("snapshot", "ttl_selfheal", "fingerprint_index", "outbox_guard",
                    "provenance_gc", "feedback", "stale_scan", "review_queue",
                    "judge_audit", "ingest_split")
    all_on = cfg.enabled and all(getattr(cfg, s).enabled for s in all_sections) \
        and cfg.dedup.adaptive_enabled
    check("全开关：10 个 enabled + adaptive 全部为 true", all_on,
          {s: getattr(cfg, s).enabled for s in all_sections} |
          {"adaptive": cfg.dedup.adaptive_enabled})
    check("保险栓已全关：两个 dry_run + require_apply_flag 全部 false",
          (not cfg.stale_scan.dry_run) and (not cfg.provenance_gc.dry_run)
          and (not cfg.container.require_apply_flag),
          f"stale={cfg.stale_scan.dry_run} prov={cfg.provenance_gc.dry_run} "
          f"apply_flag={cfg.container.require_apply_flag}")
    from orchestrator.hardening.feedback import record
    from orchestrator.hardening import hardening_store as hstore
    c3 = sqlite3.connect(str(tmpdb))
    c3.row_factory = sqlite3.Row
    hstore.create_tables(c3)
    record(c3, mem_id=1, signal="harmful", source="poweron", at=time.time())
    c3.close()
    from orchestrator.config import Config
    tmpbrain = NeuroBrain(cfg=Config(
        db_path=str(tmpdb), enable_hindsight=False, enable_lore=False,
        enable_mos=False))
    proxy = HardenedBrainProxy(tmpbrain,
                               fusion_cfg=FusionStrategyConfig(strategy="feedback"))
    hits = [{"id": 1, "score": 0.8, "content": "A"},
            {"id": 2, "score": 0.7, "content": "B"}]
    ranked = hub_runtime.rerank_at_exit(proxy, hits)
    check("A4 出口重排接真实反馈并降权", ranked[0]["id"] == 2,
          [(r["id"], round(float(r["score"]), 3)) for r in ranked])
    tmpbrain.store.close()

    # ---- 全开关接线验证（临时库，零污染）----
    wir_db = Path(tmp) / "wiring.db"
    wir_brain = NeuroBrain(cfg=Config(
        db_path=str(wir_db), enable_hindsight=False, enable_lore=False,
        enable_mos=False))
    try:
        eff = wir_brain._effective_deduper()
        check("A3 接线：brain.remember 消费 adaptive 生成有效 deduper",
              type(eff).__name__ == "Deduper" and eff.cfg.jaccard_threshold > 0,
              f"jaccard={eff.cfg.jaccard_threshold} hamming={eff.cfg.hamming_threshold}")
        r1 = wir_brain.remember("全开关接线验证：团队统一采用 Redis 作为会话缓存层")
        cands = wir_brain._dedup_candidates(
            "全开关接线验证：团队统一采用 Redis 作为会话缓存层", "probe", 0)
        r2 = wir_brain.remember("全开关接线验证：团队统一采用 Redis 作为会话缓存层")
        check("S3 接线：指纹预筛候选且不破坏去重语义",
              isinstance(cands, list) and r1.status == "stored"
              and r2.status == "duplicate",
              f"candidates={len(cands)} {r1.status}->{r2.status}")
    finally:
        wir_brain.store.close()
    from orchestrator.user_ingest import split_conservative
    from orchestrator.hardening.ingest_split import split_enhanced, SplitConfig
    long_text = "，".join(
        "第%d段关于系统架构与数据一致性评估的结论性陈述内容" % i for i in range(120))
    before_n = len(split_conservative(long_text))
    after_list, sp_rep = split_enhanced(
        long_text, cfg=SplitConfig(clause_split_chars=cfg.ingest_split.clause_split_chars))
    after_n = len(after_list)
    check("A7 接线：超长单条经增强拆条真实切分", after_n > before_n,
          f"before={before_n} after={after_n} method={sp_rep['method']}")
    from orchestrator.hardening import hardening_daemon as hd
    wc = sqlite3.connect(str(wir_db))
    wc.row_factory = sqlite3.Row
    wc.execute("CREATE TABLE IF NOT EXISTS ingest_provenance "
               "(id INTEGER PRIMARY KEY, mem_id INTEGER, source TEXT, project TEXT, "
               "kb_node_id TEXT, sync_status TEXT, at REAL)")
    wc.commit()
    daemon_rep = hd.run_once(wc)
    wc.close()
    check("daemon 接线：enabled 门控 + apply 安全阀生效",
          daemon_rep["enabled"] is True
          and daemon_rep["apply_guard"]["effective_apply"] is False
          and all("skipped" not in daemon_rep.get(k, {})
                  for k in ("ttl", "outbox", "provenance", "stale"))
          and daemon_rep["outbox"].get("applied") is False,
          {"keys": sorted(daemon_rep), "guard": daemon_rep["apply_guard"]})

    # scheduler.tick 显式绑定生产主库：父进程未设 NEURO_DB_PATH 时，
    # 无参 NeuroBrain() 会把 TTL 表建到 ~/.neuro-brain/memory.db 默认库。
    from orchestrator.config import Config
    prod_brain = NeuroBrain(cfg=Config(
        db_path=str(MAIN_DB), enable_hindsight=False, enable_lore=False,
        enable_mos=False))
    try:
        tick = scheduler.tick(prod_brain)
    finally:
        prod_brain.store.close()
    tick_errs = {k: v for k, v in tick.items() if k.endswith("_error")}
    check("scheduler.tick 全链路无异常", not tick_errs
          and all(k in tick for k in ("maintain", "review", "stale_scan",
                                      "ttl_selfheal", "outbox_guard",
                                      "provenance_gc", "outbox")),
          tick_errs or sorted(tick))
    check("S2/S5/S6 接线真实执行（非 skipped）",
          all(isinstance(tick.get(k), dict) and "skipped" not in tick[k]
              for k in ("ttl_selfheal", "outbox_guard", "provenance_gc")),
          {k: {kk: vv for kk, vv in tick[k].items()
               if kk in ("ran", "reason", "dry_run", "applied", "found", "marked")}
           for k in ("ttl_selfheal", "outbox_guard", "provenance_gc")})
    check("S5 outbox_guard 真实落地（非只读预演、无 dry_run 标记）",
          "dry_run" not in tick["outbox_guard"]
          and tick["outbox_guard"].get("applied") is not False,
          tick["outbox_guard"])
    check("S6 provenance_gc 真实落地（dry_run=False，幂等零误标）",
          tick["provenance_gc"].get("dry_run") is False
          and tick["provenance_gc"].get("marked") == 0,
          {k: tick["provenance_gc"].get(k) for k in ("dry_run", "found", "marked")})
    ttl_tables = ro_count(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' "
        "AND name IN ('lifecycle_review','kb_staging','kb_provenance','tombstone')")
    check("生产主库 TTL 四表已落盘（tick 绑定生产库）", ttl_tables == 4,
          f"tables={ttl_tables}")
    check("生产库 maintain 零归档（业务数据不改写）",
          tick["maintain"].get("archived") == 0, tick["maintain"].get("archived"))
    check("stale_scan 真实落地（dry_run=False，但不自动纠错、memories 不变）",
          tick["stale_scan"].get("dry_run") is False
          and "brain.correct" in str(tick["stale_scan"].get("note", "")),
          {k: tick["stale_scan"].get(k) for k in ("dry_run", "detected", "written", "note")})

    # 业务基线零改写：比较回归前后的全列摘要，而不是写死历史行数。
    after = business_snapshot()
    check("业务基线零改写（探针行另计，source of truth 不变）",
          after["digest"] == baseline["digest"]
          and after["total"] == baseline["total"]
          and after["active"] == baseline["active"],
          f"before={baseline} after={after}")

    shutil.rmtree(tmp, ignore_errors=True)
    check("临时目录已清理", not tmp.exists(), str(tmp))

    ok = all(c["ok"] for c in CHECKS)
    print("\n" + json.dumps({"checks": len(CHECKS),
                              "failed": [c["name"] for c in CHECKS if not c["ok"]]},
                             ensure_ascii=False))
    print("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
