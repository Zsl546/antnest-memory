"""先查后答 · 审计器

扫描 Codex 会话记录（~/.codex/sessions/**/rollout-*.jsonl），逐轮检查：
这一轮任务在动手前，是否调过记忆检索（neuro_recall / neuro_get_guidance）。

只读，不改任何会话数据。

用法：
    python recall_audit.py              # 最近 3 天
    python recall_audit.py --days 7     # 指定天数
    python recall_audit.py --all        # 全部
    python recall_audit.py --verbose    # 打印违规轮次的任务摘要

退出码：0 全合规；1 存在违规；2 没有可审计的会话。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：先查后答 · 审计器 扫描 Codex 会话记录（~/.codex/sessions/**/rollout-*.jsonl），逐轮检查： 这一轮任务在动手前，是否调过记忆检索（neuro_recall / neuro_get_guidance）。 只读，不改任何会话数据。 用法： python recall_audit.py # 最近 3 天 python recall_audit.py --days 7 # 指定天数 python recall_audit.py --all
# 主要实现逻辑：先加载依赖与符号，定义 4 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SESSIONS_ROOT = Path.home() / ".codex" / "sessions"

# 视为"查过"的调用（MCP 工具名各版本前缀不同，用子串匹配）
RECALL_HINTS = ("neuro_recall", "neuro-brain", "neuro_brain", "neuro_get_guidance")

# 纯寒暄，不要求检索
CHITCHAT = ("在吗", "谢谢", "好的", "嗯嗯", "收到", "hi", "hello", "thanks")

# 系统注入的伪用户消息，不是真实任务
INJECTED_PREFIX = ("# AGENTS.md", "<INSTRUCTIONS>", "<environment_context>", "<user_instructions>")

# 这些工具本身属于"查"的范畴，不算动手
READONLY_TOOLS = ("exec_command", "shell", "read_file", "list_dir", "grep", "glob", "search")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `is_recall`。
# 目的：实现 `is_recall` 对应的单一职责，供模块内或外部调用
# 输入：`name`（str）、`raw`（str）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `(name or '').lower`、`any`、`raw.lower`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def is_recall(name: str, raw: str) -> bool:
    low = (name or "").lower()
    if any(h in low for h in RECALL_HINTS):
        return True
    return any(h in raw.lower() for h in RECALL_HINTS)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `user_text`。
# 目的：实现 `user_text` 对应的单一职责，供模块内或外部调用
# 输入：`payload`（dict）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `payload.get`、`isinstance`、`item.get`、`parts.append`、`'\n'.join(parts).strip`、`'\n'.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def user_text(payload: dict) -> str:
    parts = []
    for item in payload.get("content") or []:
        if isinstance(item, dict) and item.get("type") in ("input_text", "text"):
            parts.append(item.get("text") or "")
    return "\n".join(parts).strip()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `audit_file`。
# 目的：记录可追溯审计信息并返回审计结果
# 输入：`path`（Path）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `path.open`、`json.loads`、`obj.get`、`payload.get`、`user_text`、`text.lstrip().startswith`、`text.lstrip`、`turns.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后异常处理或降级，然后上下文资源管理，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def audit_file(path: Path) -> dict:
    turns: list[dict] = []
    current: dict | None = None
    cwd = ""

    try:
        fh = path.open(encoding="utf-8")
    except OSError:
        return {"error": "unreadable"}

    with fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            payload = obj.get("payload") or {}
            kind = obj.get("type")

            if kind == "session_meta":
                cwd = payload.get("cwd") or cwd
                continue

            if kind != "response_item":
                continue

            ptype = payload.get("type")

            if ptype == "message" and payload.get("role") == "user":
                text = user_text(payload)
                if text.lstrip().startswith(INJECTED_PREFIX):
                    continue
                current = {"task": text, "tools": [], "recall_at": [], "text": text}
                turns.append(current)
                continue

            if ptype in ("function_call", "custom_tool_call") and current is not None:
                name = payload.get("name") or ""
                raw = json.dumps(payload, ensure_ascii=False)
                is_rec = is_recall(name, raw)
                current["tools"].append(name)
                if is_rec:
                    current["recall_at"].append(len(current["tools"]) - 1)

    violations = []
    checked = 0
    for idx, t in enumerate(turns, 1):
        text = (t["task"] or "").strip()
        if not text or text.lower() in CHITCHAT or len(text) < 8:
            continue
        if text.lstrip().startswith(INJECTED_PREFIX):
            continue
        checked += 1
        if t["recall_at"]:
            continue
        # 整轮没有任何工具调用 = 纯回答，也算没查
        violations.append({
            "turn": idx,
            "task": text[:80].replace("\n", " "),
            "tools": t["tools"][:6],
        })

    return {
        "file": path.name,
        "cwd": cwd,
        "turns": len(turns),
        "checked": checked,
        "violations": violations,
    }


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `sys.stdout.reconfigure`、`argparse.ArgumentParser`、`ap.add_argument`、`ap.parse_args`、`SESSIONS_ROOT.exists`、`print`、`sorted`、`SESSIONS_ROOT.rglob` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级，然后状态准备，然后调用或断言，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if not SESSIONS_ROOT.exists():
        print(f"未找到会话目录：{SESSIONS_ROOT}")
        return 2

    files = sorted(SESSIONS_ROOT.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not args.all:
        cutoff = time.time() - args.days * 86400
        files = [f for f in files if f.stat().st_mtime >= cutoff]

    if not files:
        print("没有可审计的会话记录。")
        return 2

    total_checked = total_bad = 0
    bad_files = 0

    for f in files:
        r = audit_file(f)
        if r.get("error"):
            continue
        total_checked += r["checked"]
        total_bad += len(r["violations"])
        flag = "OK  " if not r["violations"] else "FAIL"
        if r["violations"]:
            bad_files += 1
        print(f"[{flag}] {r['file'][:52]:<52} 轮次 {r['turns']:>2}  待查 {r['checked']:>2}  违规 {len(r['violations']):>2}")
        if r["violations"] and args.verbose:
            for v in r["violations"]:
                print(f"        · 第{v['turn']}轮 {v['task']}")
                if v["tools"]:
                    print(f"          动手前工具：{', '.join(v['tools'])}")

    rate = (total_checked - total_bad) / total_checked * 100 if total_checked else 100.0
    print("-" * 78)
    print(f"合规率 {rate:.1f}%   待查轮次 {total_checked}   违规 {total_bad}   涉及会话 {bad_files}/{len(files)}")

    if total_bad:
        print("提示：违规说明该轮没有先检索记忆。全局规则见 ~/.codex/AGENTS.md 第 2.2 节。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
